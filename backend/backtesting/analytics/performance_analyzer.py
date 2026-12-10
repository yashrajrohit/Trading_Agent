"""
Performance & Statistical Reliability Analyzer for PS-02 Backtesting Engine.
Implements all return, drawdown, Sharpe, Sortino, Calmar, trade statistics,
portfolio utilization, and overfitting/bootstrap reliability checks without NaN/Inf.
"""

import math
from datetime import datetime
from typing import List, Optional
import numpy as np

from backend.backtesting.schemas.execution_schema import ExecutionStatsSummary
from backend.backtesting.schemas.portfolio_schema import BacktestTrade, PortfolioSnapshot
from backend.backtesting.schemas.performance_schema import (
    PerformanceMetrics,
    ReliabilityReport,
)


class PerformanceAnalyzer:
    """Computes audited portfolio and trade metrics from simulated history."""

    @staticmethod
    def _safe_float(val: Optional[float], decimals: int = 2) -> Optional[float]:
        if val is None or math.isnan(val) or math.isinf(val):
            return None
        return round(float(val), decimals)

    @classmethod
    def analyze(
        cls,
        initial_capital: float,
        snapshots: List[PortfolioSnapshot],
        trades: List[BacktestTrade],
        exec_stats: ExecutionStatsSummary,
        risk_free_rate_annual: float = 0.06,
    ) -> PerformanceMetrics:
        """Compute full PerformanceMetrics from daily equity curve and closed trades."""
        if not snapshots:
            return PerformanceMetrics(
                initial_capital=initial_capital,
                final_equity=initial_capital,
                gross_pnl=0.0,
                net_pnl=0.0,
                total_return_pct=0.0,
            )

        final_equity = float(snapshots[-1].total_equity)
        total_ret_pct = ((final_equity - initial_capital) / initial_capital) * 100.0 if initial_capital > 0 else 0.0

        # Elapsed calendar days
        s_dt = datetime.strptime(snapshots[0].timestamp, "%Y-%m-%d").date()
        e_dt = datetime.strptime(snapshots[-1].timestamp, "%Y-%m-%d").date()
        elapsed_days = max(1, (e_dt - s_dt).days)
        cagr_pct = None
        if elapsed_days >= 1 and initial_capital > 0 and final_equity > 0:
            cagr_pct = (((final_equity / initial_capital) ** (365.25 / elapsed_days)) - 1.0) * 100.0

        # Daily returns & Drawdown curve
        equities = [initial_capital] + [float(s.total_equity) for s in snapshots]
        daily_rets_dec = []
        for idx in range(1, len(equities)):
            prev_e = equities[idx - 1]
            cur_e = equities[idx]
            daily_rets_dec.append(((cur_e - prev_e) / prev_e) if prev_e > 0 else 0.0)

        drawdowns = [abs(float(s.drawdown)) for s in snapshots]
        max_dd_pct = max(drawdowns) if drawdowns else 0.0
        avg_dd_pct = float(np.mean(drawdowns)) if drawdowns else 0.0

        # Underwater duration tracking (in trading sessions)
        cur_underwater = 0
        longest_underwater = 0
        for s in snapshots:
            if s.drawdown < -1e-9:
                cur_underwater += 1
                longest_underwater = max(longest_underwater, cur_underwater)
            else:
                cur_underwater = 0

        # Sharpe & Sortino (daily excess returns over daily risk-free rate)
        rf_daily = (1.0 + risk_free_rate_annual) ** (1.0 / 252.0) - 1.0
        excess_rets = np.array(daily_rets_dec, dtype=float) - rf_daily

        sharpe = None
        sortino = None
        if len(excess_rets) >= 2:
            std_dev = float(np.std(excess_rets, ddof=1))
            mean_ex = float(np.mean(excess_rets))
            if std_dev > 1e-12:
                sharpe = math.sqrt(252.0) * (mean_ex / std_dev)

            downside = np.minimum(0.0, excess_rets)
            downside_dev = math.sqrt(float(np.mean(downside ** 2)))
            if downside_dev > 1e-12:
                sortino = math.sqrt(252.0) * (mean_ex / downside_dev)

        calmar = None
        if cagr_pct is not None and max_dd_pct > 1e-9:
            calmar = cagr_pct / max_dd_pct

        # Trade Statistics
        total_trades = len(trades)
        wins = [t for t in trades if t.net_pnl > 0]
        losses = [t for t in trades if t.net_pnl < 0]
        breakevens = [t for t in trades if t.net_pnl == 0]

        gross_pnl = sum(t.gross_pnl for t in trades)
        net_pnl_trades = sum(t.net_pnl for t in trades)
        # Portfolio net P&L from equity delta (captures unrealized + dividends + open costs accurately)
        portfolio_net_pnl = round(final_equity - initial_capital, 2)

        win_rate = (len(wins) / total_trades) * 100.0 if total_trades > 0 else 0.0
        avg_win = float(np.mean([t.net_pnl for t in wins])) if wins else 0.0
        avg_loss = float(np.mean([t.net_pnl for t in losses])) if losses else 0.0
        largest_win = max((t.net_pnl for t in wins), default=0.0)
        largest_loss = min((t.net_pnl for t in losses), default=0.0)

        gross_profit = sum(t.net_pnl for t in wins)
        gross_loss = abs(sum(t.net_pnl for t in losses))
        profit_factor = (gross_profit / gross_loss) if gross_loss > 1e-9 else None

        p_win = len(wins) / total_trades if total_trades > 0 else 0.0
        p_loss = len(losses) / total_trades if total_trades > 0 else 0.0
        expectancy = (p_win * avg_win) - (p_loss * abs(avg_loss))

        r_vals = [t.realized_r_multiple for t in trades if t.realized_r_multiple is not None]
        avg_r = float(np.mean(r_vals)) if r_vals else None

        # Consecutive wins / losses
        max_consec_w, max_consec_l, cur_w, cur_l = 0, 0, 0, 0
        for t in trades:
            if t.net_pnl > 0:
                cur_w += 1
                cur_l = 0
                max_consec_w = max(max_consec_w, cur_w)
            elif t.net_pnl < 0:
                cur_l += 1
                cur_w = 0
                max_consec_l = max(max_consec_l, cur_l)
            else:
                cur_w = 0
                cur_l = 0

        hold_periods = [t.holding_period for t in trades]
        avg_hold = float(np.mean(hold_periods)) if hold_periods else 0.0
        med_hold = float(np.median(hold_periods)) if hold_periods else 0.0

        # Portfolio utilization & turnover
        exposures = [s.portfolio_exposure for s in snapshots]
        avg_exp = float(np.mean(exposures)) if exposures else 0.0
        max_exp = max(exposures) if exposures else 0.0
        open_cnts = [s.open_positions for s in snapshots]
        avg_pos = float(np.mean(open_cnts)) if open_cnts else 0.0
        max_pos = max(open_cnts) if open_cnts else 0

        total_traded_notional = sum((t.entry_price + t.exit_price) * t.quantity for t in trades)
        avg_equity = float(np.mean([s.total_equity for s in snapshots])) if snapshots else initial_capital
        turnover = (total_traded_notional / avg_equity) if avg_equity > 0 else 0.0

        total_tx = exec_stats.total_transaction_costs
        total_slip = exec_stats.total_slippage_cost
        costs_pct_gross = (total_tx / gross_pnl) * 100.0 if gross_pnl > 1e-6 else None

        avg_deployed = float(np.mean([s.invested_capital for s in snapshots])) if snapshots else 0.0
        ret_on_deployed = (portfolio_net_pnl / avg_deployed) * 100.0 if avg_deployed > 1e-6 else None

        return PerformanceMetrics(
            initial_capital=round(initial_capital, 2),
            final_equity=round(final_equity, 2),
            gross_pnl=round(gross_pnl, 2),
            net_pnl=portfolio_net_pnl,
            total_return_pct=round(total_ret_pct, 2),
            cagr_pct=cls._safe_float(cagr_pct, 2),
            elapsed_days=elapsed_days,
            trading_sessions=len(snapshots),
            maximum_drawdown_pct=round(max_dd_pct, 2),
            average_drawdown_pct=round(avg_dd_pct, 2),
            max_drawdown_duration_days=longest_underwater,
            longest_underwater_days=longest_underwater,
            sharpe_ratio=cls._safe_float(sharpe, 3),
            sortino_ratio=cls._safe_float(sortino, 3),
            calmar_ratio=cls._safe_float(calmar, 3),
            total_trades=total_trades,
            winning_trades=len(wins),
            losing_trades=len(losses),
            breakeven_trades=len(breakevens),
            win_rate_pct=round(win_rate, 2),
            average_win=round(avg_win, 2),
            average_loss=round(avg_loss, 2),
            largest_win=round(largest_win, 2),
            largest_loss=round(largest_loss, 2),
            profit_factor=cls._safe_float(profit_factor, 2),
            expectancy=round(expectancy, 2),
            average_realized_r_multiple=cls._safe_float(avg_r, 3),
            max_consecutive_wins=max_consec_w,
            max_consecutive_losses=max_consec_l,
            average_holding_period=round(avg_hold, 2),
            median_holding_period=round(med_hold, 1),
            average_exposure_pct=round(avg_exp, 2),
            maximum_exposure_pct=round(max_exp, 2),
            average_open_positions=round(avg_pos, 2),
            max_simultaneous_positions=max_pos,
            turnover_ratio=round(turnover, 2),
            total_transaction_costs=round(total_tx, 2),
            total_slippage_cost=round(total_slip, 2),
            costs_pct_of_gross_profit=cls._safe_float(costs_pct_gross, 2),
            return_on_deployed_capital_pct=cls._safe_float(ret_on_deployed, 2),
        )

    @staticmethod
    def build_reliability_report(
        trades: List[BacktestTrade],
        snapshots: List[PortfolioSnapshot],
        dq_warnings_count: int = 0,
    ) -> ReliabilityReport:
        """Audit overfitting risk, concentration in top trades, and seeded bootstrap CI."""
        regimes = sorted({s.market_regime for s in snapshots if s.market_regime and s.market_regime != "UNKNOWN"})
        warnings: List[str] = []

        if len(trades) < 30:
            warnings.append(f"Low sample size ({len(trades)} trades < 30); statistical inference is unreliable.")
        if len(regimes) <= 1:
            warnings.append(f"Narrow market regime coverage ({regimes or ['NONE']}); strategy resilience across regimes unverified.")
        if dq_warnings_count > 0:
            warnings.append(f"{dq_warnings_count} historical data quality warnings logged during simulation.")

        net_pnls = [t.net_pnl for t in trades]
        total_net = sum(net_pnls)
        top3_share = None
        heavily_dependent = False

        if len(trades) >= 4 and total_net > 0:
            top3 = sum(sorted(net_pnls, reverse=True)[:3])
            top3_share = round((top3 / total_net) * 100.0, 1)
            if top3_share > 60.0:
                heavily_dependent = True
                warnings.append(f"Top 3 trades account for {top3_share:.1f}% of total net profit (outlier concentration risk).")

        # Deterministic seeded bootstrap 95% CI for mean trade P&L
        ci95 = None
        if len(net_pnls) >= 10:
            rng = np.random.default_rng(seed=42)
            arr = np.array(net_pnls, dtype=float)
            boot_means = [float(np.mean(rng.choice(arr, size=len(arr), replace=True))) for _ in range(500)]
            ci_low, ci_high = np.percentile(boot_means, [2.5, 97.5])
            ci95 = [round(float(ci_low), 2), round(float(ci_high), 2)]

        return ReliabilityReport(
            total_trades=len(trades),
            trading_days=len(snapshots),
            distinct_regimes_observed=regimes,
            top_3_trades_pnl_share_pct=top3_share,
            depends_heavily_on_few_trades=heavily_dependent,
            bootstrap_mean_trade_pnl_ci95=ci95,
            statistical_warnings=warnings,
        )

