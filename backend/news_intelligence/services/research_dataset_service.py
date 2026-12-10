"""
Reproducible PS-07 Point-in-Time Research Dataset & Eligibility Builder for PS-08.
Enforces strict `available_at <= as_of_utc` boundaries, documents historical media-archive
unavailability honestly, integrates with PS-02 HistoricalUniverseProvider survivorship flags,
and refuses to fabricate missing sentiment or event coverage.
"""

from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

from backend.backtesting.data.historical_universe import HistoricalUniverseProvider
from backend.news_intelligence.config import NewsIntelligenceConfig
from backend.news_intelligence.enums import DatasetEligibilityStatus, SourceOfficialTier
from backend.news_intelligence.impact_analysis.event_impact_service import EventImpactResearchService
from backend.news_intelligence.repositories.news_repository import NewsIntelligenceRepository
from backend.news_intelligence.schemas import ResearchEventDatasetManifest, StructuredFinancialEvent
from backend.news_intelligence.utils.hashing import canonical_hash


class ResearchEventDatasetService:
    """Constructs hashed, no-look-ahead event datasets ready for PS-07 consumption."""

    def __init__(
        self,
        config: Optional[NewsIntelligenceConfig] = None,
        repository: Optional[NewsIntelligenceRepository] = None,
        impact_service: Optional[EventImpactResearchService] = None,
    ):
        self.config = config or NewsIntelligenceConfig()
        self.repository = repository or NewsIntelligenceRepository()
        self.impact_service = impact_service or EventImpactResearchService(repository=self.repository)

    def build_dataset(
        self,
        start_date: str,
        end_date: str,
        universe: str = "NIFTY_50",
        as_of_timestamp_utc: Optional[str] = None,
        require_official_only: bool = True,
        require_media_news_history: bool = False,
        include_impact_labels: bool = False,
        persist: bool = True,
    ) -> Tuple[ResearchEventDatasetManifest, List[Dict[str, Any]]]:
        """
        Build strictly timestamp-filtered event features over `[start_date, end_date]`.
        Marks `INELIGIBLE` if historical media news is requested without verified archives or zero valid events.
        """
        start_utc = f"{start_date}T00:00:00+00:00"
        end_utc = f"{end_date}T23:59:59+00:00"
        cap_utc = min(end_utc, as_of_timestamp_utc) if as_of_timestamp_utc else end_utc

        all_events: List[StructuredFinancialEvent] = self.repository.query_events(
            start_utc=start_utc,
            end_utc=end_utc,
            as_of_utc=cap_utc,
            limit=5000,
        )

        # Strict no-look-ahead verification filter in Python as well as SQL
        filtered_events: List[StructuredFinancialEvent] = []
        includes_media = False
        for ev in all_events:
            if ev.available_at_utc > cap_utc:
                continue
            if require_official_only and ev.source_official_tier != SourceOfficialTier.OFFICIAL:
                continue
            if ev.source_official_tier != SourceOfficialTier.OFFICIAL:
                includes_media = True
            filtered_events.append(ev)

        limitations: List[str] = []
        blocking_errors: List[str] = []

        # Reuse PS-02 HistoricalUniverseProvider survivorship audit honestly
        pit_provider = HistoricalUniverseProvider(universe=universe)
        pit_provider.get_all_candidate_symbols_for_range(start_date, end_date)
        surv_free = pit_provider.is_survivorship_bias_free
        if not surv_free:
            limitations.append(
                f"Historical index membership fell back to {pit_provider.resolved_mode.value}; dataset is NOT survivorship-bias-free."
            )

        if require_media_news_history:
            media_events = [e for e in filtered_events if e.source_official_tier != SourceOfficialTier.OFFICIAL]
            if not media_events:
                blocking_errors.append(
                    "HISTORICAL_MEDIA_UNAVAILABLE: No archived financial media RSS/news articles exist in requested historical range; cannot manufacture historical media sentiment."
                )

        if not filtered_events:
            blocking_errors.append(
                f"ZERO_ELIGIBLE_EVENTS: No stored events satisfy available_at_utc inside {start_date}..{end_date} (as_of={cap_utc})."
            )

        rows: List[Dict[str, Any]] = []
        ev_type_counts: Dict[str, int] = {}
        src_counts: Dict[str, int] = {}
        syms = set()
        missing_ohlcv = 0

        for ev in sorted(filtered_events, key=lambda x: (x.available_at_utc, x.event_id)):
            ev_type_counts[ev.event_type.value] = ev_type_counts.get(ev.event_type.value, 0) + 1
            src_counts[ev.source_id] = src_counts.get(ev.source_id, 0) + 1
            if ev.primary_symbol:
                syms.add(ev.primary_symbol)

            row: Dict[str, Any] = {
                "event_id": ev.event_id,
                "symbol": ev.primary_symbol,
                "nse_symbol": ev.primary_nse_symbol,
                "sector": ev.primary_sector,
                "event_type": ev.event_type.value,
                "published_at_utc": ev.published_at_utc,
                "available_at_utc": ev.available_at_utc,
                "timestamp_quality": ev.timestamp_quality.value,
                "sentiment_label": ev.sentiment.sentiment_label.value,
                "sentiment_score": ev.sentiment.sentiment_score,
                "importance_score": ev.importance.importance_score,
                "importance_level": ev.importance.importance_level.value,
                "novelty_score": ev.novelty.novelty_score,
                "novelty_level": ev.novelty.novelty_level.value,
                "source_id": ev.source_id,
                "source_reliability": ev.source_reliability,
                "entity_confidence": ev.entity_confidence,
                "classification_confidence": ev.classification_confidence,
            }
            if include_impact_labels:
                impacts = self.impact_service.analyze_event_impact(ev, windows=["1D", "5D"], persist=False)
                valid_1d = next((i for i in impacts if i.window_label == "1D"), None)
                valid_5d = next((i for i in impacts if i.window_label == "5D"), None)
                if valid_1d and valid_1d.data_quality == "MISSING_MARKET_DATA":
                    missing_ohlcv += 1
                row["raw_return_1d_pct"] = valid_1d.raw_return_pct if valid_1d else None
                row["abnormal_return_1d_pct"] = valid_1d.abnormal_return_pct if valid_1d else None
                row["abnormal_return_5d_pct"] = valid_5d.abnormal_return_pct if valid_5d else None
            rows.append(row)

        if blocking_errors:
            elig = DatasetEligibilityStatus.INELIGIBLE
        elif limitations or missing_ohlcv > 0:
            elig = DatasetEligibilityStatus.ELIGIBLE_WITH_LIMITATIONS
        else:
            elig = DatasetEligibilityStatus.ELIGIBLE

        ds_hash = canonical_hash(
            {
                "universe": universe,
                "start": start_date,
                "end": end_date,
                "as_of": cap_utc,
                "schema_version": self.config.historical_research.schema_version,
                "event_ids": [r["event_id"] for r in rows],
            },
            length=16,
        )
        manifest = ResearchEventDatasetManifest(
            dataset_id=f"NDS_{start_date.replace('-', '')}_{end_date.replace('-', '')}_{ds_hash[:8].upper()}",
            universe=universe,
            start_date=start_date,
            end_date=end_date,
            as_of_timestamp_utc=cap_utc,
            eligibility_status=elig,
            is_survivorship_bias_free=surv_free,
            includes_media_news=includes_media,
            event_count=len(rows),
            symbol_coverage_count=len(syms),
            event_type_counts=ev_type_counts,
            source_coverage_counts=src_counts,
            missing_ohlcv_events=missing_ohlcv,
            limitations=limitations,
            blocking_errors=blocking_errors,
            schema_version=self.config.historical_research.schema_version,
            dataset_hash=ds_hash,
            created_at_utc=datetime.now(timezone.utc).isoformat(),
        )
        if persist:
            self.repository.save_research_dataset(manifest)
        return manifest, rows

