"""
Atomic Report & Export Generator for PS-06 Trade Journal & Execution Analytics Engine.
Generates JSON, Markdown, and CSV reports strictly scoped to a single account_id.
"""

import csv
import io
import json
from pathlib import Path
from typing import Any, Dict, List, Optional

from backend.config.settings import settings
from backend.trade_journal.enums import TradeLifecycleStatus
from backend.trade_journal.schemas import (
    BehavioralAnalyticsSummary,
    ExecutionAnalyticsSummary,
    JournalReconciliationReport,
    OverallPerformanceSummary,
    StrategyPerformanceSummary,
    TradeJournalEntry,
    TradeLifecycleEvent,
)
from backend.utils.helpers import atomic_write, get_current_ist_time


class TradeReportGenerator:
    """Produces account-isolated trade journal, execution, strategy, quality, and recon reports."""

    def __init__(self, output_dir: Optional[Path] = None):
        self.output_dir = Path(output_dir or settings.trade_journal_dir)
        self.output_dir.mkdir(parents=True, exist_ok=True)

    @staticmethod
    def _write_text(path: Path, text: str) -> None:
        atomic_write(path, lambda tmp: tmp.write_text(text, encoding="utf-8"))

    @staticmethod
    def render_markdown(
        account_id: str,
        overall: OverallPerformanceSummary,
        exec_sum: ExecutionAnalyticsSummary,
        strategies: List[StrategyPerformanceSummary],
        behavioral: BehavioralAnalyticsSummary,
        reconciliation: JournalReconciliationReport,
        entries: List[TradeJournalEntry],
        generated_at: Optional[str] = None,
    ) -> str:
        ts = generated_at or get_current_ist_time().isoformat()

        def _fmt_inr(v: Optional[float]) -> str:
            return f"₹{v:,.2f}" if v is not None else "UNAVAILABLE"

        def _fmt_pct(v: Optional[float]) -> str:
            return f"{v:.2f}%" if v is not None else "UNAVAILABLE"

        lines: List[str] = [
            "# PS-06 Trade Journal & Execution Analytics Report",
            f"- **Account ID**: `{account_id}`",
            f"- **Generated At**: `{ts}`",
            f"- **Reconciliation Status**: `{reconciliation.status.value}` (ReadOnly={reconciliation.read_only_confirmed})",
            f"- **Sample Size Note**: {overall.sample_size_warning or 'Sufficient completed sample.'}",
            "",
            "> **Methodology Note**: Completed-trade performance excludes open trades. Cumulative closed trade P&L does not equate directly to total portfolio equity growth when open unrealized P&L, unclosed entry fees, or cash flows exist.",
            "",
            "## 1. Trade Counts & Lineage Summary",
            f"- Total Discovered Journal Entries: **{overall.total_journal_entries}**",
            f"- Executed Trades: **{overall.executed_trades_count}** | Completed (`CLOSED`): **{overall.completed_trades_count}** | Open (`OPEN`/`PARTIALLY_CLOSED`): **{overall.open_trades_count}**",
            f"- Cancelled / Rejected / Expired: **{overall.cancelled_rejected_expired_count}** | Incomplete / Review: **{overall.incomplete_or_review_count}**",
            f"- Unexecuted `SIGNAL_ONLY` / Candidate Records Observed: **{overall.signal_only_records_count}**",
            "",
            "## 2. Completed-Trade Performance",
            f"- Wins / Losses / Breakeven: {overall.winning_trades} / {overall.losing_trades} / {overall.breakeven_trades}",
            f"- Win Rate: {_fmt_pct(overall.win_rate_pct)}",
            f"- Net Realized P&L (Completed): {_fmt_inr(overall.net_realized_pnl)}",
            f"- Gross Profit / Gross Loss: {_fmt_inr(overall.gross_profit)} / {_fmt_inr(overall.gross_loss)}",
            f"- Profit Factor: {overall.profit_factor if overall.profit_factor is not None else overall.profit_factor_status}",
            f"- Expectancy / Trade: {_fmt_inr(overall.expectancy_inr)}",
            f"- Avg / Median R-Multiple: {overall.avg_r_multiple} / {overall.median_r_multiple}",
            f"- Open Trades Unrealized P&L (Separate): {_fmt_inr(overall.total_open_unrealized_pnl)}",
            "",
            "## 3. Execution Quality Summary",
            f"- Orders Analyzed: {exec_sum.orders_analyzed} (Completion Rate: {_fmt_pct(exec_sum.order_completion_rate_pct)}, Partial: {_fmt_pct(exec_sum.partial_fill_rate_pct)}, Rejected: {_fmt_pct(exec_sum.rejection_rate_pct)})",
            f"- Avg / Median Adverse Slippage: {exec_sum.avg_adverse_slippage_bps} bps / {exec_sum.median_slippage_bps} bps (Valid Obs: {exec_sum.valid_slippage_observations})",
            f"- Total Transaction Costs (PS-03 Actual): {_fmt_inr(exec_sum.total_transaction_costs)}",
            "",
            "## 4. Strategy Attribution Breakdown",
        ]

        if not strategies:
            lines.append("- No strategy-attributed journal entries available.")
        else:
            lines.append("| Strategy ID | Version | Total | Completed | Open | Win Rate | Net Realized P&L | Avg R | Total Costs |")
            lines.append("|---|---|---:|---:|---:|---:|---:|---:|---:|")
            for s in strategies:
                lines.append(
                    f"| {s.strategy_id} | {s.strategy_version} | {s.total_trades} | {s.completed_trades} | "
                    f"{s.open_trades} | {_fmt_pct(s.win_rate_pct)} | {_fmt_inr(s.net_realized_pnl)} | "
                    f"{s.avg_r_multiple} | {_fmt_inr(s.total_costs)} |"
                )

        lines.extend(
            [
                "",
                "## 5. Process & Behavioral Patterns",
                f"- Missing/Partial Attribution: {behavioral.missing_signal_attribution_count}",
                f"- Incomplete Plans: {behavioral.incomplete_plan_trades_count}",
                f"- Stop Modifications: {behavioral.repeated_stop_modifications_trades} | Risk Exceeded: {behavioral.risk_exceeded_count}",
                f"- Cancelled/Rejected Orders: {behavioral.cancelled_or_rejected_orders_count}",
            ]
        )
        if entries:
            lines.extend(["", "## 6. Plain-Language Trade Explanations"])
            for e in entries[:25]:
                lines.append(f"- **{e.symbol}** (`{e.trade_id}` — `{e.trade_status.value}`): {e.retail_plain_explanation or e.entry_rationale}")
        return "\n".join(lines)

    @staticmethod
    def _trades_csv(entries: List[TradeJournalEntry]) -> str:
        buf = io.StringIO()
        writer = csv.DictWriter(
            buf,
            fieldnames=[
                "trade_id",
                "account_id",
                "symbol",
                "direction",
                "trade_status",
                "strategy_id",
                "strategy_version",
                "attribution_status",
                "market_regime",
                "sector",
                "total_entered_quantity",
                "closed_quantity",
                "remaining_quantity",
                "planned_entry",
                "planned_stop",
                "planned_target",
                "actual_average_entry",
                "actual_average_exit",
                "gross_realized_pnl",
                "net_realized_pnl",
                "unrealized_pnl",
                "total_costs",
                "total_slippage_cost",
                "realized_r_multiple",
                "quality_classification",
                "entry_timestamp",
                "exit_timestamp",
                "holding_duration_seconds",
            ],
        )
        writer.writeheader()
        for e in entries:
            writer.writerow(
                {
                    "trade_id": e.trade_id,
                    "account_id": e.account_id,
                    "symbol": e.symbol,
                    "direction": e.direction,
                    "trade_status": e.trade_status.value,
                    "strategy_id": e.attribution.strategy_id or "UNKNOWN",
                    "strategy_version": e.attribution.strategy_version or "UNKNOWN",
                    "attribution_status": e.attribution.attribution_status.value,
                    "market_regime": e.attribution.market_regime,
                    "sector": e.sector,
                    "total_entered_quantity": e.total_entered_quantity,
                    "closed_quantity": e.closed_quantity,
                    "remaining_quantity": e.remaining_quantity,
                    "planned_entry": e.original_plan.planned_entry,
                    "planned_stop": e.original_plan.planned_stop,
                    "planned_target": e.original_plan.planned_target,
                    "actual_average_entry": e.execution.avg_entry_price,
                    "actual_average_exit": e.execution.avg_exit_price,
                    "gross_realized_pnl": e.pnl.gross_realized_pnl,
                    "net_realized_pnl": e.pnl.net_realized_pnl,
                    "unrealized_pnl": e.pnl.unrealized_pnl,
                    "total_costs": e.pnl.total_costs,
                    "total_slippage_cost": e.pnl.total_slippage_cost,
                    "realized_r_multiple": e.risk_reward.realized_r_multiple,
                    "quality_classification": e.quality.classification.value,
                    "entry_timestamp": e.entry_timestamp,
                    "exit_timestamp": e.exit_timestamp,
                    "holding_duration_seconds": e.holding_duration_seconds,
                }
            )
        return buf.getvalue()

    @staticmethod
    def _strategy_csv(strategies: List[StrategyPerformanceSummary]) -> str:
        buf = io.StringIO()
        writer = csv.DictWriter(
            buf,
            fieldnames=[
                "strategy_id",
                "strategy_version",
                "total_trades",
                "completed_trades",
                "open_trades",
                "win_rate_pct",
                "gross_profit",
                "gross_loss",
                "net_realized_pnl",
                "avg_net_pnl",
                "profit_factor",
                "expectancy_inr",
                "avg_r_multiple",
                "median_r_multiple",
                "avg_slippage_bps",
                "total_costs",
                "max_trade_level_drawdown_inr",
                "sample_size_warning",
            ],
        )
        writer.writeheader()
        for s in strategies:
            writer.writerow(s.model_dump(mode="json", include=set(writer.fieldnames)))
        return buf.getvalue()

    @staticmethod
    def _events_csv(events: List[TradeLifecycleEvent]) -> str:
        buf = io.StringIO()
        writer = csv.DictWriter(
            buf,
            fieldnames=[
                "event_id",
                "trade_id",
                "account_id",
                "event_type",
                "event_timestamp",
                "recorded_timestamp",
                "source_system",
                "source_record_id",
                "symbol",
                "quantity",
                "price",
                "status",
            ],
        )
        writer.writeheader()
        for ev in events:
            writer.writerow(
                {
                    "event_id": ev.event_id,
                    "trade_id": ev.trade_id,
                    "account_id": ev.account_id,
                    "event_type": ev.event_type.value,
                    "event_timestamp": ev.event_timestamp,
                    "recorded_timestamp": ev.recorded_timestamp,
                    "source_system": ev.source_system,
                    "source_record_id": ev.source_record_id,
                    "symbol": ev.symbol,
                    "quantity": ev.quantity,
                    "price": ev.price,
                    "status": ev.status,
                }
            )
        return buf.getvalue()

    def export_all(
        self,
        account_id: str,
        overall: OverallPerformanceSummary,
        exec_sum: ExecutionAnalyticsSummary,
        strategies: List[StrategyPerformanceSummary],
        behavioral: BehavioralAnalyticsSummary,
        reconciliation: JournalReconciliationReport,
        entries: List[TradeJournalEntry],
        events: List[TradeLifecycleEvent],
        breakdowns: Dict[str, Any],
    ) -> Dict[str, str]:
        acc_dir = self.output_dir / account_id
        acc_dir.mkdir(parents=True, exist_ok=True)
        now_iso = get_current_ist_time().isoformat()
        paths: Dict[str, str] = {}

        overview_payload = {
            "account_id": account_id,
            "generated_at": now_iso,
            "observations_count": len(entries),
            "overall_performance": overall.model_dump(mode="json"),
            "execution_analytics": exec_sum.model_dump(mode="json"),
            "strategy_performance": [s.model_dump(mode="json") for s in strategies],
            "behavioral_analytics": behavioral.model_dump(mode="json"),
            "breakdowns": breakdowns,
            "reconciliation": reconciliation.model_dump(mode="json"),
        }

        p_json = acc_dir / "trade_journal_overview.json"
        self._write_text(p_json, json.dumps(overview_payload, indent=2, default=str))
        paths["trade_journal_overview_json"] = str(p_json)

        p_md = acc_dir / "trade_journal_overview.md"
        self._write_text(
            p_md,
            self.render_markdown(
                account_id,
                overall,
                exec_sum,
                strategies,
                behavioral,
                reconciliation,
                entries,
                generated_at=now_iso,
            ),
        )
        paths["trade_journal_overview_md"] = str(p_md)

        closed_entries = [e for e in entries if e.trade_status == TradeLifecycleStatus.CLOSED]
        p_comp = acc_dir / "completed_trades.csv"
        self._write_text(p_comp, self._trades_csv(closed_entries))
        paths["completed_trades_csv"] = str(p_comp)

        open_entries = [e for e in entries if e.has_open_position]
        p_open = acc_dir / "open_trades.csv"
        self._write_text(p_open, self._trades_csv(open_entries))
        paths["open_trades_csv"] = str(p_open)

        p_exec = acc_dir / "execution_analytics.json"
        self._write_text(
            p_exec,
            json.dumps(
                {
                    "summary": exec_sum.model_dump(mode="json"),
                    "per_trade": [e.execution.model_dump(mode="json") for e in entries],
                },
                indent=2,
                default=str,
            ),
        )
        paths["execution_analytics_json"] = str(p_exec)

        p_strat = acc_dir / "strategy_performance.csv"
        self._write_text(p_strat, self._strategy_csv(strategies))
        paths["strategy_performance_csv"] = str(p_strat)

        p_qual = acc_dir / "trade_quality_report.json"
        self._write_text(
            p_qual,
            json.dumps(
                {
                    "account_id": account_id,
                    "generated_at": now_iso,
                    "behavioral": behavioral.model_dump(mode="json"),
                    "per_trade": [e.quality.model_dump(mode="json") for e in entries],
                },
                indent=2,
                default=str,
            ),
        )
        paths["trade_quality_report_json"] = str(p_qual)

        p_rec = acc_dir / "reconciliation_report.json"
        self._write_text(p_rec, json.dumps(reconciliation.model_dump(mode="json"), indent=2, default=str))
        paths["reconciliation_report_json"] = str(p_rec)

        p_ev = acc_dir / "lifecycle_events.csv"
        self._write_text(p_ev, self._events_csv(events))
        paths["lifecycle_events_csv"] = str(p_ev)

        return paths

