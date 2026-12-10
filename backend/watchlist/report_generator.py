"""
Watchlist Report Generator for PS-02 Pre-Market Watchlist Builder.
Produces structured JSON and human-readable Markdown daily watchlist reports.
"""

from collections import Counter
from pathlib import Path
from typing import Dict, Any, Optional

from backend.config.settings import settings
from backend.utils.helpers import atomic_write
from backend.watchlist.schemas.watchlist_schema import WatchlistResult


class WatchlistReportGenerator:
    """Generates formatted JSON and Markdown reports from WatchlistResult."""

    @staticmethod
    def to_json(result: WatchlistResult, indent: int = 2) -> str:
        """Export complete watchlist artifact as formatted JSON."""
        return result.model_dump_json(indent=indent)

    @staticmethod
    def to_markdown(result: WatchlistResult) -> str:
        """Render a comprehensive human-readable daily pre-market Markdown report."""
        ev = result.market_regime_evidence
        lines = []

        # A. Header
        lines.append(f"# Pre-Market Watchlist Report — {result.trading_date} ({result.universe})")
        lines.append("")
        lines.append("## 1. Header & Metadata")
        lines.append("| Field | Value |")
        lines.append("| :--- | :--- |")
        lines.append(f"| **Watchlist ID** | `{result.watchlist_id}` |")
        lines.append(f"| **Trading Date** | {result.trading_date} |")
        lines.append(f"| **Generated At** | {result.generated_at} ({result.timezone}) |")
        lines.append(f"| **Market Regime** | **{result.market_regime.value}** (Strength: {ev.evidence_strength:.2f}) |")
        lines.append(f"| **Benchmark** | {result.benchmark} (Close: {ev.benchmark_close or 'N/A'}, Latest Date: {ev.latest_date or 'N/A'}) |")
        lines.append(f"| **Data Freshness** | {'STALE WARNING' if result.is_data_stale else 'FRESH'} (Snapshot: {result.data_snapshot_timestamp or 'N/A'}) |")
        lines.append(f"| **Scanner Run ID** | `{result.scanner_run_id or 'N/A'}` |")
        lines.append(f"| **Config Hash / Profile** | `{result.configuration_hash}` / `{result.scoring_profile}` |")
        lines.append(f"| **Status** | `{result.status}` |")
        lines.append("")

        # D. Market Summary (placed prominently for pre-market context)
        lines.append("## 2. Market Summary & Breadth")
        lines.append(f"- **Regime Classification**: `{result.market_regime.value}` — {ev.explanation}")
        lines.append(
            f"- **Market Breadth**: Above SMA20: {ev.breadth_above_sma20_pct if ev.breadth_above_sma20_pct is not None else 'N/A'}% | "
            f"Above SMA50: {ev.breadth_above_sma50_pct if ev.breadth_above_sma50_pct is not None else 'N/A'}% | "
            f"Positive 20d Momentum: {ev.breadth_positive_momentum_pct if ev.breadth_positive_momentum_pct is not None else 'N/A'}%"
        )
        lines.append(
            f"- **Candidate Funnel**: Scanner Candidates: **{result.candidate_count}** -> "
            f"Eligible: **{result.eligible_count}** -> Selected: **{result.selected_count}** | "
            f"Rejected: **{result.rejected_count}**"
        )

        setup_counts = Counter(c.setup.setup_type.value for c in result.candidates)
        dist_str = ", ".join(f"{k}: {v}" for k, v in sorted(setup_counts.items())) if setup_counts else "None (Empty Watchlist)"
        lines.append(f"- **Setup Distribution**: {dist_str}")
        if result.is_data_stale:
            lines.append("- **WARNING**: Market data snapshot is marked STALE relative to expected session cutoff.")
        lines.append("")

        # B. Selected Stocks
        lines.append(f"## 3. Selected Watchlist Candidates ({result.selected_count})")
        if not result.candidates:
            lines.append("> **No candidates qualified under the active screening, setup, and scoring rules.**")
            lines.append("")
        else:
            lines.append(
                "| Rank | Symbol | Score | Setup | Trend | Mom | RS(20d) | Liq (Cr) | ATR% | Entry (Hyp) | Stop (Hyp) | Target (Hyp) | R:R |"
            )
            lines.append("| :---: | :--- | :---: | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |")

            for c in result.candidates:
                rs20 = c.relative_strength_metrics.get("rs_20d")
                rs_str = f"{rs20:+.1f}%" if rs20 is not None else "N/A"
                liq_cr = c.liquidity_metrics.get("avg_traded_value_cr")
                liq_str = f"₹{liq_cr:.1f}" if liq_cr is not None else "N/A"
                atr_pct = c.volatility_metrics.get("atr_pct")
                atr_str = f"{atr_pct:.2f}%" if atr_pct is not None else "N/A"
                e_str = f"₹{c.hypothetical_entry:.2f}" if c.hypothetical_entry is not None else "N/A"
                s_str = f"₹{c.hypothetical_stop:.2f}" if c.hypothetical_stop is not None else "N/A"
                t_str = f"₹{c.hypothetical_target:.2f}" if c.hypothetical_target is not None else "N/A"
                rr_str = f"{c.risk_reward_ratio:.2f}x" if c.risk_reward_ratio is not None else "N/A"

                lines.append(
                    f"| {c.rank} | **{c.symbol}** | {c.score:.1f} | `{c.setup.setup_type.value}` | "
                    f"{c.score_breakdown.trend_score:.0f} | {c.score_breakdown.momentum_score:.0f} | "
                    f"{rs_str} | {liq_str} | {atr_str} | {e_str} | {s_str} | {t_str} | {rr_str} |"
                )

            lines.append("")
            lines.append("### Candidate Evidence & Setup Notes *(Hypothetical / Pre-Market Only — Not Trade Orders)*")
            for c in result.candidates:
                lines.append(f"#### #{c.rank} {c.symbol} ({c.company_name or 'N/A'}) — Score {c.score:.1f}/100 | `{c.setup.setup_type.value}`")
                lines.append(f"- **Sector**: {c.sector or 'N/A'} | **Data Quality**: `{c.data_quality_status.value}`")
                lines.append(f"- **Supporting Evidence**: {'; '.join(c.setup.observed_facts) if c.setup.observed_facts else c.explanation}")
                lines.append(f"- **Conditional Trigger**: {c.setup.trigger_condition}")
                lines.append(f"- **Invalidation**: {c.invalidation_condition or c.setup.invalidation_condition}")
                if c.warnings:
                    lines.append(f"- **Warnings**: {'; '.join(c.warnings)}")
                lines.append("")

        # C. Rejected Candidates
        lines.append(f"## 4. Rejected Candidates ({result.rejected_count})")
        if not result.rejected_candidates:
            lines.append("No candidates were rejected.")
        else:
            lines.append("| Symbol | Quality Status | Rejection Reasons | Details |")
            lines.append("| :--- | :---: | :--- | :--- |")
            for r in result.rejected_candidates:
                reasons_str = ", ".join(code.value for code in r.rejection_reasons)
                details_str = "; ".join(r.rejection_details[:2]) if r.rejection_details else "-"
                lines.append(f"| {r.symbol} | `{r.data_quality_status.value}` | `{reasons_str}` | {details_str} |")
        lines.append("")

        return "\n".join(lines)

    @classmethod
    def save_markdown_report(cls, result: WatchlistResult, output_dir: Optional[Path] = None) -> Path:
        """Persist Markdown report atomically into watchlists directory."""
        target_dir = output_dir or settings.watchlists_dir
        target_dir.mkdir(parents=True, exist_ok=True)
        path = target_dir / f"report_{result.trading_date}_{result.universe}_{result.watchlist_id}.md"
        md_content = cls.to_markdown(result)
        atomic_write(path, lambda tmp: tmp.write_text(md_content, encoding="utf-8"))
        return path

