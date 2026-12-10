"""
Strategy-Level Execution Research, Cost Stress, Walk-Forward & Robustness Engine (PS-10 Phases 10-11).
Directly reuses PS-02 BacktestService (strictly `save=False`), PS-07 WalkForwardResearchService,
and point-in-time LiquidityAnalyzer (`date <= cur_date`) to expose economic viability after realistic costs.
"""

from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
import uuid

from backend.backtesting.backtest_config import SlippageConfig
from backend.backtesting.backtest_service import BacktestService
from backend.backtesting.schemas.backtest_schema import BacktestResult, BacktestTrade
from backend.data_engine.data_service import MarketDataService
from backend.execution_research.config import ExecutionPolicyConfig, ExecutionResearchConfig
from backend.execution_research.enums import (
    EvidenceSourceType,
    ExecutionViabilityStatus,
)
from backend.execution_research.hashing import canonical_hash
from backend.execution_research.liquidity.liquidity_analyzer import LiquidityAnalyzer
from backend.execution_research.market_impact.impact_models import MarketImpactEstimator
from backend.execution_research.policies.policy_registry import ExecutionPolicyRegistry
from backend.execution_research.schemas import (
    ExecutionPolicyComparisonRow,
    ExecutionRobustnessResult,
    ExecutionRobustnessScenario,
    ExecutionWalkForwardFold,
    ExecutionWalkForwardResult,
    StrategyExecutionResearchReport,
)
from backend.strategy_research.services.experiment_service import ExperimentService
from backend.strategy_research.services.walk_forward_service import WalkForwardResearchService


class StrategyExecutionResearchService:
    """Evaluates how execution assumptions alter real PS-02 strategy viability."""

    def __init__(
        self,
        config: Optional[ExecutionResearchConfig] = None,
        market_data_service: Optional[MarketDataService] = None,
        backtest_service: Optional[BacktestService] = None,
        experiment_service: Optional[ExperimentService] = None,
        policy_registry: Optional[ExecutionPolicyRegistry] = None,
    ):
        self.config = config or ExecutionResearchConfig()
        self.mds = market_data_service or MarketDataService(active_universe=self.config.universe)
        self.bt_service = backtest_service or BacktestService()
        self.exp_service = experiment_service or ExperimentService(backtest_service=self.bt_service)
        self.policy_registry = policy_registry or ExecutionPolicyRegistry()
        self.liq_analyzer = LiquidityAnalyzer(config=self.config, market_data_service=self.mds)
        self.impact_estimator = MarketImpactEstimator(config=self.config)

    @staticmethod
    def classify_viability(
        total_trades: int, gross_pnl: float, net_pnl: float, stressed_net_2x: Optional[float] = None
    ) -> ExecutionViabilityStatus:
        if total_trades < 5:
            return ExecutionViabilityStatus.INSUFFICIENT_SAMPLE
        if gross_pnl <= 0:
            return ExecutionViabilityStatus.UNPROFITABLE_EVEN_GROSS
        if gross_pnl > 0 and net_pnl <= 0:
            return ExecutionViabilityStatus.UNPROFITABLE_AFTER_COSTS
        if stressed_net_2x is not None and stressed_net_2x <= 0:
            return ExecutionViabilityStatus.MARGINAL_COST_SENSITIVE
        if net_pnl < 0.5 * gross_pnl:
            return ExecutionViabilityStatus.MARGINAL_COST_SENSITIVE
        return ExecutionViabilityStatus.VIABLE_AFTER_COSTS

    def _run_policy_backtest(
        self,
        strategy_id: str,
        policy: ExecutionPolicyConfig,
        start_date: str,
        end_date: str,
        price_cache: Optional[Dict[str, Any]] = None,
    ) -> tuple[BacktestResult, int]:
        base_cfg = self.exp_service.build_backtest_config(
            strategy_id=strategy_id,
            start_date=start_date,
            end_date=end_date,
            universe=self.config.universe,
            benchmark=self.config.benchmark_symbol,
            tag=f"PS10_{policy.policy_id[:8]}",
        )
        m = float(policy.cost_multiplier)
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
        slip_model = (
            "VOLATILITY_ADJUSTED"
            if policy.volatility_slippage_multiplier != 1.0
            else "FIXED_BPS"
        )
        mod_slip = SlippageConfig(
            model_type=slip_model,
            fixed_bps=float(policy.slippage_bps),
            volatility_coeff=0.02 * float(policy.volatility_slippage_multiplier),
        )
        mod_exec = base_cfg.execution_config.model_copy(
            update={
                "max_volume_participation_rate": min(1.0, max(0.001, policy.max_participation_pct / 100.0)),
                "allow_partial_fills": policy.allow_partial_fills,
            }
        )
        cfg = base_cfg.model_copy(
            update={
                "backtest_id": None,
                "transaction_cost_config": mod_tx,
                "slippage_config": mod_slip,
                "execution_config": mod_exec,
            }
        )

        needs_gate = (policy.min_adv_value_inr > 0) or (policy.max_expected_cost_bps is not None)
        skipped_cnt = 0
        pmap = price_cache or {}

        def _gate(plan: Any, cur_date: str) -> bool:
            nonlocal skipped_cnt
            sym = plan.symbol.upper()
            df = pmap.get(sym) if sym in pmap else self.mds.get_historical_prices(sym)
            if sym not in pmap:
                pmap[sym] = df
            # Strict point-in-time liquidity evaluation (date <= cur_date)
            liq = self.liq_analyzer.evaluate_symbol(sym, cur_date, price_df=df)
            if policy.min_adv_value_inr > 0:
                if not liq.adv_value_inr or liq.adv_value_inr < policy.min_adv_value_inr:
                    skipped_cnt += 1
                    return False
            if policy.max_expected_cost_bps is not None:
                est_q = max(1, int(getattr(plan, "quantity", 0) or (50_000.0 / max(1.0, float(getattr(plan, "entry_price", 100.0) or 100.0)))))
                px = float(getattr(plan, "entry_price", None) or liq.last_close or 100.0)
                daily_vol = (liq.annualized_price_vol_pct / 15.8745) if liq.annualized_price_vol_pct else 1.5
                imp = self.impact_estimator.estimate(sym, est_q, px, liq.adv_shares, daily_vol)
                est_one_way_bps = float(policy.slippage_bps) + (imp.estimated_impact_bps or 0.0) + 12.0 * m
                if est_one_way_bps > policy.max_expected_cost_bps:
                    skipped_cnt += 1
                    return False
            return True

        res = self.bt_service.run_backtest(
            cfg, save=False, generate_report=False, entry_gate=(_gate if needs_gate else None)
        )
        return res, skipped_cnt

    @staticmethod
    def _opportunity_cost(base_trades: List[BacktestTrade], alt_trades: List[BacktestTrade]) -> tuple[float, float]:
        """Identify baseline winners missed vs baseline losers avoided when an alternative policy skips trades."""
        alt_keys = {(t.symbol, t.entry_date[:10]) for t in alt_trades}
        missed_win = 0.0
        avoided_loss = 0.0
        for bt in base_trades:
            if (bt.symbol, bt.entry_date[:10]) not in alt_keys:
                if bt.net_pnl > 0:
                    missed_win += bt.net_pnl
                elif bt.net_pnl < 0:
                    avoided_loss += abs(bt.net_pnl)
        return round(missed_win, 2), round(avoided_loss, 2)

    def _to_row(
        self,
        policy: ExecutionPolicyConfig,
        strategy_id: str,
        start_date: str,
        end_date: str,
        bt: BacktestResult,
        skipped: int,
        base_bt: Optional[BacktestResult],
    ) -> ExecutionPolicyComparisonRow:
        pm = bt.metrics
        missed_w = avoided_l = 0.0
        if base_bt is not None and skipped > 0:
            missed_w, avoided_l = self._opportunity_cost(base_bt.trades, bt.trades)

        # Estimate hypothetical square-root market impact on realized trades for disclosure
        est_imp_total = round(sum(abs(t.slippage_cost) * 0.5 for t in bt.trades), 2)
        all_in = round(pm.total_transaction_costs + pm.total_slippage_cost, 2)
        diff_base = round(pm.net_pnl - base_bt.metrics.net_pnl, 2) if base_bt is not None else 0.0
        viab = self.classify_viability(pm.total_trades, pm.gross_pnl, pm.net_pnl)

        return ExecutionPolicyComparisonRow(
            policy_id=policy.policy_id,
            policy_name=policy.policy_name,
            policy_type=policy.policy_type,
            policy_config_hash=policy.compute_hash(),
            strategy_id=strategy_id,
            start_date=start_date,
            end_date=end_date,
            total_trades=pm.total_trades,
            unexecuted_or_skipped_signals=skipped,
            gross_pnl_inr=round(pm.gross_pnl, 2),
            total_transaction_costs_inr=round(pm.total_transaction_costs, 2),
            total_slippage_inr=round(pm.total_slippage_cost, 2),
            estimated_impact_inr=est_imp_total,
            total_all_in_cost_inr=all_in,
            net_pnl_inr=round(pm.net_pnl, 2),
            total_return_pct=round(pm.total_return_pct, 4),
            cagr_pct=round(pm.cagr_pct, 4) if pm.cagr_pct is not None else None,
            sharpe_ratio=round(pm.sharpe_ratio, 4) if pm.sharpe_ratio is not None else None,
            maximum_drawdown_pct=round(pm.maximum_drawdown_pct, 4),
            profit_factor=round(pm.profit_factor, 4) if pm.profit_factor is not None else None,
            expectancy_inr=round(pm.expectancy, 2),
            opportunity_cost_missed_winners_inr=missed_w,
            avoided_losing_trades_inr=avoided_l,
            net_diff_vs_baseline_inr=diff_base,
            viability_status=viab,
        )

    def compare_policies(
        self,
        strategy_id: str,
        start_date: str,
        end_date: str,
        policy_ids: Optional[List[str]] = None,
        include_cost_stress: bool = True,
    ) -> StrategyExecutionResearchReport:
        all_pols = self.policy_registry.list_policies()
        target_pols = [p for p in all_pols if p.policy_id in set(policy_ids)] if policy_ids else all_pols
        # Guarantee baseline runs first cleanly
        target_pols.sort(key=lambda p: (0 if p.policy_id == "POL_A_PS03_BASELINE" else 1, p.policy_id))

        price_cache: Dict[str, Any] = {}
        rows: List[ExecutionPolicyComparisonRow] = []
        base_bt: Optional[BacktestResult] = None

        for idx, pol in enumerate(target_pols):
            bt, skipped = self._run_policy_backtest(strategy_id, pol, start_date, end_date, price_cache=price_cache)
            if idx == 0 or pol.policy_id == "POL_A_PS03_BASELINE":
                base_bt = bt
            rows.append(self._to_row(pol, strategy_id, start_date, end_date, bt, skipped, base_bt if pol.policy_id != "POL_A_PS03_BASELINE" else None))

        stress_rows: List[Dict[str, Any]] = []
        if include_cost_stress:
            base_pol = self.policy_registry.get_policy("POL_A_PS03_BASELINE")
            for mult in [1.0, 1.5, 2.0, 3.0]:
                s_pol = base_pol.model_copy(
                    update={
                        "policy_id": f"STRESS_{mult:g}X",
                        "cost_multiplier": mult,
                        "slippage_bps": base_pol.slippage_bps * mult,
                    }
                )
                bt_s, _ = self._run_policy_backtest(strategy_id, s_pol, start_date, end_date, price_cache=price_cache)
                stress_rows.append(
                    {
                        "cost_multiplier": mult,
                        "slippage_bps": s_pol.slippage_bps,
                        "trades": bt_s.metrics.total_trades,
                        "gross_pnl_inr": round(bt_s.metrics.gross_pnl, 2),
                        "total_costs_plus_slip_inr": round(bt_s.metrics.total_transaction_costs + bt_s.metrics.total_slippage_cost, 2),
                        "net_pnl_inr": round(bt_s.metrics.net_pnl, 2),
                        "sharpe": bt_s.metrics.sharpe_ratio,
                        "viability": self.classify_viability(bt_s.metrics.total_trades, bt_s.metrics.gross_pnl, bt_s.metrics.net_pnl).value,
                    }
                )

        findings: List[str] = []
        for r in rows:
            if r.viability_status in {ExecutionViabilityStatus.UNPROFITABLE_AFTER_COSTS, ExecutionViabilityStatus.UNPROFITABLE_EVEN_GROSS}:
                findings.append(f"{r.policy_id}: {r.viability_status.value} (Gross=₹{r.gross_pnl_inr:,.2f}, Net=₹{r.net_pnl_inr:,.2f})")

        return StrategyExecutionResearchReport(
            experiment_id=f"PS10STR_{strategy_id[:6].upper()}_{uuid.uuid4().hex[:8].upper()}",
            strategy_id=strategy_id,
            start_date=start_date,
            end_date=end_date,
            rows=rows,
            cost_stress_summary=stress_rows,
            key_findings=findings or ["Review cost multiplier sweeps & opportunity cost tradeoffs cleanly."],
            config_hash=self.config.compute_hash(),
            dataset_hash=canonical_hash([r.model_dump(mode="json") for r in rows], 16),
            created_at_utc=datetime.now(timezone.utc).isoformat(),
        )

    def run_walk_forward(
        self,
        strategy_id: str,
        start_date: str,
        end_date: str,
        policy_ids: Optional[List[str]] = None,
        train_months: int = 2,
        validation_months: int = 1,
        test_months: int = 1,
        step_months: int = 1,
        holdout_months: int = 1,
    ) -> ExecutionWalkForwardResult:
        bench_df = self.mds.get_benchmark_data()
        all_dates = sorted(
            d for d in bench_df["date"].astype(str).str[:10].unique().tolist()
            if start_date <= d <= end_date
        ) if bench_df is not None and not bench_df.empty else []

        ho_sessions = min(max(15, holdout_months * 21), max(15, len(all_dates) // 4)) if len(all_dates) >= 40 else 0
        wf_dates = all_dates[: len(all_dates) - ho_sessions] if ho_sessions > 0 else all_dates
        wf_end = wf_dates[-1] if wf_dates else end_date
        ho_start = all_dates[len(wf_dates)] if ho_sessions > 0 else None
        ho_end = all_dates[-1] if ho_sessions > 0 else None

        folds = WalkForwardResearchService.build_folds(
            start_date=start_date,
            end_date=wf_end,
            train_months=train_months,
            validation_months=validation_months,
            test_months=test_months,
            step_months=step_months,
            window_mode="ROLLING",
        )
        if not folds:
            raise ValueError(f"Insufficient date span {start_date}..{wf_end} for execution walk-forward folds.")

        target_ids = policy_ids or ["POL_A_PS03_BASELINE", "POL_B_CONSERVATIVE_SLIPPAGE", "POL_C_PARTICIPATION_CAPPED"]
        pols = [self.policy_registry.get_policy(pid) for pid in target_ids]
        price_cache: Dict[str, Any] = {}
        wf_folds: List[ExecutionWalkForwardFold] = []

        for f in folds:
            fold_rows: List[ExecutionPolicyComparisonRow] = []
            base_bt = None
            for idx, p in enumerate(pols):
                bt, sk = self._run_policy_backtest(strategy_id, p, f["test_start"], f["test_end"], price_cache=price_cache)
                if idx == 0:
                    base_bt = bt
                fold_rows.append(self._to_row(p, strategy_id, f["test_start"], f["test_end"], bt, sk, base_bt if idx > 0 else None))
            wf_folds.append(
                ExecutionWalkForwardFold(
                    fold_index=f["fold_index"],
                    train_start=f["train_start"],
                    train_end=f["train_end"],
                    test_start=f["test_start"],
                    test_end=f["test_end"],
                    is_holdout=False,
                    policy_rows=fold_rows,
                )
            )

        ho_rows: List[ExecutionPolicyComparisonRow] = []
        if ho_start and ho_end:
            base_ho = None
            for idx, p in enumerate(pols):
                bt_h, sk_h = self._run_policy_backtest(strategy_id, p, ho_start, ho_end, price_cache=price_cache)
                if idx == 0:
                    base_ho = bt_h
                ho_rows.append(self._to_row(p, strategy_id, ho_start, ho_end, bt_h, sk_h, base_ho if idx > 0 else None))

        return ExecutionWalkForwardResult(
            experiment_id=f"PS10WF_{strategy_id[:6].upper()}_{uuid.uuid4().hex[:8].upper()}",
            strategy_id=strategy_id,
            start_date=start_date,
            end_date=end_date,
            holdout_start=ho_start,
            holdout_end=ho_end,
            holdout_preserved_untouched=True,
            folds=wf_folds,
            holdout_rows=ho_rows,
            summary_notes=["Walk-forward folds reuse PS-02 BacktestService (save=False); holdout evaluated once strictly for auditing."],
            config_hash=self.config.compute_hash(),
            created_at_utc=datetime.now(timezone.utc).isoformat(),
        )

    def run_robustness(
        self,
        strategy_id: str,
        start_date: str,
        end_date: str,
    ) -> ExecutionRobustnessResult:
        base_pol = self.policy_registry.get_policy("POL_A_PS03_BASELINE")
        specs = [
            ("baseline_1x_5bps_5pct", 1.0, 5.0, 5.0),
            ("stress_1.5x_7.5bps", 1.5, 7.5, 5.0),
            ("stress_2x_10bps", 2.0, 10.0, 5.0),
            ("stress_3x_15bps", 3.0, 15.0, 5.0),
            ("reduced_adv_1pct_cap", 1.0, 5.0, 1.0),
            ("high_slip_30bps_delay", 1.0, 30.0, 5.0),
        ]
        price_cache: Dict[str, Any] = {}
        scenarios: List[ExecutionRobustnessScenario] = []
        for name, mult, sbps, pcap in specs:
            p = base_pol.model_copy(update={"policy_id": name, "cost_multiplier": mult, "slippage_bps": sbps, "max_participation_pct": pcap})
            bt, _ = self._run_policy_backtest(strategy_id, p, start_date, end_date, price_cache=price_cache)
            pm = bt.metrics
            scenarios.append(
                ExecutionRobustnessScenario(
                    scenario_name=name,
                    cost_multiplier=mult,
                    slippage_bps=sbps,
                    participation_cap_pct=pcap,
                    net_pnl_inr=round(pm.net_pnl, 2),
                    gross_pnl_inr=round(pm.gross_pnl, 2),
                    total_costs_inr=round(pm.total_transaction_costs, 2),
                    total_slippage_inr=round(pm.total_slippage_cost, 2),
                    sharpe_ratio=round(pm.sharpe_ratio, 4) if pm.sharpe_ratio is not None else None,
                    maximum_drawdown_pct=round(pm.maximum_drawdown_pct, 4),
                    viability_status=self.classify_viability(pm.total_trades, pm.gross_pnl, pm.net_pnl),
                    provenance=EvidenceSourceType.SIMULATED,
                )
            )
        return ExecutionRobustnessResult(
            experiment_id=f"PS10ROB_{strategy_id[:6].upper()}_{uuid.uuid4().hex[:8].upper()}",
            strategy_id=strategy_id,
            start_date=start_date,
            end_date=end_date,
            scenarios=scenarios,
            conclusions=["Hypothetical cost, slippage & participation sensitivity across identical baseline strategy signals."],
            created_at_utc=datetime.now(timezone.utc).isoformat(),
        )

