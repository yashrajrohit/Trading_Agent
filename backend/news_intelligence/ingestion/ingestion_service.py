"""
Fault-Tolerant News Ingestion Engine for PS-08.
Handles manual, scheduled, symbol, historical, and provider-specific ingestion modes
without letting one provider failure block other sources.
"""

import time
import uuid
from datetime import datetime, timezone
from typing import List, Optional

from backend.news_intelligence.config import NewsIntelligenceConfig
from backend.news_intelligence.enums import IngestionStatus
from backend.news_intelligence.ingestion.provider_registry import NewsProviderRegistry
from backend.news_intelligence.normalization.article_normalizer import ArticleNormalizer
from backend.news_intelligence.repositories.news_repository import NewsIntelligenceRepository
from backend.news_intelligence.schemas import IngestionRunSummary, NormalizedArticle


class NewsIngestionService:
    """Executes idempotent, timestamp-safe batch ingestion across configured providers."""

    def __init__(
        self,
        config: Optional[NewsIntelligenceConfig] = None,
        registry: Optional[NewsProviderRegistry] = None,
        repository: Optional[NewsIntelligenceRepository] = None,
    ):
        self.config = config or NewsIntelligenceConfig()
        self.registry = registry or NewsProviderRegistry(config=self.config)
        self.repository = repository or NewsIntelligenceRepository()
        self.normalizer = ArticleNormalizer(
            skew_tolerance_seconds=self.config.historical_research.future_clock_skew_tolerance_seconds,
        )

    def sync_sources_to_db(self) -> None:
        for prov in self.registry.list_providers():
            self.repository.upsert_source_metadata(prov.get_provider_metadata())

    def ingest_from_provider(
        self,
        provider_id: str,
        mode: str = "MANUAL",
        symbol: Optional[str] = None,
        start_date: Optional[str] = None,
        end_date: Optional[str] = None,
        limit: Optional[int] = None,
    ) -> IngestionRunSummary:
        prov = self.registry.get(provider_id)
        if prov is None:
            raise ValueError(f"News provider '{provider_id}' is not registered or enabled.")

        t0 = time.perf_counter()
        started_utc = datetime.now(timezone.utc).isoformat()
        ing_id = f"NING_{uuid.uuid4().hex[:10].upper()}"
        max_items = limit or self.config.ingestion.batch_size
        meta = prov.get_provider_metadata()
        self.repository.upsert_source_metadata(meta)

        is_official = meta.official_tier.value == "OFFICIAL"
        src_rel = 0.98 if is_official else 0.76

        persisted = 0
        duplicates = 0
        revised = 0
        failed = 0
        fetched = 0
        err_msg: Optional[str] = None

        try:
            if mode.upper() == "HISTORICAL" and start_date and end_date:
                raw_items = prov.fetch_historical(start_date=start_date, end_date=end_date, symbol=symbol, limit=max_items)
            else:
                raw_items = prov.fetch_latest(symbol=symbol, limit=max_items)
            fetched = len(raw_items)

            for raw in raw_items:
                try:
                    norm = self.normalizer.normalize(
                        raw=raw,
                        source_reliability=src_rel,
                        is_official_indian_source=is_official,
                    )
                    if norm.ingestion_status == IngestionStatus.INVALID:
                        failed += 1
                        continue
                    action, _ = self.repository.upsert_article_with_revision(norm)
                    if action == "PERSISTED":
                        persisted += 1
                    elif action == "DUPLICATE":
                        duplicates += 1
                    elif action == "REVISED":
                        revised += 1
                except Exception:
                    failed += 1

            status = IngestionStatus.PERSISTED if (persisted + revised + duplicates > 0 or fetched == 0) else IngestionStatus.FAILED
        except Exception as exc:
            status = IngestionStatus.FAILED
            err_msg = f"{type(exc).__name__}: {exc}"

        self.repository.upsert_source_metadata(prov.get_provider_metadata())
        done_utc = datetime.now(timezone.utc).isoformat()
        summary = IngestionRunSummary(
            ingestion_id=ing_id,
            source_id=provider_id,
            ingestion_mode=mode.upper(),
            target_symbol=symbol,
            status=status,
            items_fetched=fetched,
            items_persisted=persisted,
            items_duplicate=duplicates,
            items_revised=revised,
            items_failed=failed,
            latency_ms=round((time.perf_counter() - t0) * 1000.0, 2),
            error_message=err_msg,
            started_at_utc=started_utc,
            completed_at_utc=done_utc,
        )
        self.repository.save_ingestion_run(summary)
        return summary

    def ingest_all_enabled(self, symbol: Optional[str] = None, limit: Optional[int] = None) -> List[IngestionRunSummary]:
        results: List[IngestionRunSummary] = []
        for prov in self.registry.list_providers():
            # Partial batch resilience: never allow one failing source to abort the cycle
            res = self.ingest_from_provider(prov.provider_id, mode="MANUAL", symbol=symbol, limit=limit)
            results.append(res)
        return results

