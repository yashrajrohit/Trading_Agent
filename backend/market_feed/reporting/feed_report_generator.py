"""
Markdown & JSON Report Generator for PS-04 Market Feed & Forward Validation Engine.
"""

import json
from typing import Dict, Any, List

from backend.market_feed.schemas.quote_schema import ForwardValidationSummary


class FeedReportGenerator:
    """Formats Feed Quality, Availability, Gap, Provider, and Forward Validation reports."""

    @staticmethod
    def to_json(payload: Any, indent: int = 2) -> str:
        return json.dumps(payload, indent=indent, default=str)

    @staticmethod
    def quality_report_to_markdown(
        avail_stats: Dict[str, Any],
        fresh_stats: Dict[str, Any],
        provider_rows: List[Dict[str, Any]],
    ) -> str:
        lines = [
            "# PS-04 Market Feed Quality & Availability Report",
            "",
            f"> **Denominator Policy**: {avail_stats.get('denominator_note')}",
            "",
            "## 1. Data Availability & Quality",
            "| Metric | Value |",
            "| :--- | :--- |",
            f"| Open Market Polls | {avail_stats.get('open_market_polls')} (Total polls: {avail_stats.get('total_polls')}) |",
            f"| Expected / Received | {avail_stats.get('expected_observations')} / {avail_stats.get('received_observations')} |",
            f"| Availability % | {avail_stats.get('availability_pct') if avail_stats.get('availability_pct') is not None else 'N/A'}% |",
            f"| Valid / Warning / Stale / Invalid | {avail_stats.get('valid_count', 0)} / {avail_stats.get('warning_count', 0)} / {avail_stats.get('stale_count', 0)} / {avail_stats.get('invalid_count', 0)} |",
            "",
            "## 2. Freshness Distribution",
            f"- **Samples**: {fresh_stats.get('count')} | **Median Age**: {fresh_stats.get('median_age_sec')}s | "
            f"**P95 Age**: {fresh_stats.get('p95_age_sec')}s | **Max Age**: {fresh_stats.get('max_age_sec')}s | "
            f"**Stale Count**: {fresh_stats.get('stale_count')}",
            "",
            "## 3. Provider Health Comparison",
            "| Provider | Data Mode | Connected | Circuit | Avg Latency (ms) | Success % | Errors | Timeouts | Rate Limits |",
            "| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |",
        ]
        for p in provider_rows:
            lines.append(
                f"| `{p['provider']}` | `{p['data_mode']}` | {p['connected']} | `{p['circuit_state']}` | "
                f"{p['avg_latency_ms']} | {p['success_rate_pct']} | {p['error_count']} | {p['timeout_count']} | {p['rate_limit_count']} |"
            )
        return "\n".join(lines)

    @staticmethod
    def forward_validation_to_markdown(
        records: List[ForwardValidationSummary],
        comparison: Dict[str, Any],
    ) -> str:
        lines = [
            "# PS-04 Forward Validation Report",
            "",
            f"> **Methodology**: {comparison.get('comparison_disclaimer')}",
            "",
            "## 1. Signal & Risk Summary",
            f"- **Forward Signals**: {comparison.get('forward_total_signals')} | **Approved**: {comparison.get('forward_approved_signals')} "
            f"(Approval Rate: {comparison.get('forward_approval_rate_pct')}%)",
            f"- **Evaluated Complete**: {comparison.get('forward_evaluated_complete_count')} | **Incomplete**: {comparison.get('forward_incomplete_count')}",
            f"- **Strategy Distribution**: {comparison.get('forward_strategy_distribution')}",
            f"- **Regime Distribution**: {comparison.get('forward_regime_distribution')}",
            "",
        ]
        if records:
            lines.append("## 2. Tracked Signals")
            lines.append("| Signal ID | Symbol | Strategy | Date | Risk | Ref ₹ | Obs | Status | Fwd Ret % | MFE % | MAE % |")
            lines.append("| :--- | :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |")
            for r in records[:30]:
                lines.append(
                    f"| `{r.signal_id}` | {r.symbol} | `{r.strategy_id}` | {r.evaluation_date} | `{r.risk_decision}` | "
                    f"₹{r.reference_price:,.2f} | {r.observations_collected}/{r.horizon_sessions} | `{r.outcome_status}` | "
                    f"{r.forward_return_pct if r.forward_return_pct is not None else 'N/A'} | "
                    f"{r.mfe_pct if r.mfe_pct is not None else 'N/A'} | {r.mae_pct if r.mae_pct is not None else 'N/A'} |"
                )
        return "\n".join(lines)

