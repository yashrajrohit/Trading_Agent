"""
Stage 3: Strategy Performance Intelligence & Cost-Adjusted Returns Analyzer (PS-11).
Reuses PS-02 backtest outputs, PS-07 research history, and PS-10 cost sensitivity.
Computes rolling metrics strictly in trading sessions (never calendar days).
"""

from datetime import datetime, timezone
import math
from typing import Dict, List, Optional
import uuid
import numpy as np

from backend.strategy_intelligence.adapters.platform_adapters import (
    PlatformDataAdapter,
    StrategyBacktestBundle,
)
from backend.strategy_intelligence.config import StrategyIntelligenceConfig
from backend.strategy_intelligence.enums import ProvenanceTag
from backend.strategy_intelligence.schemas import (
    RollingWindowStats,
    StrategyCostSensitivitySummary,
    StrategyPerformanceReport,
    StrategyPerformanceSnapshot,
)


class StrategyPerformanceAnalyzer:
    """Computes full, rolling trading-session, persistence, and cost-adjusted strategy metrics."""

    TRADING_DAYS_PER_YEAR = 252.0

    def __init__(
        self,
        config: Optional[StrategyIntelligenceConfig] = None,
        adapter: Optional[PlatformDataAdapter] = None,
    ):
        self.config = config or StrategyIntelligenceConfig()
        self.adapter = adapter or PlatformDataAdapter(config=self.config)

    @staticmethod
    def _compute_series_stats(daily_rets: List[float]) -> Dict[str, Optional[float]]:
        if not daily_rets or len(daily_rets) < 2:
            return {
                "cum_ret_pct": None,
                "ann_vol_pct": None,
                "sharpe": None,
                "sortino": None,
                "max_dd_pct": None,
            }
        arr = np.array(daily_rets, dtype=float)
        eq = np.cumprod(1.0 + arr)
        cum_ret = (float(eq[-1]) - 1.0) * 100.0
        peak = np.maximum.accumulate(eq)
        dd = np.where(peak > 0, (peak - eq) / peak * 100.0, 0.0)
        max_dd = float(np.max(dd)) if dd.size > 0 else 0.0

        std = float(np.std(arr, ddof=1))
        ann_vol = std * math.sqrt(252.0) * 100.0 if std > 1e-12 else 0.0
        mean_r = float(np.mean(arr))
        sharpe = (mean_r / std) * math.sqrt(252.0) if std > 1e-12 else None

        downside = arr[arr < 0.0]
        down_std = float(np.std(downside, ddof=1)) if len(downside) >= 2 else 0.0
        sortino = (mean_r / down_std) * math.sqrt(252.0) if down_std > 1e-12 else None

        return {
            "cum_ret_pct": round(cum_ret, 2),
            "ann_vol_pct": round(ann_vol, 2),
            "sharpe": round(sharpe, 3) if sharpe is not None else None,
            "sortino": round(sortino, 3) if sortino is not None else None,
            "max_dd_pct": round(max_dd, 2),
        }

    def compute_rolling_windows(self, daily_returns: List[float]) -> List[RollingWindowStats]:
        out: List[RollingWindowStats] = []
        n = len(daily_returns)
        for win in self.config.adaptive.rolling_windows_sessions:
            if n < win:
                out.append(
                    RollingWindowStats(
                        window_sessions=win,
                        observations_available=n,
                        sufficient_sample=False,
                    )
                )
                continue
            sub = daily_returns[-win:]
            st = self._compute_series_stats(sub)
            out.append(
                RollingWindowStats(
                    window_sessions=win,
                    observations_available=win,
                    sufficient_sample=True,
                    cumulative_return_pct=st["cum_ret_pct"],
                    annualized_volatility_pct=st["ann_vol_pct"],
                    sharpe_ratio=st["sharpe"],
                    max_drawdown_pct=st["max_dd_pct"],
                )
            )
        return out

    def compute_persistence_score(self, daily_returns: List[float], ps07_info: Optional[Dict]) -> Optional[float]:
        """Fraction of non-overlapping 20-session sub-blocks with positive return merged with PS-07 WF consistency."""
        if len(daily_returns) < 40:
            return None
        block = 20
        pos_blocks = 0
        tot_blocks = 0
        for i in range(0, len(daily_returns) - block + 1, block):
            sub = daily_returns[i : i + block]
            tot_blocks += 1
            eq = float(np.prod(1.0 + np.array(sub, dtype=float)))
            if eq > 1.0:
                pos_blocks += 1
        ret_persist = (pos_blocks / tot_blocks) if tot_blocks > 0 else 0.0
        wf_cnt = int((ps07_info or {}).get("walk_forward_folds_count", 0))
        wf_pos = int((ps07_info or {}).get("walk_forward_profitable_folds", 0))
        if wf_cnt > 0:
            wf_persist = wf_pos / wf_cnt
            return round(0.5 * ret_persist + 0.5 * wf_persist, 3)
        return round(ret_persist, 3)

    def analyze_strategy(
        self,
        bundle: StrategyBacktestBundle,
        strategy_version: str = "1.0.0",
        ps07_info: Optional[Dict] = None,
        run_cost_stress: bool = False,
    ) -> StrategyPerformanceSnapshot:
        sid = bundle.strategy_id
        warns: List[str] = []
        sess = len(bundle.dates)
        init_cap = bundle.initial_capital if bundle.initial_capital > 0 else 1_000_000.0
        gross_ret_pct = round((bundle.gross_pnl / init_cap) * 100.0, 2)
        net_ret_pct = round((bundle.net_pnl / init_cap) * 100.0, 2)
        stats = self._compute_series_stats(bundle.daily_returns)

        cagr_pct = None
        if sess >= 20 and bundle.final_equity > 0 and init_cap > 0:
            years = sess / self.TRADING_DAYS_PER_YEAR
            if years > 0:
                cagr_pct = round(((bundle.final_equity / init_cap) ** (1.0 / years) - 1.0) * 100.0, 2)

        calmar = None
        if cagr_pct is not None and bundle.max_drawdown_pct > 0:
            calmar = round(cagr_pct / bundle.max_drawdown_pct, 3)

        win_rate = round(100.0 * bundle.winning_trades / bundle.total_trades, 2) if bundle.total_trades > 0 else None
        wins_pnl = [float(t["net_pnl"]) for t in bundle.trades if float(t.get("net_pnl", 0.0)) > 0]
        loss_pnl = [abs(float(t["net_pnl"])) for t in bundle.trades if float(t.get("net_pnl", 0.0)) < 0]
        avg_win = round(sum(wins_pnl) / len(wins_pnl), 2) if wins_pnl else None
        avg_loss = round(sum(loss_pnl) / len(loss_pnl), 2) if loss_pnl else None

        months = max(1.0, sess / 21.0)
        freq_pm = round(bundle.total_trades / months, 2) if bundle.total_trades > 0 else 0.0
        if bundle.total_trades == 0:
            warns.append("ZERO_TRADES_EXECUTED: Zero-variance return stream cannot claim risk-free diversification.")

        wf_cnt = int((ps07_info or {}).get("walk_forward_folds_count", 0))
        wf_pos = int((ps07_info or {}).get("walk_forward_profitable_folds", 0))
        wf_cons = round(100.0 * wf_pos / wf_cnt, 2) if wf_cnt > 0 else None

        # Cost sensitivity (from realized trade costs + optional 1.5x/2x replay)
        tot_notional = sum(float(t.get("entry_price", 0.0)) * int(t.get("quantity", 0)) for t in bundle.trades) * 2.0
        tot_cost = bundle.total_transaction_costs + bundle.total_slippage_cost
        drag_bps = round((tot_cost / tot_notional) * 10000.0, 2) if tot_notional > 0 else None
        net_1_5x = None
        net_2x = None
        if run_cost_stress and bundle.total_trades > 0:
            b15 = self.adapter.load_strategy_backtest_bundle(
                sid, bundle.start_date, bundle.end_date, cost_multiplier=1.5, slippage_bps=7.5, prefer_persisted_db=False
            )
            b20 = self.adapter.load_strategy_backtest_bundle(
                sid, bundle.start_date, bundle.end_date, cost_multiplier=2.0, slippage_bps=10.0, prefer_persisted_db=False
            )
            net_1_5x = round((b15.net_pnl / init_cap) * 100.0, 2)
            net_2x = round((b20.net_pnl / init_cap) * 100.0, 2)

        cost_sens = StrategyCostSensitivitySummary(
            gross_return_pct=gross_ret_pct,
            net_return_1x_pct=net_ret_pct,
            net_return_1_5x_pct=net_1_5x,
            net_return_2x_pct=net_2x,
            total_transaction_cost_inr=round(bundle.total_transaction_costs, 2),
            total_slippage_inr=round(bundle.total_slippage_cost, 2),
            cost_drag_bps=drag_bps,
            cost_sensitive=(gross_ret_pct > 0 and net_ret_pct <= 0) or (net_2x is not None and net_2x < net_ret_pct - 0.5),
        )

        # Out-of-sample tail split check (second half of window treated only as descriptive split if >= 40 sessions)
        oos_sharpe = oos_ret = None
        if sess >= 40:
            half = sess // 2
            st_oos = self._compute_series_stats(bundle.daily_returns[half:])
            oos_sharpe = st_oos["sharpe"]
            oos_ret = st_oos["cum_ret_pct"]

        return StrategyPerformanceSnapshot(
            snapshot_id=f"PS11PRF_{sid[:6].upper()}_{uuid.uuid4().hex[:6].upper()}",
            strategy_id=sid,
            strategy_version=strategy_version,
            start_date=bundle.start_date,
            end_date=bundle.end_date,
            trading_sessions=sess,
            total_trades=bundle.total_trades,
            gross_return_pct=gross_ret_pct,
            net_return_pct=net_ret_pct,
            cagr_pct=cagr_pct,
            sharpe_ratio=stats["sharpe"] if bundle.total_trades > 0 else None,
            sortino_ratio=stats["sortino"] if bundle.total_trades > 0 else None,
            max_drawdown_pct=round(max(bundle.max_drawdown_pct or 0.0, stats["max_dd_pct"] or 0.0), 2),
            calmar_ratio=calmar,
            profit_factor=bundle.profit_factor,
            expectancy_inr=bundle.expectancy_inr,
            win_rate_pct=win_rate,
            avg_win_inr=avg_win,
            avg_loss_inr=avg_loss,
            turnover_ratio=round(bundle.turnover_ratio, 3),
            trade_frequency_per_month=freq_pm,
            avg_exposure_pct=bundle.avg_exposure_pct,
            annualized_volatility_pct=stats["ann_vol_pct"],
            oos_sharpe=oos_sharpe if bundle.total_trades > 0 else None,
            oos_net_return_pct=oos_ret if bundle.total_trades > 0 else None,
            walk_forward_consistency_pct=wf_cons,
            persistence_score=self.compute_persistence_score(bundle.daily_returns, ps07_info) if bundle.total_trades > 0 else None,
            rolling_stats=self.compute_rolling_windows(bundle.daily_returns),
            cost_sensitivity=cost_sens,
            daily_dates=bundle.dates,
            daily_returns=bundle.daily_returns,
            provenance=ProvenanceTag.OBSERVED_RESEARCH_RECORD if bundle.from_persisted_db else ProvenanceTag.REPLAYED_BACKTEST_SIMULATION,
            warnings=warns,
            created_at_utc=datetime.now(timezone.utc).isoformat(),
        )

    def analyze_universe(
        self,
        bundles: Dict[str, StrategyBacktestBundle],
        versions: Optional[Dict[str, str]] = None,
        ps07_map: Optional[Dict[str, Dict]] = None,
        run_cost_stress: bool = False,
    ) -> StrategyPerformanceReport:
        snaps: List[StrategyPerformanceSnapshot] = []
        s_dates: List[str] = []
        e_dates: List[str] = []
        for sid in sorted(bundles.keys()):
            b = bundles[sid]
            s_dates.append(b.start_date)
            e_dates.append(b.end_date)
            snaps.append(
                self.analyze_strategy(
                    bundle=b,
                    strategy_version=(versions or {}).get(sid, "1.0.0"),
                    ps07_info=(ps07_map or {}).get(sid),
                    run_cost_stress=run_cost_stress,
                )
            )
        return StrategyPerformanceReport(
            report_id=f"PS11PER_{uuid.uuid4().hex[:10].upper()}",
            start_date=min(s_dates) if s_dates else "",
            end_date=max(e_dates) if e_dates else "",
            snapshots=snaps,
            limitations=[
                "Metrics reflect PS-02 simulated EOD cash-equity backtests; no live paper fills exist yet in SIGNAL_ONLY.",
                "Rolling windows require full trading-session samples (20/60/120/252); calendar days are never substituted.",
            ],
            created_at_utc=datetime.now(timezone.utc).isoformat(),
        )

