"""
Master Unified Facade for PS-08 News, Events & Sentiment Intelligence Engine.
Combines source registry, ingestion, deduplication, entity resolution, deterministic-first NLP,
scoring, point-in-time queries, impact studies, PS-07 datasets, human review, and reporting.
"""

from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

from backend.data_engine.data_service import MarketDataService
from backend.news_intelligence.config import NewsIntelligenceConfig
from backend.news_intelligence.enums import SourceOfficialTier
from backend.news_intelligence.impact_analysis.event_impact_service import EventImpactResearchService
from backend.news_intelligence.ingestion.ingestion_service import NewsIngestionService
from backend.news_intelligence.ingestion.provider_registry import NewsProviderRegistry
from backend.news_intelligence.processing.processing_pipeline import NewsProcessingPipeline
from backend.news_intelligence.reporting.news_report import NewsReportGenerator
from backend.news_intelligence.repositories.news_repository import NewsIntelligenceRepository
from backend.news_intelligence.schemas import (
    EventImpactWindowResult,
    IngestionRunSummary,
    NormalizedArticle,
    ProviderMetadata,
    ResearchEventDatasetManifest,
    StrategyEventContext,
    StructuredFinancialEvent,
)
from backend.news_intelligence.services.integration_service import NewsIntegrationService
from backend.news_intelligence.services.research_dataset_service import ResearchEventDatasetService


class NewsIntelligenceService:
    """Unified public interface for PS-08 intelligence workflows."""

    def __init__(
        self,
        config: Optional[NewsIntelligenceConfig] = None,
        repository: Optional[NewsIntelligenceRepository] = None,
        registry: Optional[NewsProviderRegistry] = None,
        market_data_service: Optional[MarketDataService] = None,
        report_generator: Optional[NewsReportGenerator] = None,
    ):
        self.config = config or NewsIntelligenceConfig()
        self.repository = repository or NewsIntelligenceRepository()
        self.registry = registry or NewsProviderRegistry(config=self.config)
        self.ingestion = NewsIngestionService(
            config=self.config,
            registry=self.registry,
            repository=self.repository,
        )
        self.pipeline = NewsProcessingPipeline(config=self.config)
        self.impact_service = EventImpactResearchService(
            market_data_service=market_data_service,
            repository=self.repository,
        )
        self.dataset_service = ResearchEventDatasetService(
            config=self.config,
            repository=self.repository,
            impact_service=self.impact_service,
        )
        self.integration_service = NewsIntegrationService(
            config=self.config,
            repository=self.repository,
        )
        self.reporter = report_generator or NewsReportGenerator()

    # ------------------------------------------------------------------
    # Source Registry & Ingestion
    # ------------------------------------------------------------------
    def list_sources(self, sync_db: bool = True) -> List[ProviderMetadata]:
        if sync_db:
            self.ingestion.sync_sources_to_db()
        return self.registry.list_metadata()

    def ingest_provider(
        self,
        provider_id: str,
        mode: str = "MANUAL",
        symbol: Optional[str] = None,
        start_date: Optional[str] = None,
        end_date: Optional[str] = None,
        limit: Optional[int] = None,
    ) -> IngestionRunSummary:
        return self.ingestion.ingest_from_provider(
            provider_id=provider_id,
            mode=mode,
            symbol=symbol,
            start_date=start_date,
            end_date=end_date,
            limit=limit,
        )

    def ingest_all(self, symbol: Optional[str] = None, limit: Optional[int] = None) -> List[IngestionRunSummary]:
        return self.ingestion.ingest_all_enabled(symbol=symbol, limit=limit)

    def ingest_historical_nse(
        self,
        symbol: str,
        start_date: str,
        end_date: str,
        limit: int = 200,
    ) -> IngestionRunSummary:
        return self.ingest_provider(
            provider_id="nse_corporate_announcements",
            mode="HISTORICAL",
            symbol=symbol,
            start_date=start_date,
            end_date=end_date,
            limit=limit,
        )

    # ------------------------------------------------------------------
    # Processing & Persistence
    # ------------------------------------------------------------------
    def process_pending(self, limit: int = 100) -> List[StructuredFinancialEvent]:
        pending = self.repository.list_pending_articles(limit=limit)
        sources = {m.provider_id: m for m in self.registry.list_metadata()}
        processed: List[StructuredFinancialEvent] = []
        recent_clusters = self.repository.list_recent_clusters(limit=250)

        for art in pending:
            src_meta = sources.get(art.source_id)
            tier = src_meta.official_tier if src_meta else SourceOfficialTier.SECONDARY
            rel = 0.98 if tier == SourceOfficialTier.OFFICIAL else 0.76
            ev = self.pipeline.process_article(
                article=art,
                source_reliability=rel,
                source_tier=tier,
                recent_clusters=recent_clusters,
                is_revision=(art.revision_count > 1),
            )
            self.repository.save_structured_event(ev)
            processed.append(ev)
            # Keep in-memory cluster list fresh across the batch so subsequent articles cluster accurately
            if ev.story_cluster_id and not any(c["cluster_id"] == ev.story_cluster_id for c in recent_clusters):
                recent_clusters.insert(
                    0,
                    {
                        "cluster_id": ev.story_cluster_id,
                        "primary_symbol": ev.primary_nse_symbol,
                        "canonical_headline": ev.event_description,
                        "first_seen_at_utc": ev.ingested_at_utc,
                        "latest_seen_at_utc": ev.available_at_utc,
                        "article_count": 1,
                    },
                )
        return processed

    # ------------------------------------------------------------------
    # Unified Point-in-Time Intelligence API
    # ------------------------------------------------------------------
    def get_company_news(
        self,
        symbol: str,
        as_of: Optional[str] = None,
        limit: int = 50,
    ) -> List[NormalizedArticle]:
        return self.repository.list_articles(symbol=symbol, as_of_utc=as_of, limit=limit)

    def get_company_events(
        self,
        symbol: str,
        start_time: Optional[str] = None,
        end_time: Optional[str] = None,
        as_of: Optional[str] = None,
        limit: int = 50,
    ) -> List[StructuredFinancialEvent]:
        return self.repository.query_events(
            symbol=symbol,
            start_utc=start_time,
            end_utc=end_time,
            as_of_utc=as_of,
            limit=limit,
        )

    def get_market_events(
        self,
        start_time: Optional[str] = None,
        end_time: Optional[str] = None,
        as_of: Optional[str] = None,
        limit: int = 100,
    ) -> List[StructuredFinancialEvent]:
        return self.repository.query_events(start_utc=start_time, end_utc=end_time, as_of_utc=as_of, limit=limit)

    def get_sector_events(
        self,
        sector: str,
        start_time: Optional[str] = None,
        end_time: Optional[str] = None,
        as_of: Optional[str] = None,
        limit: int = 50,
    ) -> List[StructuredFinancialEvent]:
        return self.repository.query_events(
            sector=sector,
            start_utc=start_time,
            end_utc=end_time,
            as_of_utc=as_of,
            limit=limit,
        )

    def get_high_importance_events(
        self,
        as_of: Optional[str] = None,
        min_importance: Optional[float] = None,
        limit: int = 50,
    ) -> List[StructuredFinancialEvent]:
        thresh = min_importance if min_importance is not None else self.config.event_importance.minimum_high_importance_score
        return self.repository.query_events(as_of_utc=as_of, min_importance=thresh, limit=limit)

    def get_intelligence_snapshot(self, as_of: Optional[str] = None, limit: int = 100) -> Dict[str, Any]:
        cap = as_of or datetime.now(timezone.utc).isoformat()
        events = self.repository.query_events(as_of_utc=cap, limit=limit)
        high_imp = [e for e in events if e.importance.importance_score >= self.config.event_importance.minimum_high_importance_score]
        neg_cnt = sum(1 for e in events if e.sentiment.sentiment_label.value == "NEGATIVE")
        pos_cnt = sum(1 for e in events if e.sentiment.sentiment_label.value == "POSITIVE")
        return {
            "as_of_utc": cap,
            "processing_version": self.config.processing.processing_version,
            "total_events_available": len(events),
            "high_importance_count": len(high_imp),
            "positive_count": pos_cnt,
            "negative_count": neg_cnt,
            "source_coverage": sorted({e.source_id for e in events}),
            "events": [e.model_dump(mode="json") for e in events[:25]],
        }

    # ------------------------------------------------------------------
    # Impact, PS-07 Datasets, Strategy Context & Review
    # ------------------------------------------------------------------
    def get_event_impact(self, event_id: str, windows: Optional[List[str]] = None) -> List[EventImpactWindowResult]:
        ev = self.repository.get_event(event_id)
        if ev is None:
            raise ValueError(f"Event '{event_id}' not found.")
        res = self.impact_service.analyze_event_impact(ev, windows=windows, persist=True)
        self.reporter.export_impact_report(event_id, res)
        return res

    def build_research_dataset(
        self,
        start_date: str,
        end_date: str,
        universe: str = "NIFTY_50",
        as_of_timestamp_utc: Optional[str] = None,
        require_official_only: bool = True,
        require_media_news_history: bool = False,
        include_impact_labels: bool = False,
    ) -> Tuple[ResearchEventDatasetManifest, List[Dict[str, Any]]]:
        manifest, rows = self.dataset_service.build_dataset(
            start_date=start_date,
            end_date=end_date,
            universe=universe,
            as_of_timestamp_utc=as_of_timestamp_utc,
            require_official_only=require_official_only,
            require_media_news_history=require_media_news_history,
            include_impact_labels=include_impact_labels,
            persist=True,
        )
        self.reporter.export_research_dataset_report(manifest, rows)
        return manifest, rows

    def get_strategy_context(self, symbol: str, decision_timestamp_utc: str) -> StrategyEventContext:
        return self.integration_service.get_strategy_event_context(
            symbol=symbol,
            decision_timestamp_utc=decision_timestamp_utc,
        )

    def submit_review(
        self,
        event_id: str,
        reviewer: str,
        review_target: str,
        corrected_payload: Dict[str, Any],
        notes: Optional[str] = None,
    ) -> Dict[str, Any]:
        return self.repository.submit_human_review(
            event_id=event_id,
            reviewer=reviewer,
            review_target=review_target,
            corrected_payload=corrected_payload,
            notes=notes,
        )

    def export_full_intelligence_reports(self) -> Dict[str, Dict[str, str]]:
        sources = self.list_sources(sync_db=True)
        events = self.repository.query_events(limit=250)
        return {
            "source_health": self.reporter.export_source_health_report(sources),
            "events": self.reporter.export_events_report(events, tag="all_events"),
        }

