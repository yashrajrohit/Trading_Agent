"""
SQLAlchemy Repository for PS-08 News, Events & Sentiment Intelligence Engine.
Enforces idempotent persistence, immutable original timestamps, revision preservation,
strict `available_at <= as_of` queries, and append-only human review logs.
"""

import json
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

from backend.database.connection import get_db_session
from backend.database.models import (
    EventClassificationRecord,
    EventEntityRecord,
    EventImpactRecord,
    EventImportanceRecord,
    EventNoveltyRecord,
    FinancialEventRecord,
    NewsArticleRecord,
    NewsArticleRevisionRecord,
    NewsIngestionRecord,
    NewsResearchDatasetRecord,
    NewsReviewRecord,
    NewsSourceRecord,
    NewsStoryClusterRecord,
    SentimentAnalysisRecord,
)
from backend.news_intelligence.schemas import (
    EventImpactWindowResult,
    IngestionRunSummary,
    NormalizedArticle,
    ProviderMetadata,
    ResearchEventDatasetManifest,
    StructuredFinancialEvent,
)
from backend.news_intelligence.utils.hashing import canonical_hash


class NewsIntelligenceRepository:
    """Thread-safe atomic SQLAlchemy CRUD & point-in-time query repository."""

    def upsert_source_metadata(self, meta: ProviderMetadata) -> None:
        now_iso = datetime.now(timezone.utc).isoformat()
        with get_db_session() as db:
            rec = db.query(NewsSourceRecord).filter(NewsSourceRecord.source_id == meta.provider_id).first()
            payload = meta.model_dump_json()
            if rec is None:
                rec = NewsSourceRecord(
                    source_id=meta.provider_id,
                    provider_name=meta.provider_name,
                    source_type=meta.source_type.value,
                    official_tier=meta.official_tier.value,
                    reliability_score=0.98 if meta.official_tier.value == "OFFICIAL" else 0.76,
                    timestamp_reliability=meta.timestamp_reliability.value,
                    licensing_status=meta.data_licensing_constraints[:64],
                    supported_historical_range=meta.supported_historical_range[:128],
                    health_status=meta.health_status,
                    circuit_state=meta.circuit_state,
                    last_success_at=meta.last_successful_ingestion,
                    last_failure_at=meta.last_failed_ingestion,
                    metadata_json=payload,
                    updated_at=now_iso,
                )
                db.add(rec)
            else:
                rec.health_status = meta.health_status
                rec.circuit_state = meta.circuit_state
                rec.last_success_at = meta.last_successful_ingestion or rec.last_success_at
                rec.last_failure_at = meta.last_failed_ingestion or rec.last_failure_at
                rec.metadata_json = payload
                rec.updated_at = now_iso

    def list_sources(self) -> List[ProviderMetadata]:
        with get_db_session() as db:
            rows = db.query(NewsSourceRecord).order_by(NewsSourceRecord.source_id.asc()).all()
            return [ProviderMetadata.model_validate_json(r.metadata_json) for r in rows]

    def save_ingestion_run(self, run: IngestionRunSummary) -> None:
        with get_db_session() as db:
            rec = NewsIngestionRecord(
                ingestion_id=run.ingestion_id,
                source_id=run.source_id,
                ingestion_mode=run.ingestion_mode,
                target_symbol=run.target_symbol,
                status=run.status.value,
                items_fetched=run.items_fetched,
                items_persisted=run.items_persisted,
                items_duplicate=run.items_duplicate,
                items_revised=run.items_revised,
                items_failed=run.items_failed,
                latency_ms=run.latency_ms,
                error_message=run.error_message,
                started_at=run.started_at_utc,
                completed_at=run.completed_at_utc,
                summary_json=run.model_dump_json(),
            )
            db.add(rec)

    def list_recent_clusters(self, limit: int = 200) -> List[Dict[str, Any]]:
        with get_db_session() as db:
            rows = (
                db.query(NewsStoryClusterRecord)
                .order_by(NewsStoryClusterRecord.latest_seen_at_utc.desc())
                .limit(limit)
                .all()
            )
            return [
                {
                    "cluster_id": r.cluster_id,
                    "primary_symbol": r.primary_symbol,
                    "canonical_headline": r.canonical_headline,
                    "first_seen_at_utc": r.first_seen_at_utc,
                    "latest_seen_at_utc": r.latest_seen_at_utc,
                    "article_count": r.article_count,
                }
                for r in rows
            ]

    def upsert_article_with_revision(
        self,
        article: NormalizedArticle,
        cluster_id: Optional[str] = None,
        cluster_symbol: Optional[str] = None,
    ) -> Tuple[str, NormalizedArticle]:
        """
        Persist article idempotently without ever overwriting original `first_seen_at_utc` or
        `available_at_utc` on subsequent corrections.
        Returns action in {'PERSISTED', 'DUPLICATE', 'REVISED'}.
        """
        cid = cluster_id or article.cluster_id
        with get_db_session() as db:
            # Match by article_id first, then same canonical_url or exact content_hash
            existing = db.query(NewsArticleRecord).filter(NewsArticleRecord.article_id == article.article_id).first()
            if existing is None and article.canonical_url:
                existing = (
                    db.query(NewsArticleRecord)
                    .filter(
                        NewsArticleRecord.source_id == article.source_id,
                        NewsArticleRecord.canonical_url == article.canonical_url,
                    )
                    .first()
                )
            if existing is None:
                existing = (
                    db.query(NewsArticleRecord)
                    .filter(NewsArticleRecord.content_hash == article.content_hash)
                    .first()
                )

            if existing is not None:
                if existing.content_hash == article.content_hash:
                    return "DUPLICATE", NormalizedArticle.model_validate_json(existing.article_json)

                # Revised/corrected source article -> append revision record & keep original first_seen/available_at
                rev_num = int(existing.revision_count) + 1
                rev_rec = NewsArticleRevisionRecord(
                    revision_id=f"REV_{uuid.uuid4().hex[:10].upper()}",
                    article_id=existing.article_id,
                    revision_number=rev_num,
                    previous_content_hash=existing.content_hash,
                    new_content_hash=article.content_hash,
                    observed_at_utc=article.timestamps.ingested_at_utc,
                    prior_updated_at_raw=existing.updated_at_utc,
                    new_updated_at_raw=article.timestamps.updated_at_utc,
                    revision_json=json.dumps(
                        {
                            "previous_headline": existing.headline,
                            "new_headline": article.headline,
                            "previous_summary": existing.summary_text,
                            "new_summary": article.summary_text,
                        },
                        default=str,
                    ),
                )
                db.add(rev_rec)
                preserved_ts = article.timestamps.model_copy(
                    update={
                        "first_seen_at_utc": existing.first_seen_at_utc,
                        "available_at_utc": existing.available_at_utc,
                    }
                )
                upd_art = article.model_copy(
                    update={
                        "article_id": existing.article_id,
                        "timestamps": preserved_ts,
                        "revision_count": rev_num,
                        "cluster_id": existing.cluster_id or cid,
                    }
                )
                existing.content_hash = article.content_hash
                existing.headline_hash = article.headline_hash
                existing.headline = article.headline
                existing.summary_text = article.summary_text
                existing.updated_at_utc = article.timestamps.updated_at_utc or article.timestamps.ingested_at_utc
                existing.revision_count = rev_num
                existing.processing_status = "PENDING"
                existing.article_json = upd_art.model_dump_json()
                return "REVISED", upd_art

            # Ensure source_id FK exists cleanly if article arrives before explicit source registry sync
            src_rec = db.query(NewsSourceRecord).filter(NewsSourceRecord.source_id == article.source_id).first()
            if src_rec is None:
                db.add(
                    NewsSourceRecord(
                        source_id=article.source_id,
                        provider_name=article.source_id,
                        source_type="OFFICIAL_EXCHANGE" if article.source_id.startswith("nse_") else "MEDIA_RSS",
                        official_tier="OFFICIAL" if article.source_id.startswith(("nse_", "sebi_", "rbi_")) else "SECONDARY",
                        reliability_score=0.98 if article.source_id.startswith(("nse_", "sebi_", "rbi_")) else 0.76,
                        timestamp_reliability=article.timestamps.timestamp_quality.value,
                        licensing_status="Auto-registered source stub",
                        supported_historical_range="Unspecified",
                        health_status="UNKNOWN",
                        circuit_state="CLOSED",
                        metadata_json="{}",
                        updated_at=article.timestamps.ingested_at_utc,
                    )
                )
                db.flush()

            # Ensure cluster exists before FK assignment
            if cid:
                cl = db.query(NewsStoryClusterRecord).filter(NewsStoryClusterRecord.cluster_id == cid).first()
                if cl is None:
                    db.add(
                        NewsStoryClusterRecord(
                            cluster_id=cid,
                            primary_symbol=cluster_symbol or article.primary_symbol_hint,
                            canonical_headline=article.headline,
                            headline_signature=article.headline_hash,
                            first_seen_at_utc=article.timestamps.first_seen_at_utc,
                            latest_seen_at_utc=article.timestamps.available_at_utc,
                            article_count=1,
                            cluster_json=json.dumps({"cluster_id": cid, "headline": article.headline}),
                        )
                    )
                else:
                    cl.article_count += 1
                    cl.latest_seen_at_utc = max(cl.latest_seen_at_utc, article.timestamps.available_at_utc)

            stored_art = article.model_copy(update={"cluster_id": cid})
            rec = NewsArticleRecord(
                article_id=stored_art.article_id,
                source_id=stored_art.source_id,
                provider_article_id=stored_art.provider_article_id,
                cluster_id=cid,
                canonical_url=stored_art.canonical_url,
                content_hash=stored_art.content_hash,
                headline_hash=stored_art.headline_hash,
                primary_symbol_hint=stored_art.primary_symbol_hint,
                headline=stored_art.headline,
                summary_text=stored_art.summary_text,
                attachment_url=stored_art.attachment_url,
                exchdisstime_raw=stored_art.timestamps.exchdisstime_raw,
                an_dt_raw=stored_art.timestamps.an_dt_raw,
                rss_pubdate_raw=stored_art.timestamps.rss_pubdate_raw,
                original_timezone=stored_art.timestamps.original_timezone,
                published_at_utc=stored_art.timestamps.published_at_utc,
                updated_at_utc=stored_art.timestamps.updated_at_utc,
                ingested_at_utc=stored_art.timestamps.ingested_at_utc,
                first_seen_at_utc=stored_art.timestamps.first_seen_at_utc,
                available_at_utc=stored_art.timestamps.available_at_utc,
                event_effective_at_utc=stored_art.timestamps.event_effective_at_utc,
                timestamp_precedence_rule=stored_art.timestamps.precedence_rule_applied,
                timestamp_quality=stored_art.timestamps.timestamp_quality.value,
                ingestion_status="PERSISTED",
                processing_status="PENDING",
                revision_count=stored_art.revision_count,
                article_json=stored_art.model_dump_json(),
                raw_payload_json=json.dumps(stored_art.raw_payload, default=str)[:32000] if stored_art.raw_payload else None,
            )
            db.add(rec)
            return "PERSISTED", stored_art

    def list_pending_articles(self, limit: int = 100) -> List[NormalizedArticle]:
        with get_db_session() as db:
            rows = (
                db.query(NewsArticleRecord)
                .filter(NewsArticleRecord.processing_status == "PENDING")
                .order_by(NewsArticleRecord.available_at_utc.asc())
                .limit(limit)
                .all()
            )
            return [NormalizedArticle.model_validate_json(r.article_json) for r in rows]

    def list_articles(
        self,
        symbol: Optional[str] = None,
        as_of_utc: Optional[str] = None,
        limit: int = 100,
    ) -> List[NormalizedArticle]:
        with get_db_session() as db:
            q = db.query(NewsArticleRecord)
            if symbol:
                clean = symbol.strip().upper().replace(".NS", "")
                q = q.filter(NewsArticleRecord.primary_symbol_hint == clean)
            if as_of_utc:
                q = q.filter(NewsArticleRecord.available_at_utc <= as_of_utc)
            rows = q.order_by(NewsArticleRecord.available_at_utc.desc()).limit(limit).all()
            return [NormalizedArticle.model_validate_json(r.article_json) for r in rows]

    def get_revisions(self, article_id: str) -> List[Dict[str, Any]]:
        with get_db_session() as db:
            rows = (
                db.query(NewsArticleRevisionRecord)
                .filter(NewsArticleRevisionRecord.article_id == article_id)
                .order_by(NewsArticleRevisionRecord.revision_number.asc())
                .all()
            )
            return [
                {
                    "revision_id": r.revision_id,
                    "revision_number": r.revision_number,
                    "observed_at_utc": r.observed_at_utc,
                    "previous_content_hash": r.previous_content_hash,
                    "new_content_hash": r.new_content_hash,
                    "details": json.loads(r.revision_json),
                }
                for r in rows
            ]

    def save_structured_event(self, event: StructuredFinancialEvent) -> None:
        with get_db_session() as db:
            # Ensure cluster exists if referenced
            if event.story_cluster_id:
                cl = db.query(NewsStoryClusterRecord).filter(NewsStoryClusterRecord.cluster_id == event.story_cluster_id).first()
                if cl is None:
                    db.add(
                        NewsStoryClusterRecord(
                            cluster_id=event.story_cluster_id,
                            primary_symbol=event.primary_nse_symbol,
                            canonical_headline=event.event_description,
                            headline_signature=canonical_hash(event.event_description, 32),
                            first_seen_at_utc=event.ingested_at_utc,
                            latest_seen_at_utc=event.available_at_utc,
                            article_count=1,
                            cluster_json=json.dumps({"cluster_id": event.story_cluster_id}),
                        )
                    )
                    db.flush()
                else:
                    cl.article_count += 1
                    cl.latest_seen_at_utc = max(cl.latest_seen_at_utc, event.available_at_utc)
                    db.flush()

            existing = db.query(FinancialEventRecord).filter(FinancialEventRecord.event_id == event.event_id).first()
            payload = event.model_dump_json()
            primary_art = event.source_article_ids[0]
            if existing is None:
                db.add(
                    FinancialEventRecord(
                        event_id=event.event_id,
                        cluster_id=event.story_cluster_id,
                        primary_article_id=primary_art,
                        primary_symbol=event.primary_symbol,
                        primary_sector=event.primary_sector,
                        event_type=event.event_type.value,
                        event_subtype=event.event_subtype,
                        published_at_utc=event.published_at_utc,
                        available_at_utc=event.available_at_utc,
                        event_effective_at_utc=event.event_effective_at_utc,
                        ingested_at_utc=event.ingested_at_utc,
                        processed_at_utc=event.processed_at_utc,
                        sentiment_label=event.sentiment.sentiment_label.value,
                        sentiment_score=event.sentiment.sentiment_score,
                        sentiment_confidence=event.sentiment.confidence,
                        importance_score=event.importance.importance_score,
                        importance_level=event.importance.importance_level.value,
                        novelty_score=event.novelty.novelty_score,
                        novelty_level=event.novelty.novelty_level.value,
                        entity_confidence=event.entity_confidence,
                        classification_confidence=event.classification_confidence,
                        source_reliability=event.source_reliability,
                        classification_version=event.classification_version,
                        processing_version=event.processing_version,
                        event_status=event.event_status,
                        review_status=event.review_status.value,
                        event_json=payload,
                        created_at=event.created_at_utc,
                        updated_at=event.updated_at_utc,
                    )
                )
            else:
                existing.event_type = event.event_type.value
                existing.sentiment_label = event.sentiment.sentiment_label.value
                existing.sentiment_score = event.sentiment.sentiment_score
                existing.importance_score = event.importance.importance_score
                existing.importance_level = event.importance.importance_level.value
                existing.novelty_score = event.novelty.novelty_score
                existing.novelty_level = event.novelty.novelty_level.value
                existing.event_json = payload
                existing.updated_at = event.updated_at_utc

            # Flush parent before inserting versioned child telemetry
            db.flush()

            db.query(EventEntityRecord).filter(EventEntityRecord.event_id == event.event_id).delete()
            for idx, ent in enumerate(event.entities):
                db.add(
                    EventEntityRecord(
                        entity_record_id=f"EENT_{canonical_hash(f'{event.event_id}_{idx}_{ent.nse_symbol}', 12).upper()}",
                        article_id=primary_art,
                        event_id=event.event_id,
                        entity_type=ent.entity_type.value,
                        nse_symbol=ent.nse_symbol,
                        yahoo_symbol=ent.yahoo_symbol,
                        sector=ent.sector,
                        resolution_method=ent.resolution_method,
                        confidence=ent.confidence,
                        review_required=ent.review_required,
                        entity_json=ent.model_dump_json(),
                    )
                )

            db.add(
                EventClassificationRecord(
                    classification_id=f"ECLS_{uuid.uuid4().hex[:10].upper()}",
                    event_id=event.event_id,
                    article_id=primary_art,
                    primary_event_type=event.event_type.value,
                    classification_method="DETERMINISTIC",
                    model_version=event.classification_version,
                    confidence=event.classification_confidence,
                    review_status=event.review_status.value,
                    created_at=event.processed_at_utc,
                    classification_json=json.dumps({"event_type": event.event_type.value, "evidence": event.event_evidence}),
                )
            )
            db.add(
                SentimentAnalysisRecord(
                    sentiment_id=f"ESNT_{uuid.uuid4().hex[:10].upper()}",
                    event_id=event.event_id,
                    sentiment_label=event.sentiment.sentiment_label.value,
                    sentiment_score=event.sentiment.sentiment_score,
                    confidence=event.sentiment.confidence,
                    method=event.sentiment.method,
                    model_version=event.sentiment.model_version,
                    processed_at_utc=event.sentiment.processed_at_utc,
                    sentiment_json=event.sentiment.model_dump_json(),
                )
            )
            db.add(
                EventImportanceRecord(
                    importance_id=f"EIMP_{uuid.uuid4().hex[:10].upper()}",
                    event_id=event.event_id,
                    importance_score=event.importance.importance_score,
                    importance_level=event.importance.importance_level.value,
                    confidence=event.importance.confidence,
                    scoring_version=event.importance.scoring_version,
                    created_at=event.processed_at_utc,
                    importance_json=event.importance.model_dump_json(),
                )
            )
            db.add(
                EventNoveltyRecord(
                    novelty_id=f"ENOV_{uuid.uuid4().hex[:10].upper()}",
                    event_id=event.event_id,
                    novelty_score=event.novelty.novelty_score,
                    novelty_level=event.novelty.novelty_level.value,
                    novelty_version=event.novelty.novelty_version,
                    created_at=event.processed_at_utc,
                    novelty_json=event.novelty.model_dump_json(),
                )
            )

            art_rec = db.query(NewsArticleRecord).filter(NewsArticleRecord.article_id == primary_art).first()
            if art_rec is not None:
                art_rec.processing_status = "PROCESSED"
                art_rec.processed_at_utc = event.processed_at_utc

    def get_event(self, event_id: str) -> Optional[StructuredFinancialEvent]:
        with get_db_session() as db:
            rec = db.query(FinancialEventRecord).filter(FinancialEventRecord.event_id == event_id).first()
            return StructuredFinancialEvent.model_validate_json(rec.event_json) if rec else None

    def query_events(
        self,
        symbol: Optional[str] = None,
        sector: Optional[str] = None,
        start_utc: Optional[str] = None,
        end_utc: Optional[str] = None,
        as_of_utc: Optional[str] = None,
        min_importance: Optional[float] = None,
        sentiment_label: Optional[str] = None,
        limit: int = 100,
    ) -> List[StructuredFinancialEvent]:
        with get_db_session() as db:
            q = db.query(FinancialEventRecord)
            if symbol:
                sym_clean = symbol.strip().upper()
                if not sym_clean.endswith(".NS") and not sym_clean.startswith("^"):
                    sym_clean = f"{sym_clean}.NS"
                q = q.filter(FinancialEventRecord.primary_symbol == sym_clean)
            if sector:
                q = q.filter(FinancialEventRecord.primary_sector == sector)
            if start_utc:
                q = q.filter(FinancialEventRecord.available_at_utc >= start_utc)
            effective_end = min([x for x in (end_utc, as_of_utc) if x], default=None)
            if effective_end:
                q = q.filter(FinancialEventRecord.available_at_utc <= effective_end)
            if min_importance is not None:
                q = q.filter(FinancialEventRecord.importance_score >= min_importance)
            if sentiment_label:
                q = q.filter(FinancialEventRecord.sentiment_label == sentiment_label.upper())

            rows = q.order_by(FinancialEventRecord.available_at_utc.desc()).limit(limit).all()
            return [StructuredFinancialEvent.model_validate_json(r.event_json) for r in rows]

    def save_event_impact(self, res: EventImpactWindowResult) -> None:
        now_utc = datetime.now(timezone.utc).isoformat()
        with get_db_session() as db:
            db.add(
                EventImpactRecord(
                    impact_id=res.impact_id,
                    event_id=res.event_id,
                    symbol=res.symbol,
                    event_date=res.event_date,
                    window_label=res.window_label,
                    methodology=res.methodology,
                    raw_return_pct=res.raw_return_pct,
                    benchmark_return_pct=res.benchmark_return_pct,
                    abnormal_return_pct=res.abnormal_return_pct,
                    volume_change_ratio=res.volume_change_ratio,
                    data_quality=res.data_quality,
                    computed_at_utc=now_utc,
                    impact_json=res.model_dump_json(),
                )
            )

    def save_research_dataset(self, manifest: ResearchEventDatasetManifest) -> None:
        with get_db_session() as db:
            existing = db.query(NewsResearchDatasetRecord).filter(
                NewsResearchDatasetRecord.dataset_id == manifest.dataset_id
            ).first()
            if existing is not None:
                existing.eligibility_status = manifest.eligibility_status.value
                existing.event_count = manifest.event_count
                existing.manifest_json = manifest.model_dump_json()
                return
            db.add(
                NewsResearchDatasetRecord(
                    dataset_id=manifest.dataset_id,
                    universe=manifest.universe,
                    start_date=manifest.start_date,
                    end_date=manifest.end_date,
                    eligibility_status=manifest.eligibility_status.value,
                    is_survivorship_bias_free=manifest.is_survivorship_bias_free,
                    dataset_hash=manifest.dataset_hash,
                    schema_version=manifest.schema_version,
                    event_count=manifest.event_count,
                    created_at_utc=manifest.created_at_utc,
                    manifest_json=manifest.model_dump_json(),
                )
            )

    def submit_human_review(
        self,
        event_id: str,
        reviewer: str,
        review_target: str,
        corrected_payload: Dict[str, Any],
        notes: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Append human correction cleanly WITHOUT erasing machine model predictions."""
        now_utc = datetime.now(timezone.utc).isoformat()
        with get_db_session() as db:
            ev_rec = db.query(FinancialEventRecord).filter(FinancialEventRecord.event_id == event_id).first()
            if ev_rec is None:
                raise ValueError(f"Event '{event_id}' not found for review.")
            existing_revs = db.query(NewsReviewRecord).filter(NewsReviewRecord.event_id == event_id).count()
            orig_snapshot = {
                "event_type": ev_rec.event_type,
                "sentiment_label": ev_rec.sentiment_label,
                "sentiment_score": ev_rec.sentiment_score,
                "importance_score": ev_rec.importance_score,
                "review_status": ev_rec.review_status,
            }
            rev_id = f"NREV_{uuid.uuid4().hex[:10].upper()}"
            db.add(
                NewsReviewRecord(
                    review_id=rev_id,
                    article_id=ev_rec.primary_article_id,
                    event_id=event_id,
                    reviewer=reviewer,
                    review_status="CORRECTED",
                    review_target=review_target.upper(),
                    original_value_json=json.dumps(orig_snapshot),
                    corrected_value_json=json.dumps(corrected_payload),
                    notes=notes,
                    version=existing_revs + 1,
                    reviewed_at_utc=now_utc,
                )
            )
            ev_rec.review_status = "CORRECTED"
            ev_rec.updated_at = now_utc
            return {
                "review_id": rev_id,
                "event_id": event_id,
                "version": existing_revs + 1,
                "original_machine_output": orig_snapshot,
                "corrected_payload": corrected_payload,
                "reviewed_at_utc": now_utc,
            }
