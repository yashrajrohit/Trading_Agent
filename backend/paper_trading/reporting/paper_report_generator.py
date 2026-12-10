"""
Paper Trading Report Generator for PS-03 (Markdown, JSON, and CSV exports).
"""

import csv
import io
import json
from typing import Dict, Any, List

from backend.paper_trading.schemas.account_schema import PaperAccount
from backend.paper_trading.schemas.fill_schema import PaperFill, PaperPosition
from backend.paper_trading.schemas.order_schema import PaperOrder


class PaperReportGenerator:
    """Formats paper account, daily performance, execution, and trade logs."""

    @staticmethod
    def _fmt(val: Any, suffix: str = "") -> str:
        if val is None:
            return "N/A"
        if isinstance(val, float):
            return f"{val:,.2f}{suffix}"
        return f"{val}{suffix}"

    @classmethod
    def daily_summary_to_markdown(
        cls,
        summary: Dict[str, Any],
        positions: List[PaperPosition],
        open_orders: List[PaperOrder],
    ) -> str:
        lines = [
            f"# PS-03 Paper Trading Daily Report — `{summary['account_name']}` (`{summary['account_id']}`)",
            "",
            f"> **Notice**: {summary['disclaimer']}",
            "",
            "## 1. Account & Capital Summary",
            "| Metric | Value | Metric | Value |",
            "| :--- | :--- | :--- | :--- |",
            f"| **Session Date** | {summary['session_date']} | **Market Regime** | `{summary['market_regime']}` |",
            f"| **Initial Capital** | ₹{summary['initial_capital']:,.2f} | **Ending Equity** | **₹{summary['ending_equity']:,.2f}** |",
            f"| **Current Cash** | ₹{summary['current_cash']:,.2f} | **Available Cash** | ₹{summary['available_cash']:,.2f} |",
            f"| **Reserved Cash** | ₹{summary['reserved_cash']:,.2f} | **Deployed Capital** | ₹{summary['deployed_capital']:,.2f} |",
            f"| **Realized P&L** | ₹{summary['realized_pnl']:+,.2f} | **Unrealized P&L** | ₹{summary['unrealized_pnl']:+,.2f} |",
            f"| **Daily Return** | {summary['daily_return_pct']:+.2f}% | **Cumulative Return** | {summary['cumulative_return_pct']:+.2f}% |",
            f"| **Max Drawdown** | {summary['maximum_drawdown_pct']:.2f}% | **Kill Switch** | `{summary['kill_switch_state']}` |",
            "",
            "## 2. Execution & Order Flow",
            f"- **Signals Observed**: {summary['signals_observed']} | **Risk Rejections**: {summary['risk_rejections']}",
            f"- **Orders**: Submitted {summary['orders_submitted']} | Accepted {summary['orders_accepted']} | "
            f"Filled {summary['orders_filled']} | Partial {summary['orders_partially_filled']} | "
            f"Rejected {summary['orders_rejected']} | Cancelled {summary['orders_cancelled']} | Expired {summary['orders_expired']}",
            f"- **Fill Rate**: {cls._fmt(summary['fill_rate_pct'], '%')} | **Avg Execution Latency**: {cls._fmt(summary['avg_execution_latency_ms'], ' ms')}",
            f"- **Simulated Costs**: Transaction Costs ₹{summary['total_costs']:,.2f} | Slippage ₹{summary['total_slippage']:,.2f}",
            "",
            "## 3. Closed Trade Performance",
            f"- **Closed Trades**: {summary['total_closed_trades']} (Win: {summary['winning_trades']} / Loss: {summary['losing_trades']}) | "
            f"**Win Rate**: {cls._fmt(summary['win_rate_pct'], '%')} | **Profit Factor**: {cls._fmt(summary['profit_factor'])} | "
            f"**Expectancy**: ₹{cls._fmt(summary['expectancy'])}",
            "",
        ]

        if summary.get("strategy_attribution"):
            lines.append("## 4. Strategy Attribution")
            lines.append("| Strategy | Trades | Win Rate % | Net P&L (₹) | Tx Costs (₹) |")
            lines.append("| :--- | :---: | :---: | :---: | :---: |")
            for row in summary["strategy_attribution"]:
                lines.append(
                    f"| `{row['strategy_id']}` | {row['trades']} | {row['win_rate_pct']:.2f}% | "
                    f"₹{row['net_pnl']:+,.2f} | ₹{row['transaction_costs']:,.2f} |"
                )
            lines.append("")

        lines.append(f"## 5. Open Positions ({len(positions)})")
        if not positions:
            lines.append("_No open positions._")
        else:
            lines.append("| Symbol | Qty | Unreserved | Avg Entry ₹ | Current ₹ | Mkt Value ₹ | Unrealized P&L | Stale? |")
            lines.append("| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |")
            for p in positions:
                lines.append(
                    f"| {p.symbol} | {p.net_quantity} | {p.unreserved_quantity} | ₹{p.average_entry_price:,.2f} | "
                    f"₹{p.current_price:,.2f} | ₹{p.market_value:,.2f} | ₹{p.unrealized_pnl:+,.2f} | {p.is_stale_valuation} |"
                )
        lines.append("")

        lines.append(f"## 6. Open Orders ({len(open_orders)})")
        if not open_orders:
            lines.append("_No active open orders._")
        else:
            lines.append("| Order ID | Symbol | Side | Type | Qty | Filled | Status | Limit / Trigger |")
            lines.append("| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :--- |")
            for o in open_orders:
                lines.append(
                    f"| `{o.order_id}` | {o.symbol} | {o.side.value} | {o.order_type.value} | {o.quantity} | "
                    f"{o.filled_quantity} | `{o.order_status.value}` | lim={o.limit_price} trig={o.trigger_price} |"
                )
        lines.append("")
        return "\n".join(lines)

    @staticmethod
    def to_json(payload: Any, indent: int = 2) -> str:
        return json.dumps(payload, indent=indent, default=str)

    @staticmethod
    def fills_to_csv(fills: List[PaperFill]) -> str:
        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow([
            "fill_id", "order_id", "account_id", "symbol", "side", "quantity",
            "reference_price", "fill_price", "slippage_bps", "slippage_amount",
            "transaction_cost", "realized_pnl", "market_source", "fill_timestamp",
        ])
        for f in fills:
            writer.writerow([
                f.fill_id, f.order_id, f.account_id, f.symbol, f.side.value, f.quantity,
                f.reference_price, f.fill_price, f.slippage_bps, f.slippage_amount,
                f.cost_breakdown.total_transaction_cost, f.realized_pnl, f.market_source, f.fill_timestamp,
            ])
        return buf.getvalue()

