"""
Structured JSON, Markdown & CSV Report Generator for PS-08 under `reports/news_intelligence/`.
"""

import csv
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from backend.config.settings import settings
from backend.news_intelligence.schemas import (
    EventImpactWindowResult,
    ProviderMetadata,
    ResearchEventDatasetManifest,
    StructuredFinancialEvent,
)


class NewsReportGenerator:
    """Exports auditable JSON, Markdown, and CSV intelligence reports cleanly."""

    def __init__(self, output_dir: Optional[Path] = None):
        self.output_dir = output_dir or settings.news_intelligence_dir
        for sub in (
            "ingestion", "source_health", "company_news", "events", "sentiment",
            "importance", "novelty", "event_impact", "research_datasets", "data_quality",
        ):
            (self.output_dir / sub).mkdir(parents=True, exist_ok=True)

    def _stamp(self) -> str:
        return datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")

    def export_bundle(
        self,
        category: str,
        filename_stem: str,
        json_payload: Any,
        markdown_text: str,
        csv_rows: Optional[List[Dict[str, Any]]] = None,
    ) -> Dict[str, str]:
        target_dir = self.output_dir / category
        target_dir.mkdir(parents=True, exist_ok=True)
        stamp = self._stamp()
        paths: Dict[str, str] = {}

        jpath = target_dir / f"{filename_stem}_{stamp}.json"
        jpath.write_text(json.dumps(json_payload, indent=2, default=str), encoding="utf-8")
        paths["json"] = str(jpath)

        mpath = target_dir / f"{filename_stem}_{stamp}.md"
        mpath.write_text(markdown_text, encoding="utf-8")
        paths["markdown"] = str(mpath)

        if csv_rows:
            cpath = target_dir / f"{filename_stem}_{stamp}.csv"
            keys = list(csv_rows[0].keys())
            with open(cpath, "w", newline="", encoding="utf-8") as fh:
                writer = csv.DictWriter(fh, fieldnames=keys)
                writer.writeheader()
                writer.writerows(csv_rows)
            paths["csv"] = str(cpath)

        return paths

    def export_source_health_report(self, sources: List[ProviderMetadata]) -> Dict[str, str]:
        rows = [s.model_dump(mode="json") for s in sources]
        md_lines = [
            "# PS-08 Source Health & Licensing Report",
            f"- Generated UTC: `{datetime.now(timezone.utc).isoformat()}`",
            f"- Registered Providers: `{len(sources)}`",
            "",
            "| Source ID | Tier | Health | Circuit | Historical Range | Licensing |",
            "|---|---|---|---|---|---|",
        ]
        for s in sources:
            md_lines.append(
                f"| `{s.provider_id}` | {s.official_tier.value} | {s.health_status} | {s.circuit_state} | "
                f"{s.supported_historical_range} | {s.data_licensing_constraints} |"
            )
        return self.export_bundle("source_health", "source_health", {"sources": rows}, "\n".join(md_lines), csv_rows=rows)

    def export_events_report(self, events: List[StructuredFinancialEvent], tag: str = "events") -> Dict[str, str]:
        rows = [
            {
                "event_id": e.event_id,
                "symbol": e.primary_symbol or "",
                "event_type": e.event_type.value,
                "available_at_utc": e.available_at_utc,
                "sentiment": e.sentiment.sentiment_label.value,
                "sentiment_score": e.sentiment.sentiment_score,
                "importance_score": e.importance.importance_score,
                "importance_level": e.importance.importance_level.value,
                "novelty_score": e.novelty.novelty_score,
                "novelty_level": e.novelty.novelty_level.value,
                "source_id": e.source_id,
                "review_status": e.review_status.value,
            }
            for e in events
        ]
        md_lines = [
            f"# PS-08 Structured Financial Events Report ({tag})",
            f"- Events Count: `{len(events)}`",
            "",
            "| Event ID | Symbol | Type | Available UTC | Sentiment | Importance | Novelty |",
            "|---|---|---|---|---|---|---|",
        ]
        for r in rows[:50]:
            md_lines.append(
                f"| `{r['event_id']}` | {r['symbol'] or 'MACRO/UNKNOWN'} | {r['event_type']} | "
                f"{r['available_at_utc'][:19]} | {r['sentiment']} ({r['sentiment_score']}) | "
                f"{r['importance_score']} ({r['importance_level']}) | {r['novelty_score']} ({r['novelty_level']}) |"
            )
        return self.export_bundle("events", tag, {"events": [e.model_dump(mode="json") for e in events]}, "\n".join(md_lines), csv_rows=rows)

    def export_impact_report(self, event_id: str, results: List[EventImpactWindowResult]) -> Dict[str, str]:
        rows = [r.model_dump(mode="json") for r in results]
        md_lines = [
            f"# PS-08 Event Impact Study Report: `{event_id}`",
            "- Disclaimer: Market-adjusted abnormal returns reflect statistical post-event movement, NOT proven causality.",
            "",
            "| Window | Entry Date | Exit Date | Raw Return % | Benchmark % | Abnormal Return % | Vol Ratio | Quality |",
            "|---|---|---|---|---|---|---|---|",
        ]
        for r in results:
            md_lines.append(
                f"| {r.window_label} | {r.entry_session_date} | {r.exit_session_date} | {r.raw_return_pct} | "
                f"{r.benchmark_return_pct} | {r.abnormal_return_pct} | {r.volume_change_ratio} | {r.data_quality} |"
            )
        return self.export_bundle("event_impact", f"impact_{event_id}", {"results": rows}, "\n".join(md_lines), csv_rows=rows)

    def export_research_dataset_report(self, manifest: ResearchEventDatasetManifest, rows: List[Dict[str, Any]]) -> Dict[str, str]:
        md_lines = [
            f"# PS-08 Research Dataset Manifest: `{manifest.dataset_id}`",
            f"- Universe: `{manifest.universe}` | Period: `{manifest.start_date}..{manifest.end_date}` | As-Of: `{manifest.as_of_timestamp_utc}`",
            f"- Eligibility Status: **`{manifest.eligibility_status.value}`** | Survivorship-Bias-Free: `{manifest.is_survivorship_bias_free}`",
            f"- Dataset Hash: `{manifest.dataset_hash}` | Events: `{manifest.event_count}` | Symbols: `{manifest.symbol_coverage_count}`",
            f"- Includes Media News: `{manifest.includes_media_news}`",
            "",
            "## Limitations & Blocking Errors",
        ]
        for l in manifest.limitations:
            md_lines.append(f"- LIMITATION: {l}")
        for b in manifest.blocking_errors:
            md_lines.append(f"- BLOCKING: {b}")
        return self.export_bundle(
            "research_datasets",
            manifest.dataset_id,
            {"manifest": manifest.model_dump(mode="json"), "rows": rows},
            "\n".join(md_lines),
            csv_rows=rows,
        )

