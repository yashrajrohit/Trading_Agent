"""
Structured Markdown, JSON & CSV Research Report Generator for PS-08A (Phase 9).
Outputs artifacts cleanly into `reports/event_risk_research/`.
"""

import csv
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from backend.config.settings import settings
from backend.event_risk_research.schemas import (
    BackfillJobState,
    EventAwareExperimentResult,
    EventStudyExperimentResult,
    ForwardCollectionRunSummary,
    HistoricalDisclosureQualityAudit,
)


class EventRiskReportGenerator:
    """Exports auditable PS-08A research deliverables cleanly."""

    def __init__(self, output_dir: Optional[Path] = None):
        self.output_dir = output_dir or settings.event_risk_research_dir
        self.output_dir.mkdir(parents=True, exist_ok=True)

    def _write_pair(self, md_filename: str, json_payload: Any, markdown_text: str, csv_rows: Optional[List[Dict[str, Any]]] = None) -> Dict[str, str]:
        paths: Dict[str, str] = {}
        md_path = self.output_dir / md_filename
        md_path.write_text(markdown_text, encoding="utf-8")
        paths["markdown"] = str(md_path)

        json_path = self.output_dir / f"{md_path.stem}.json"
        json_path.write_text(json.dumps(json_payload, indent=2, default=str), encoding="utf-8")
        paths["json"] = str(json_path)

        if csv_rows:
            csv_path = self.output_dir / f"{md_path.stem}.csv"
            keys = list(csv_rows[0].keys())
            with open(csv_path, "w", newline="", encoding="utf-8") as fh:
                w = csv.DictWriter(fh, fieldnames=keys)
                w.writeheader()
                w.writerows(csv_rows)
            paths["csv"] = str(csv_path)
        return paths

    def export_backfill_report(self, job: BackfillJobState) -> Dict[str, str]:
        lines = [
            "# PS-08A Historical Disclosure Backfill Report",
            f"- Job ID: `{job.job_id}` | Universe Mode: `{job.universe_mode.value}`",
            f"- Requested Period: `{job.start_date}` to `{job.end_date}` | Status: **`{job.status.value}`**",
            f"- Symbols: `{job.completed_symbols}/{job.total_symbols}` | Windows: `{job.successful_windows}/{job.total_windows}` (Failed: `{job.failed_windows}`)",
            f"- Fetched: `{job.fetched_records}` | Persisted: `{job.persisted_records}` | Duplicates: `{job.duplicate_records}` | Revisions: `{job.revised_records}`",
            "",
            "## Yearly Event Coverage",
            *(f"- `{y}`: {cnt} events" for y, cnt in sorted(job.yearly_coverage.items())),
            "",
            "## Limitations",
            *(f"- {l}" for l in job.limitations),
        ]
        return self._write_pair("PS08A_HISTORICAL_BACKFILL_REPORT.md", job.model_dump(mode="json"), "\n".join(lines))

    def export_quality_report(self, audit: HistoricalDisclosureQualityAudit) -> Dict[str, str]:
        lines = [
            "# PS-08A Historical Data Quality & Eligibility Report",
            f"- Audit ID: `{audit.audit_id}` | Universe Mode: `{audit.universe_mode.value}`",
            f"- Period: `{audit.start_date}`..`{audit.end_date}` | Status: **`{audit.eligibility_status.value}`**",
            f"- Survivorship-Bias-Free: `{audit.is_survivorship_bias_free}`",
            f"- Events Audited: `{audit.total_events_audited}` | Eligible: `{audit.eligible_events_count}`",
            f"- Unresolved Entities: `{audit.unresolved_entities_count}` | Ambiguous: `{audit.ambiguous_entities_count}`",
            f"- High/Medium Timestamps: `{audit.high_ts_quality_count}` | Unverified: `{audit.unverified_ts_count}`",
            f"- Missing Stock OHLCV: `{audit.missing_ohlcv_count}` | Missing Benchmark: `{audit.missing_benchmark_count}`",
            f"- Session Alignment Counts: `{audit.session_alignment_counts}`",
            "",
            "## Blocking Reasons",
            *([f"- {b}" for b in audit.blocking_reasons] or ["- None"]),
            "",
            "## Limitations",
            *([f"- {l}" for l in audit.limitations] or ["- None"]),
        ]
        return self._write_pair("PS08A_DATA_QUALITY_REPORT.md", audit.model_dump(mode="json"), "\n".join(lines))

    def export_event_study_report(self, study: EventStudyExperimentResult) -> Dict[str, str]:
        rows = [g.model_dump(mode="json") for g in study.category_metrics]
        lines = [
            "# PS-08A Empirical Event Impact Research Report",
            f"- Study ID: `{study.study_id}` | Dataset: `{study.dataset_id}` (`{study.dataset_hash}`)",
            f"- Eligibility: **`{study.eligibility_status.value}`** | Survivorship-Bias-Free: `{study.is_survivorship_bias_free}`",
            f"- Total Eligible Events: `{study.total_events_analyzed}` | Non-Overlapping Events: `{study.non_overlapping_events_count}`",
            "",
            "## Category-Level Abnormal Returns",
            "| Category | Horizon | N | Symbols | Mean AR % | Median AR % | Pos % | Mean Vol Ratio | p (BH-adj) | Sufficient |",
            "|---|---|---:|---:|---:|---:|---:|---:|---:|---|",
        ]
        for g in study.category_metrics:
            lines.append(
                f"| `{g.group_name}` | {g.horizon} | {g.sample_size} | {g.companies_count} | "
                f"{g.mean_abnormal_return_pct} | {g.median_abnormal_return_pct} | {g.positive_abnormal_pct} | "
                f"{g.mean_volume_ratio} | {g.p_value_bh_adjusted} | {g.sufficient_sample} |"
            )
        lines.append("")
        lines.append("## Limitations")
        for l in study.limitations:
            lines.append(f"- {l}")
        return self._write_pair("PS08A_EVENT_IMPACT_RESEARCH.md", study.model_dump(mode="json"), "\n".join(lines), csv_rows=rows or None)

    def export_strategy_validation_report(self, exp: EventAwareExperimentResult) -> Dict[str, str]:
        b = exp.baseline_summary
        e = exp.event_aware_summary
        o = exp.opportunity_cost
        lines = [
            "# PS-08A Event-Aware Strategy Validation Report",
            f"- Experiment ID: `{exp.experiment_id}` | Mode: `{exp.experiment_mode}`",
            f"- Strategy: `{exp.strategy_id}` (`{exp.strategy_version_id}`) vs Policy: `{exp.policy_id}` (`{exp.policy_config_hash}`)",
            f"- Period: `{exp.start_date}`..`{exp.end_date}` | Eligibility: `{exp.eligibility_status.value}`",
            f"- **Acceptance Classification**: **`{exp.acceptance_status.value}`**",
            "",
            "## Baseline vs Event-Aware Comparison",
            "| Metric | Baseline (Control) | Event-Aware | Difference |",
            "|---|---:|---:|---:|",
            f"| Total Trades | {b.total_trades} | {e.total_trades} | {e.total_trades - b.total_trades:+d} |",
            f"| Net P&L (INR) | ₹{b.net_pnl:,.2f} | ₹{e.net_pnl:,.2f} | ₹{e.net_pnl - b.net_pnl:+,.2f} |",
            f"| Return % | {b.total_return_pct:.2f}% | {e.total_return_pct:.2f}% | {e.total_return_pct - b.total_return_pct:+.2f}% |",
            f"| Max Drawdown % | {b.maximum_drawdown_pct:.2f}% | {e.maximum_drawdown_pct:.2f}% | {e.maximum_drawdown_pct - b.maximum_drawdown_pct:+.2f}% |",
            f"| Sharpe Ratio | {b.sharpe_ratio} | {e.sharpe_ratio} | {exp.deltas.get('sharpe_diff')} |",
            f"| Transaction + Slippage Costs | ₹{b.total_costs:,.2f} | ₹{e.total_costs:,.2f} | ₹{e.total_costs - b.total_costs:+,.2f} |",
            "",
            "## Skipped Trade Opportunity Cost",
            f"- Entry Plans Blocked: `{o.total_entry_plans_blocked}` | Matched Baseline Counterparts: `{o.matched_baseline_trades}`",
            f"- Avoided Losing Trades: `{o.avoided_losing_trades}` (`₹{o.net_pnl_avoided_losses:,.2f}` saved)",
            f"- Missed Winning Trades: `{o.missed_profitable_trades}` (`₹{o.net_pnl_missed_winners:,.2f}` missed)",
            f"- Net Counterfactual Benefit: `₹{o.net_opportunity_benefit:+,.2f}`",
            "",
            "## Acceptance Rationale",
            *(f"- {r}" for r in exp.acceptance_reasons),
        ]
        return self._write_pair("PS08A_EVENT_AWARE_STRATEGY_VALIDATION.md", exp.model_dump(mode="json"), "\n".join(lines))

    def export_forward_collection_report(self, run: ForwardCollectionRunSummary) -> Dict[str, str]:
        lines = [
            "# PS-08A Forward Disclosure Collection Report",
            f"- Collection ID: `{run.collection_id}` | Trigger: `{run.trigger_mode}` | Status: **`{run.status}`**",
            f"- Sources Polled: `{run.total_sources_polled}` | Healthy: `{run.healthy_sources}` | Stale/Failed: `{run.stale_or_failed_sources}`",
            f"- New Articles: `{run.new_articles}` | Revised: `{run.revised_articles}` | New Events: `{run.new_events}`",
            "",
            "## Warnings",
            *([f"- {w}" for w in run.warnings] or ["- None"]),
        ]
        return self._write_pair("PS08A_FORWARD_COLLECTION_REPORT.md", run.model_dump(mode="json"), "\n".join(lines))

