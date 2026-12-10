"""
Incremental Scheduled & Manual Forward Disclosure Collector for PS-08A (Phase 7).
Reuses PS-08 NewsIngestionService & APScheduler pattern from MarketDataScheduler
without duplicating HTTP providers or activating stale feeds.
"""

import threading
import uuid
from datetime import datetime, timezone
from typing import Dict, List, Optional

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.interval import IntervalTrigger

from backend.event_risk_research.config import EventRiskResearchConfig
from backend.event_risk_research.persistence.repository import EventRiskRepository
from backend.event_risk_research.schemas import ForwardCollectionRunSummary
from backend.news_intelligence.enums import IngestionStatus
from backend.news_intelligence.normalization.timestamp_normalizer import parse_timestamp_to_utc
from backend.news_intelligence.services.intelligence_service import NewsIntelligenceService
from backend.utils.helpers import MARKET_TZ


class ForwardDisclosureCollector:
    """Lock-protected forward disclosure collector & source-health auditor."""

    def __init__(
        self,
        config: Optional[EventRiskResearchConfig] = None,
        repository: Optional[EventRiskRepository] = None,
        news_service: Optional[NewsIntelligenceService] = None,
    ):
        self.config = config or EventRiskResearchConfig()
        self.repository = repository or EventRiskRepository()
        self.news_service = news_service or NewsIntelligenceService()
        self._lock = threading.Lock()
        self.scheduler: Optional[BackgroundScheduler] = None

    def collect_once(self, trigger_mode: str = "MANUAL", symbol: Optional[str] = None) -> ForwardCollectionRunSummary:
        if not self._lock.acquire(blocking=False):
            raise RuntimeError("Forward disclosure collection already running.")

        try:
            started_utc = datetime.now(timezone.utc).isoformat()
            col_id = f"FWDCOL_{uuid.uuid4().hex[:10].upper()}"
            self.news_service.list_sources(sync_db=True)

            limit = self.config.forward_collection.batch_limit_per_source
            runs = self.news_service.ingest_all(symbol=symbol, limit=limit)
            new_evs = self.news_service.process_pending(limit=limit * 4)

            healthy_cnt = 0
            stale_failed_cnt = 0
            new_art = 0
            rev_art = 0
            src_statuses: List[Dict[str, object]] = []
            warnings: List[str] = []

            now_dt = datetime.now(timezone.utc)
            stale_sec = self.config.forward_collection.stale_hours_threshold * 3600

            for r in runs:
                new_art += r.items_persisted
                rev_art += r.items_revised
                prov = self.news_service.registry.get(r.source_id)
                meta = prov.get_provider_metadata() if prov else None
                last_ok = meta.last_successful_ingestion if meta else None
                is_stale = False
                if last_ok:
                    l_dt, _ = parse_timestamp_to_utc(last_ok)
                    if l_dt and (now_dt - l_dt).total_seconds() > stale_sec:
                        is_stale = True

                ok = r.status != IngestionStatus.FAILED and not is_stale
                if ok:
                    healthy_cnt += 1
                else:
                    stale_failed_cnt += 1
                    warnings.append(f"Source '{r.source_id}' failed/stale: {r.error_message or 'STALE'}")

                src_statuses.append(
                    {
                        "source_id": r.source_id,
                        "status": r.status.value,
                        "fetched": r.items_fetched,
                        "persisted": r.items_persisted,
                        "duplicates": r.items_duplicate,
                        "revised": r.items_revised,
                        "stale": is_stale,
                        "error": r.error_message,
                    }
                )

            if healthy_cnt == 0 and runs:
                overall_status = "FAILED"
            elif stale_failed_cnt > 0:
                overall_status = "PARTIAL"
            else:
                overall_status = "COMPLETED"

            summary = ForwardCollectionRunSummary(
                collection_id=col_id,
                trigger_mode=trigger_mode.upper(),
                status=overall_status,
                total_sources_polled=len(runs),
                healthy_sources=healthy_cnt,
                stale_or_failed_sources=stale_failed_cnt,
                new_articles=new_art,
                revised_articles=rev_art,
                new_events=len(new_evs),
                source_statuses=src_statuses,
                warnings=warnings,
                started_at_utc=started_utc,
                completed_at_utc=datetime.now(timezone.utc).isoformat(),
            )
            self.repository.save_forward_collection_run(summary)
            return summary
        finally:
            self._lock.release()

    def start_background_schedule(self) -> BackgroundScheduler:
        """Configure non-blocking APScheduler jobs matching MarketDataScheduler conventions."""
        if self.scheduler is None:
            self.scheduler = BackgroundScheduler(timezone=MARKET_TZ)
        fc = self.config.forward_collection
        self.scheduler.add_job(
            lambda: self.collect_once(trigger_mode="SCHEDULED"),
            trigger=CronTrigger(
                day_of_week="mon-fri",
                hour=fc.daily_cron_hour_ist,
                minute=fc.daily_cron_minute_ist,
                timezone=MARKET_TZ,
            ),
            id="ps08a_daily_forward_disclosures",
            replace_existing=True,
        )
        self.scheduler.add_job(
            lambda: self.collect_once(trigger_mode="SCHEDULED"),
            trigger=IntervalTrigger(minutes=fc.poll_interval_minutes),
            id="ps08a_interval_forward_disclosures",
            replace_existing=True,
        )
        if not self.scheduler.running:
            self.scheduler.start()
        return self.scheduler

