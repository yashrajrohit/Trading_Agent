"""
Read-Only Platform Adapters for PS-11 Quantitative Strategy Intelligence & Adaptive Allocation.
Reuses PS-02, PS-05, PS-07, PS-08A, PS-09, and PS-10 without duplicating any engines or
mutating upstream records (`save=False` on all replayed backtests).
"""

from dataclasses import dataclass, field
import json
from typing import Any, Dict, List, Optional, Tuple
import pandas as pd

from backend.backtesting.backtest_config import SlippageConfig
from backend.backtesting.backtest_service import BacktestService
from backend.backtesting.schemas.backtest_schema import BacktestResult
from backend.data_engine.data_service import MarketDataService
from backend.database.connection import get_db_session
from backend.database.models import (
    BacktestRunRecord,
    BacktestSnapshotRecord,
    BacktestTradeRecord,
    PortfolioSnapshotRecord,
    ResearchExperimentRecord,
    RobustnessResultRecord,
    StatisticalValidationRecord,
    Stock,
    StrategyPromotionRecord,
    StrategyResearchVersionRecord,
    WalkForwardFoldRecord,
)
from backend.event_risk_research.policies.point_in_time import PointInTimeEventFilter
from backend.execution_research.services.execution_research_service import ExecutionResearchService
from backend.portfolio_construction.config import PortfolioConstructionConfig
from backend.portfolio_construction.optimization.optimizer_registry import OptimizerRegistry
from backend.portfolio_construction.risk.correlation import CorrelationAnalyzer
from backend.portfolio_construction.risk.covariance import PortfolioRiskEstimator
from backend.portfolio_monitoring.services.portfolio_monitoring_service import PortfolioMonitoringService
from backend.strategy.registry import StrategyRegistry, create_default_registry
from backend.strategy.strategy_config import StrategyConfig
from backend.strategy_intelligence.config import StrategyIntelligenceConfig
from backend.strategy_research.repositories.research_repository import ResearchRepository
from backend.strategy_research.services.experiment_service import ExperimentService
from backend.strategy_research.services.strategy_registry_service import StrategyResearchRegistryService
from backend.watchlist.market_regime import MarketRegimeDetector


@dataclass
class StrategyBacktestBundle:
    """Normalized strategy backtest evidence & daily return series."""
    strategy_id: str
    start_date: str
    end_date: str
    backtest_id: Optional[str] = None
    initial_capital: float = 1_000_000.0
    final_equity: float = 1_000_000.0
    total_trades: int = 0
    winning_trades: int = 0
    losing_trades: int = 0
    gross_pnl: float = 0.0
    net_pnl: float = 0.0
    total_transaction_costs: float = 0.0
    total_slippage_cost: float = 0.0
    max_drawdown_pct: float = 0.0
    sharpe_ratio: Optional[float] = None
    sortino_ratio: Optional[float] = None
    profit_factor: Optional[float] = None
    expectancy_inr: Optional[float] = None
    avg_exposure_pct: Optional[float] = None
    turnover_ratio: float = 0.0
    dates: List[str] = field(default_factory=list)
    daily_returns: List[float] = field(default_factory=list)
    equities: List[float] = field(default_factory=list)
    daily_regimes: List[str] = field(default_factory=list)
    regime_breakdowns: List[Dict[str, Any]] = field(default_factory=list)
    trades: List[Dict[str, Any]] = field(default_factory=list)
    from_persisted_db: bool = False


class PlatformDataAdapter:
    """Single read-only integration hub linking PS-02..PS-10 into PS-11."""

    def __init__(
        self,
        config: Optional[StrategyIntelligenceConfig] = None,
        market_data_service: Optional[MarketDataService] = None,
        backtest_service: Optional[BacktestService] = None,
        research_repository: Optional[ResearchRepository] = None,
        plugin_registry: Optional[StrategyRegistry] = None,
        execution_research_service: Optional[ExecutionResearchService] = None,
        monitoring_service: Optional[PortfolioMonitoringService] = None,
    ):
        self.config = config or StrategyIntelligenceConfig()
        self.mds = market_data_service or MarketDataService(active_universe=self.config.universe)
        self.bt_service = backtest_service or BacktestService()
        self.ps07_repo = research_repository or ResearchRepository()
        self.plugin_registry = plugin_registry or create_default_registry()
        self.ps07_registry = StrategyResearchRegistryService(repository=self.ps07_repo, plugin_registry=self.plugin_registry)
        self.exp_service = ExperimentService(backtest_service=self.bt_service, repository=self.ps07_repo)
        self.ps09_cfg = PortfolioConstructionConfig(universe=self.config.universe, benchmark_symbol=self.config.benchmark_symbol)
        self.ps09_risk = PortfolioRiskEstimator(config=self.ps09_cfg, market_data_service=self.mds)
        self.ps09_corr = CorrelationAnalyzer(config=self.ps09_cfg)
        self.ps09_opt = OptimizerRegistry(config=self.ps09_cfg)
        self.ps10_service = execution_research_service or ExecutionResearchService(market_data_service=self.mds)
        self.ps05_service = monitoring_service or PortfolioMonitoringService()
        self.regime_detector = MarketRegimeDetector()
        self.event_filter = PointInTimeEventFilter()
        self._series_cache: Dict[tuple, StrategyBacktestBundle] = {}

    def resolve_latest_date(self, requested_date: Optional[str] = None) -> str:
        if requested_date:
            return str(requested_date)[:10]
        bench = self.mds.get_benchmark_data()
        if bench is not None and not bench.empty and "date" in bench.columns:
            return str(bench["date"].astype(str).max())[:10]
        return "2026-11-06"

    def get_trading_dates(self, start_date: str, end_date: str) -> List[str]:
        bench = self.mds.get_benchmark_data()
        if bench is None or bench.empty or "date" not in bench.columns:
            return []
        dates = sorted({str(d)[:10] for d in bench["date"].tolist() if start_date <= str(d)[:10] <= end_date})
        return dates

    def load_strategy_metadata_catalog(self) -> List[Dict[str, Any]]:
        """Read registered PS-02 plugins and merge PS-07 version metadata strictly read-only."""
        plugins = self.plugin_registry.get_metadata()
        versions_by_sid: Dict[str, Dict[str, Any]] = {}
        with get_db_session() as db:
            rows = db.query(StrategyResearchVersionRecord).order_by(StrategyResearchVersionRecord.id.desc()).all()
            for r in rows:
                if r.strategy_id not in versions_by_sid:
                    versions_by_sid[r.strategy_id] = {
                        "version_id": r.version_id,
                        "implementation_version": r.implementation_version,
                        "config_hash": r.config_hash,
                        "created_at": r.created_at,
                    }
        out: List[Dict[str, Any]] = []
        for p in plugins:
            sid = p["strategy_id"]
            v = versions_by_sid.get(sid, {})
            out.append({**p, **v})
        return out

    def load_ps07_evidence_by_strategy(self, as_of_date: str) -> Dict[str, Dict[str, Any]]:
        """Read PS-07 experiments, statistical validations, robustness, folds, and promotion rows <= as_of_date."""
        evidence: Dict[str, Dict[str, Any]] = {}
        cutoff = str(as_of_date)[:10]
        with get_db_session() as db:
            exps = db.query(ResearchExperimentRecord).all()
            stats = db.query(StatisticalValidationRecord).all()
            robs = db.query(RobustnessResultRecord).all()
            folds = db.query(WalkForwardFoldRecord).all()
            promos = db.query(StrategyPromotionRecord).all()

            stats_by_exp = {s.experiment_id: s for s in stats}
            robs_by_exp = {r.experiment_id: r for r in robs}
            folds_by_exp: Dict[str, List[WalkForwardFoldRecord]] = {}
            for f in folds:
                folds_by_exp.setdefault(f.experiment_id, []).append(f)
            promos_by_exp = {p.experiment_id: p for p in promos}

            for e in exps:
                # Point-in-time cutoff check on experiment end_date & creation date when applicable
                if str(e.end_date)[:10] > cutoff:
                    continue
                sid = e.strategy_id
                b = evidence.setdefault(
                    sid,
                    {
                        "experiments_count": 0,
                        "completed_count": 0,
                        "eligibility_statuses": [],
                        "statistical_classifications": [],
                        "robustness_classifications": [],
                        "walk_forward_folds_count": 0,
                        "walk_forward_profitable_folds": 0,
                        "promotion_statuses": [],
                        "manual_approved": False,
                    },
                )
                b["experiments_count"] += 1
                if e.experiment_status == "COMPLETED":
                    b["completed_count"] += 1
                b["eligibility_statuses"].append(e.eligibility_status)
                if e.experiment_id in stats_by_exp:
                    b["statistical_classifications"].append(stats_by_exp[e.experiment_id].classification)
                if e.experiment_id in robs_by_exp:
                    b["robustness_classifications"].append(robs_by_exp[e.experiment_id].classification)
                for wf in folds_by_exp.get(e.experiment_id, []):
                    b["walk_forward_folds_count"] += 1
                    try:
                        fj = json.loads(wf.fold_json)
                        if (fj.get("test_metrics") or {}).get("net_pnl", 0.0) > 0:
                            b["walk_forward_profitable_folds"] += 1
                    except Exception:
                        pass
                if e.experiment_id in promos_by_exp:
                    pr = promos_by_exp[e.experiment_id]
                    b["promotion_statuses"].append(pr.status)
                    if pr.manual_review_approved:
                        b["manual_approved"] = True
        return evidence

    def load_strategy_backtest_bundle(
        self,
        strategy_id: str,
        start_date: str,
        end_date: str,
        cost_multiplier: float = 1.0,
        slippage_bps: float = 5.0,
        prefer_persisted_db: bool = True,
        event_filter_policy: Optional[Any] = None,
    ) -> StrategyBacktestBundle:
        """
        Return normalized daily equity & trade bundle for `strategy_id` over `start_date..end_date`.
        Checks persisted single-strategy BacktestRunRecord at baseline (1x, 5bps) first when exact span
        matches; otherwise invokes PS-02 BacktestService(save=False) safely without mutating DB.
        """
        key = (
            strategy_id,
            start_date,
            end_date,
            round(cost_multiplier, 4),
            round(slippage_bps, 4),
            getattr(event_filter_policy, "policy_id", None),
        )
        if key in self._series_cache:
            return self._series_cache[key]

        if prefer_persisted_db and abs(cost_multiplier - 1.0) < 1e-6 and abs(slippage_bps - 5.0) < 1e-6 and event_filter_policy is None:
            persisted = self._try_load_persisted_single_strategy(strategy_id, start_date, end_date)
            if persisted is not None:
                self._series_cache[key] = persisted
                return persisted

        base_cfg = self.exp_service.build_backtest_config(
            strategy_id=strategy_id,
            start_date=start_date,
            end_date=end_date,
            universe=self.config.universe,
            benchmark=self.config.benchmark_symbol,
            tag=f"PS11_{strategy_id[:6].upper()}",
        )
        m = float(cost_multiplier)
        base_tx = base_cfg.transaction_cost_config
        mod_tx = base_tx.model_copy(
            update={
                "stt_buy_pct": round(base_tx.stt_buy_pct * m, 6),
                "stt_sell_pct": round(base_tx.stt_sell_pct * m, 6),
                "exchange_txn_pct": round(base_tx.exchange_txn_pct * m, 6),
                "sebi_turnover_pct": round(base_tx.sebi_turnover_pct * m, 6),
                "stamp_duty_buy_pct": round(base_tx.stamp_duty_buy_pct * m, 6),
            }
        )
        cfg = base_cfg.model_copy(
            update={
                "backtest_id": None,
                "transaction_cost_config": mod_tx,
                "slippage_config": SlippageConfig(model_type="FIXED_BPS", fixed_bps=float(slippage_bps)),
            }
        )

        entry_gate = None
        if event_filter_policy is not None:
            def _ev_gate(plan: Any, cur_date: str) -> bool:
                utc_ts = self.event_filter.build_decision_timestamp_utc(cur_date, "16:00:00")
                dec = self.event_filter.evaluate_entry(plan.symbol, cur_date, utc_ts, event_filter_policy)
                return str(dec.decision.value if hasattr(dec.decision, "value") else dec.decision) == "ALLOW"
            entry_gate = _ev_gate

        bt: BacktestResult = self.bt_service.run_backtest(cfg, save=False, generate_report=False, entry_gate=entry_gate)
        bundle = self._from_backtest_result(strategy_id, start_date, end_date, bt)
        self._series_cache[key] = bundle
        return bundle

    def _try_load_persisted_single_strategy(
        self, strategy_id: str, start_date: str, end_date: str
    ) -> Optional[StrategyBacktestBundle]:
        expected_tag = f"NIFTY_50_{strategy_id}_"
        with get_db_session() as db:
            runs = (
                db.query(BacktestRunRecord)
                .filter(BacktestRunRecord.start_date <= start_date, BacktestRunRecord.end_date >= end_date)
                .order_by(BacktestRunRecord.id.desc())
                .all()
            )
            matched_run = None
            for r in runs:
                try:
                    cfg_j = json.loads(r.config_json) if r.config_json else {}
                    en_strats = (cfg_j.get("strategy_config") or {}).get("enabled_strategies") or []
                    bname = cfg_j.get("backtest_name", "") or r.backtest_name or ""
                    if (len(en_strats) == 1 and en_strats[0] == strategy_id) or expected_tag in bname:
                        matched_run = r
                        break
                except Exception:
                    continue
            if matched_run is None:
                return None

            snaps = (
                db.query(BacktestSnapshotRecord)
                .filter(
                    BacktestSnapshotRecord.backtest_id == matched_run.backtest_id,
                    BacktestSnapshotRecord.timestamp >= start_date,
                    BacktestSnapshotRecord.timestamp <= end_date,
                )
                .order_by(BacktestSnapshotRecord.timestamp.asc())
                .all()
            )
            if len(snaps) < 5:
                return None

            trades_rows = (
                db.query(BacktestTradeRecord)
                .filter(
                    BacktestTradeRecord.backtest_id == matched_run.backtest_id,
                    BacktestTradeRecord.exit_date >= start_date,
                    BacktestTradeRecord.exit_date <= end_date,
                )
                .all()
            )
            dates = [str(s.timestamp)[:10] for s in snaps]
            equities = [float(s.total_equity) for s in snaps]
            init_eq = equities[0] if equities else float(matched_run.initial_capital)
            rets: List[float] = [0.0]
            for idx in range(1, len(equities)):
                prev = equities[idx - 1]
                rets.append((equities[idx] / prev - 1.0) if prev > 0 else 0.0)

            trade_dicts: List[Dict[str, Any]] = []
            reg_map: Dict[str, Dict[str, Any]] = {}
            tot_tx = tot_slip = tot_gross = tot_net = 0.0
            wins = losses = 0
            for t in trades_rows:
                tj = json.loads(t.trade_json) if t.trade_json else {}
                reg = tj.get("entry_regime", "UNKNOWN")
                net = float(t.net_pnl)
                gross = float(t.gross_pnl)
                tx = float(tj.get("transaction_cost", 0.0))
                sl = float(tj.get("slippage_cost", 0.0))
                tot_net += net
                tot_gross += gross
                tot_tx += tx
                tot_slip += sl
                if net > 0:
                    wins += 1
                elif net < 0:
                    losses += 1
                trade_dicts.append(
                    {
                        "trade_id": t.trade_id,
                        "symbol": t.symbol,
                        "entry_date": str(t.entry_date)[:10],
                        "exit_date": str(t.exit_date)[:10],
                        "gross_pnl": gross,
                        "transaction_cost": tx,
                        "slippage_cost": sl,
                        "net_pnl": net,
                        "entry_regime": reg,
                        "quantity": tj.get("quantity", 1),
                        "entry_price": tj.get("entry_price", 0.0),
                    }
                )
                rb = reg_map.setdefault(
                    reg,
                    {"regime": reg, "trades": 0, "wins": 0, "net_pnl": 0.0, "gross_pnl": 0.0},
                )
                rb["trades"] += 1
                if net > 0:
                    rb["wins"] += 1
                rb["net_pnl"] += net
                rb["gross_pnl"] += gross

            max_dd = max([float(s.drawdown_pct) for s in snaps], default=0.0)
            avg_exp = sum(float(s.portfolio_exposure_pct) for s in snaps) / max(1, len(snaps))
            total_tr = len(trade_dicts)
            exp_val = round(tot_net / total_tr, 2) if total_tr > 0 else None
            pf = None
            gp_w = sum(td["net_pnl"] for td in trade_dicts if td["net_pnl"] > 0)
            gl_l = abs(sum(td["net_pnl"] for td in trade_dicts if td["net_pnl"] < 0))
            if gl_l > 0:
                pf = round(gp_w / gl_l, 2)
            reg_rows = []
            for reg, rb in sorted(reg_map.items()):
                tr_c = rb["trades"]
                reg_rows.append(
                    {
                        "regime": reg,
                        "total_trades": tr_c,
                        "win_rate_pct": round(100.0 * rb["wins"] / tr_c, 2) if tr_c > 0 else None,
                        "net_pnl": round(rb["net_pnl"], 2),
                        "expectancy": round(rb["net_pnl"] / tr_c, 2) if tr_c > 0 else None,
                        "profit_factor": None,
                    }
                )

            return StrategyBacktestBundle(
                strategy_id=strategy_id,
                start_date=start_date,
                end_date=end_date,
                backtest_id=matched_run.backtest_id,
                initial_capital=round(init_eq, 2),
                final_equity=round(equities[-1], 2),
                total_trades=total_tr,
                winning_trades=wins,
                losing_trades=losses,
                gross_pnl=round(tot_gross, 2),
                net_pnl=round(equities[-1] - init_eq, 2) if total_tr > 0 else 0.0,
                total_transaction_costs=round(tot_tx, 2),
                total_slippage_cost=round(tot_slip, 2),
                max_drawdown_pct=round(max_dd, 2),
                sharpe_ratio=matched_run.sharpe_ratio,
                profit_factor=pf,
                expectancy_inr=exp_val,
                avg_exposure_pct=round(avg_exp, 2),
                dates=dates,
                daily_returns=rets,
                equities=equities,
                daily_regimes=["UNKNOWN"] * len(dates),
                regime_breakdowns=reg_rows,
                trades=trade_dicts,
                from_persisted_db=True,
            )

    @staticmethod
    def _from_backtest_result(
        strategy_id: str, start_date: str, end_date: str, bt: BacktestResult
    ) -> StrategyBacktestBundle:
        pm = bt.metrics
        dates: List[str] = []
        equities: List[float] = []
        rets: List[float] = []
        regimes: List[str] = []
        prev_eq = bt.run.initial_capital
        for s in bt.snapshots:
            dates.append(str(s.timestamp)[:10])
            eq = float(s.total_equity)
            equities.append(eq)
            rets.append((eq / prev_eq - 1.0) if prev_eq > 0 else 0.0)
            prev_eq = eq
            regimes.append(s.market_regime or "UNKNOWN")

        reg_rows = [
            {
                "regime": gb.group_key,
                "total_trades": gb.total_trades,
                "win_rate_pct": gb.win_rate_pct,
                "net_pnl": gb.net_pnl,
                "expectancy": gb.expectancy,
                "profit_factor": gb.profit_factor,
            }
            for gb in bt.regime_breakdowns
        ]
        trade_dicts = [
            {
                "trade_id": t.trade_id,
                "symbol": t.symbol,
                "entry_date": str(t.entry_date)[:10],
                "exit_date": str(t.exit_date)[:10],
                "gross_pnl": float(t.gross_pnl),
                "transaction_cost": float(t.transaction_cost),
                "slippage_cost": float(t.slippage_cost),
                "net_pnl": float(t.net_pnl),
                "entry_regime": t.entry_regime,
                "quantity": int(t.quantity),
                "entry_price": float(t.entry_price),
            }
            for t in bt.trades
        ]
        return StrategyBacktestBundle(
            strategy_id=strategy_id,
            start_date=start_date,
            end_date=end_date,
            backtest_id=bt.run.backtest_id,
            initial_capital=float(bt.run.initial_capital),
            final_equity=float(bt.run.final_equity),
            total_trades=int(pm.total_trades),
            winning_trades=int(pm.winning_trades),
            losing_trades=int(pm.losing_trades),
            gross_pnl=float(pm.gross_pnl),
            net_pnl=float(pm.net_pnl),
            total_transaction_costs=float(pm.total_transaction_costs),
            total_slippage_cost=float(pm.total_slippage_cost),
            max_drawdown_pct=float(pm.maximum_drawdown_pct),
            sharpe_ratio=pm.sharpe_ratio,
            sortino_ratio=pm.sortino_ratio,
            profit_factor=pm.profit_factor,
            expectancy_inr=pm.expectancy if pm.total_trades > 0 else None,
            avg_exposure_pct=pm.average_exposure_pct,
            turnover_ratio=float(pm.turnover_ratio),
            dates=dates,
            daily_returns=rets,
            equities=equities,
            daily_regimes=regimes,
            regime_breakdowns=reg_rows,
            trades=trade_dicts,
            from_persisted_db=False,
        )

    def detect_point_in_time_regime(self, as_of_date: str) -> Tuple[str, float, str]:
        """Point-in-time market regime detection strictly <= as_of_date."""
        bench = self.mds.get_benchmark_data()
        if bench is None or bench.empty or "date" not in bench.columns:
            return "UNKNOWN", 0.0, "Benchmark ^NSEI history unavailable."
        sub = bench[bench["date"].astype(str).str[:10] <= str(as_of_date)[:10]].copy()
        assess = self.regime_detector.detect_regime(sub)
        return (
            assess.regime.value,
            float(assess.evidence.evidence_strength),
            assess.evidence.explanation,
        )

    def get_stock_sectors_map(self, symbols: List[str]) -> Dict[str, Optional[str]]:
        """Read-only lookup of Stock.sector preserving None/missing honestly."""
        out: Dict[str, Optional[str]] = {}
        clean = [s.strip().upper() for s in symbols]
        with get_db_session() as db:
            rows = db.query(Stock).filter(Stock.symbol.in_(clean)).all()
            for r in rows:
                out[r.symbol] = r.sector if (r.sector and str(r.sector).strip()) else None
        for sym in clean:
            out.setdefault(sym, None)
        return out

    def inspect_ps05_latest_snapshot_readonly(self) -> Optional[Dict[str, Any]]:
        """Strictly read-only check of PS-05 latest portfolio snapshot."""
        with get_db_session() as db:
            row = db.query(PortfolioSnapshotRecord).order_by(PortfolioSnapshotRecord.id.desc()).first()
            if not row:
                return None
            return {
                "snapshot_id": row.snapshot_id,
                "account_id": row.account_id,
                "timestamp": row.timestamp,
                "total_equity": row.total_equity,
                "drawdown_pct": getattr(row, "drawdown_pct", None),
            }
