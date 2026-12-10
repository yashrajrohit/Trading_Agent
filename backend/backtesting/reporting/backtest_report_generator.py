"""
Comprehensive Backtest Report Generator for PS-02.
Produces JSON and Markdown reports covering Executive Summary, Equity Curve,
Monthly Performance, Trade History, Strategy Comparison, Risk Analysis,
Execution Cost Analysis, and Research/Data-Quality Limitations.
"""

from pathlib import Path
from typing import List, Dict, Any, Optional

from backend.config.settings import settings
from backend.utils.helpers import atomic_write
from backend.backtesting.schemas.backtest_schema import BacktestResult
from backend.backtesting.schemas.performance_schema import CostSensitivityResult


class BacktestReportGenerator:
    """Formats BacktestResult and comparisons as Markdown or JSON."""

    @staticmethod
    def to_json(result: BacktestResult, indent: int = 2) -> str:
        return result.model_dump_json(indent=indent)

    @staticmethod
    def _fmt_opt(val: Optional[float], suffix: str = "", decimals: int = 2) -> str:
        if val is None:
            return "N/A"
        return f"{val:.{decimals}f}{suffix}"

    @classmethod
    def to_markdown(cls, result: BacktestResult, max_trades_rows: int = 50) -> str:
        r = result.run
        m = result.metrics
        b = result.benchmark_comparison
        ex = result.execution_stats
        rel = result.reliability
        rs = result.risk_summary

        lines = []
        lines.append(f"# PS-02 Backtest Report — {r.backtest_name} (`{r.backtest_id}`)")
        lines.append("")

        # 1. Executive Summary
        lines.append("## 1. Executive Summary")
        lines.append("| Metric | Value | Metric | Value |")
        lines.append("| :--- | :--- | :--- | :--- |")
        lines.append(f"| **Backtest ID** | `{r.backtest_id}` | **Status** | `{r.status.value}` |")
        lines.append(f"| **Date Range** | {r.start_date} to {r.end_date} ({m.trading_sessions} sessions) | **Universe** | {r.universe} (`{r.historical_universe_methodology}`) |")
        lines.append(f"| **Initial Capital** | ₹{m.initial_capital:,.2f} | **Final Equity** | **₹{m.final_equity:,.2f}** |")
        lines.append(f"| **Total Net Return** | **{m.total_return_pct:+.2f}%** (₹{m.net_pnl:+,.2f}) | **CAGR** | {cls._fmt_opt(m.cagr_pct, '%')} |")
        lines.append(f"| **Benchmark ({b.benchmark_symbol})** | {cls._fmt_opt(b.benchmark_total_return_pct, '%')} | **Excess Return** | {cls._fmt_opt(b.excess_return_pct, '%')} |")
        lines.append(f"| **Maximum Drawdown** | {m.maximum_drawdown_pct:.2f}% | **Longest Underwater** | {m.longest_underwater_days} sessions |")
        lines.append(f"| **Sharpe Ratio** | {cls._fmt_opt(m.sharpe_ratio, '', 3)} | **Sortino Ratio** | {cls._fmt_opt(m.sortino_ratio, '', 3)} |")
        lines.append(f"| **Calmar Ratio** | {cls._fmt_opt(m.calmar_ratio, '', 3)} | **Profit Factor** | {cls._fmt_opt(m.profit_factor)} |")
        lines.append(f"| **Total Trades** | {m.total_trades} | **Win Rate** | {m.win_rate_pct:.2f}% ({m.winning_trades}W / {m.losing_trades}L) |")
        lines.append(f"| **Expectancy / Trade** | ₹{m.expectancy:+,.2f} | **Avg Realized R** | {cls._fmt_opt(m.average_realized_r_multiple, 'R', 3)} |")
        lines.append(f"| **Total Tx Costs** | ₹{ex.total_transaction_costs:,.2f} | **Total Slippage** | ₹{ex.total_slippage_cost:,.2f} ({ex.average_slippage_bps:.1f} bps) |")
        lines.append(f"| **Config Hash** | `{r.configuration_hash}` | **Survivorship-Free?** | {'Yes' if r.is_survivorship_bias_free else 'NO (See Limitations)'} |")
        lines.append("")

        # 2. Benchmark & Equity Summary
        lines.append("## 2. Benchmark & Portfolio Utilization")
        lines.append(f"- **Benchmark Convention**: {b.benchmark_convention}")
        lines.append(
            f"- **Benchmark CAGR / MaxDD**: {cls._fmt_opt(b.benchmark_cagr_pct, '%')} / "
            f"{cls._fmt_opt(b.benchmark_max_drawdown_pct, '%')} | "
            f"**Tracking Error**: {cls._fmt_opt(b.tracking_error_pct, '%')} | "
            f"**Information Ratio**: {cls._fmt_opt(b.information_ratio, '', 3)}"
        )
        if b.buy_and_hold is not None:
            bh = b.buy_and_hold
            lines.append(
                f"- **Cost-Matched Same-Universe Buy-and-Hold (`{bh.methodology}`)**: "
                f"Initial ₹{bh.initial_capital:,.2f} -> Final **₹{bh.final_equity:,.2f}** | "
                f"Return **{bh.total_return_pct:+.2f}%** | CAGR {cls._fmt_opt(bh.cagr_pct, '%')} | "
                f"MaxDD {bh.max_drawdown_pct:.2f}% | Strategy Excess vs B&H **{bh.excess_return_vs_bh_pct:+.2f}%** | "
                f"Tx Costs ₹{bh.total_transaction_costs:,.2f} + Slippage ₹{bh.total_slippage_cost:,.2f} | "
                f"Coverage {bh.symbols_purchased}/{bh.symbols_evaluated} ({bh.data_coverage_pct:.1f}%) | "
                f"Unallocated Cash ₹{bh.unallocated_cash:,.2f}"
            )
        lines.append(
            f"- **Capital Utilization**: Avg Exposure {m.average_exposure_pct:.2f}% | "
            f"Max Exposure {m.maximum_exposure_pct:.2f}% | Avg Open Pos {m.average_open_positions:.2f} (Max {m.max_simultaneous_positions}) | "
            f"Turnover {m.turnover_ratio:.2f}x"
        )
        lines.append("")

        # 3. Monthly Performance
        lines.append("## 3. Monthly Performance")
        if not result.monthly_performance:
            lines.append("No monthly snapshots recorded.")
        else:
            win_m = sum(1 for mp in result.monthly_performance if mp.pnl > 0)
            loss_m = sum(1 for mp in result.monthly_performance if mp.pnl < 0)
            best_m = max(result.monthly_performance, key=lambda x: x.return_pct)
            worst_m = min(result.monthly_performance, key=lambda x: x.return_pct)
            lines.append(
                f"- **Winning Months**: {win_m} | **Losing Months**: {loss_m} | "
                f"**Best Month**: {best_m.year_month} ({best_m.return_pct:+.2f}%) | "
                f"**Worst Month**: {worst_m.year_month} ({worst_m.return_pct:+.2f}%)"
            )
            lines.append("")
            lines.append("| Month | Return % | P&L (₹) | Closed Trades |")
            lines.append("| :--- | :---: | :---: | :---: |")
            for mp in result.monthly_performance:
                lines.append(f"| {mp.year_month} | {mp.return_pct:+.2f}% | ₹{mp.pnl:+,.2f} | {mp.trades_closed} |")
        lines.append("")

        # 4. Strategy & Regime Attribution
        lines.append("## 4. Strategy & Regime Attribution")
        if result.strategy_breakdowns:
            lines.append("### By Strategy")
            lines.append("| Strategy | Trades | Win Rate | Net P&L (₹) | Profit Factor | Expectancy (₹) | Avg R | Avg Hold |")
            lines.append("| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |")
            for sb in result.strategy_breakdowns:
                lines.append(
                    f"| `{sb.group_key}` | {sb.total_trades} | {sb.win_rate_pct:.1f}% | "
                    f"₹{sb.net_pnl:+,.2f} | {cls._fmt_opt(sb.profit_factor)} | "
                    f"₹{sb.expectancy:+,.2f} | {cls._fmt_opt(sb.average_r_multiple, 'R', 2)} | {sb.average_holding_period:.1f}d |"
                )
            lines.append("")

        if result.regime_breakdowns:
            lines.append("### By Entry Market Regime")
            lines.append("| Regime | Trades | Win Rate | Net P&L (₹) | Profit Factor | Avg R |")
            lines.append("| :--- | :---: | :---: | :---: | :---: | :---: |")
            for rb in result.regime_breakdowns:
                lines.append(
                    f"| `{rb.group_key}` | {rb.total_trades} | {rb.win_rate_pct:.1f}% | "
                    f"₹{rb.net_pnl:+,.2f} | {cls._fmt_opt(rb.profit_factor)} | {cls._fmt_opt(rb.average_r_multiple, 'R', 2)} |"
                )
            lines.append("")

        # 5. Risk & Execution Analysis
        lines.append("## 5. Risk & Execution Analysis")
        lines.append(
            f"- **Risk Engine**: Profile `{rs.get('risk_profile')}` | Approvals: **{rs.get('total_risk_approvals', 0)}** | "
            f"Rejections: **{rs.get('total_risk_rejections', 0)}** | Daily Loss Breaches: {rs.get('daily_loss_breaches', 0)} | "
            f"Kill-Switch Trips: {rs.get('kill_switch_activations', 0)} | Max Consec. Losses: {m.max_consecutive_losses}"
        )
        lines.append(
            f"- **Order Book**: Submitted {ex.total_orders} | Filled {ex.filled_orders} | Partial {ex.partially_filled_orders} | "
            f"Rejected {ex.rejected_orders} | Expired {ex.expired_orders} | Cancelled {ex.cancelled_orders}"
        )
        lines.append(
            f"- **Daily-Bar Events**: Gap-Through Stops: {ex.gap_through_stop_events} | "
            f"Ambiguous Same-Candle Events: {ex.ambiguous_same_candle_events} (`{result.config.execution_config.ambiguous_candle_policy.value}`)"
        )
        lines.append(
            f"- **Itemized Fees**: Brokerage ₹{ex.total_brokerage:,.2f} | STT ₹{ex.total_stt:,.2f} | "
            f"Exchange ₹{ex.total_exchange_charges:,.2f} | Stamp ₹{ex.total_stamp_duty:,.2f} | "
            f"SEBI ₹{ex.total_sebi_charges:,.2f} | GST ₹{ex.total_gst:,.2f}"
        )
        lines.append("")

        # 6. Statistical Reliability & Research Limitations
        lines.append("## 6. Statistical Reliability & Data Limitations")
        lines.append(
            f"- **Sample**: {rel.sample_classification} | Distinct Regimes: {rel.distinct_regimes_observed} | "
            f"Top-3 Trades Share: {cls._fmt_opt(rel.top_3_trades_pnl_share_pct, '%')} | "
            f"Bootstrap 95% CI (Mean Trade P&L): {rel.bootstrap_mean_trade_pnl_ci95 or 'N/A (<10 trades)'}"
        )
        for w in result.warnings:
            lines.append(f"- **WARNING**: {w}")
        for lim in result.limitations:
            lines.append(f"- **LIMITATION**: {lim}")
        lines.append("")

        # 7. Trade History Sample
        lines.append(f"## 7. Completed Trades ({len(result.trades)} total)")
        if not result.trades:
            lines.append("No closed trades recorded.")
        else:
            lines.append("| Trade ID | Symbol | Strategy | Entry | Exit | Qty | Entry₹ | Exit₹ | Gross P&L | Costs | Net P&L | R | Hold | Exit Reason |")
            lines.append("| :--- | :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :--- |")
            for t in result.trades[:max_trades_rows]:
                lines.append(
                    f"| `{t.trade_id[-5:]}` | {t.symbol} | `{t.strategy_id}` | {t.entry_date} | {t.exit_date} | "
                    f"{t.quantity} | {t.entry_price:.2f} | {t.exit_price:.2f} | ₹{t.gross_pnl:+,.0f} | "
                    f"₹{t.transaction_cost:,.0f} | ₹{t.net_pnl:+,.0f} | {cls._fmt_opt(t.realized_r_multiple, 'R', 2)} | "
                    f"{t.holding_period}d | `{t.exit_reason}` |"
                )
            if len(result.trades) > max_trades_rows:
                lines.append(f"\n*(Showing first {max_trades_rows} of {len(result.trades)} trades; see Parquet/JSON archive for full ledger.)*")
        lines.append("")
        return "\n".join(lines)

    @classmethod
    def comparison_to_markdown(cls, results: Dict[str, BacktestResult]) -> str:
        lines = ["# PS-02 Isolated Strategy Comparison Report", ""]
        lines.append("| Strategy | Trades | Win Rate | Net Return | CAGR | Max DD | Sharpe | Sortino | Profit Factor | Expectancy (₹) | Costs (₹) |")
        lines.append("| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |")
        for strat_id, res in results.items():
            m = res.metrics
            lines.append(
                f"| `{strat_id}` | {m.total_trades} | {m.win_rate_pct:.1f}% | {m.total_return_pct:+.2f}% | "
                f"{cls._fmt_opt(m.cagr_pct, '%')} | {m.maximum_drawdown_pct:.2f}% | "
                f"{cls._fmt_opt(m.sharpe_ratio, '', 2)} | {cls._fmt_opt(m.sortino_ratio, '', 2)} | "
                f"{cls._fmt_opt(m.profit_factor)} | ₹{m.expectancy:+,.0f} | ₹{m.total_transaction_costs:,.0f} |"
            )
        lines.append("")
        return "\n".join(lines)

    @classmethod
    def sensitivity_to_markdown(cls, scenarios: List[CostSensitivityResult]) -> str:
        lines = ["# PS-02 Slippage & Cost Sensitivity Analysis", ""]
        lines.append("| Scenario | Slippage (bps) | Trades | Net P&L (₹) | Net Return % | Tx Costs (₹) | Slippage Cost (₹) | Sharpe | Max DD % |")
        lines.append("| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |")
        for sc in scenarios:
            lines.append(
                f"| **{sc.scenario_name}** | {sc.slippage_bps:.1f} | {sc.total_trades} | ₹{sc.net_pnl:+,.2f} | "
                f"{sc.total_return_pct:+.2f}% | ₹{sc.total_costs:,.2f} | ₹{sc.total_slippage:,.2f} | "
                f"{cls._fmt_opt(sc.sharpe_ratio, '', 2)} | {sc.maximum_drawdown_pct:.2f}% |"
            )
        lines.append("")
        return "\n".join(lines)

    @classmethod
    def save_markdown_report(cls, result: BacktestResult, output_dir: Optional[Path] = None) -> Path:
        target_dir = output_dir or settings.backtests_dir
        target_dir.mkdir(parents=True, exist_ok=True)
        path = target_dir / f"report_{result.run.backtest_id}.md"
        atomic_write(path, lambda tmp: tmp.write_text(cls.to_markdown(result), encoding="utf-8"))
        return path

