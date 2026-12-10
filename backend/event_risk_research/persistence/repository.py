"""
SQLAlchemy Repository for PS-08A Historical Disclosure Research & Event-Risk Validation.
Handles backfill jobs & checkpoints, quality audits, event studies, versioned policies,
baseline vs event-aware experiments, point-in-time decision trails, and forward runs.
"""

import json
import uuid
from typing import Any, Dict, List, Optional

from backend.database.connection import get_db_session
from backend.database.models import (
    DisclosureBackfillCheckpointRecord,
    DisclosureBackfillJobRecord,
    EventAwareStrategyExperimentRecord,
    EventDecisionAuditRecord,
    EventRiskPolicyRecord,
    EventStudyExperimentRecord,
    ForwardDisclosureCollectionRunRecord,
    HistoricalDisclosureQualityAuditRecord,
)
from backend.event_risk_research.config import EventRiskPolicyConfig
from backend.event_risk_research.enums import BackfillJobStatus, CheckpointStatus
from backend.event_risk_research.schemas import (
    BackfillCheckpointState,
    BackfillJobState,
    EventAwareExperimentResult,
    EventPolicyEvaluationDecision,
    EventStudyExperimentResult,
    ForwardCollectionRunSummary,
    HistoricalDisclosureQualityAudit,
)


class EventRiskRepository:
    """Thread-safe atomic SQLAlchemy CRUD repository for PS-08A."""

    def save_backfill_job(self, job: BackfillJobState) -> None:
        with get_db_session() as db:
            rec = db.query(DisclosureBackfillJobRecord).filter(DisclosureBackfillJobRecord.job_id == job.job_id).first()
            payload = job.model_dump_json()
            if rec is None:
                db.add(
                    DisclosureBackfillJobRecord(
                        job_id=job.job_id,
                        source_id=job.source_id,
                        universe_mode=job.universe_mode.value,
                        start_date=job.start_date,
                        end_date=job.end_date,
                        status=job.status.value,
                        total_symbols=job.total_symbols,
                        completed_symbols=job.completed_symbols,
                        total_windows=job.total_windows,
                        successful_windows=job.successful_windows,
                        failed_windows=job.failed_windows,
                        fetched_records=job.fetched_records,
                        persisted_records=job.persisted_records,
                        duplicate_records=job.duplicate_records,
                        revised_records=job.revised_records,
                        events_processed=job.events_processed,
                        config_hash=job.config_hash,
                        started_at_utc=job.started_at_utc,
                        completed_at_utc=job.completed_at_utc,
                        job_json=payload,
                    )
                )
            else:
                rec.status = job.status.value
                rec.completed_symbols = job.completed_symbols
                rec.successful_windows = job.successful_windows
                rec.failed_windows = job.failed_windows
                rec.fetched_records = job.fetched_records
                rec.persisted_records = job.persisted_records
                rec.duplicate_records = job.duplicate_records
                rec.revised_records = job.revised_records
                rec.events_processed = job.events_processed
                rec.completed_at_utc = job.completed_at_utc
                rec.job_json = payload

    def get_backfill_job(self, job_id: str) -> Optional[BackfillJobState]:
        with get_db_session() as db:
            rec = db.query(DisclosureBackfillJobRecord).filter(DisclosureBackfillJobRecord.job_id == job_id).first()
            return BackfillJobState.model_validate_json(rec.job_json) if rec else None

    def list_backfill_jobs(self, limit: int = 20) -> List[BackfillJobState]:
        with get_db_session() as db:
            rows = (
                db.query(DisclosureBackfillJobRecord)
                .order_by(DisclosureBackfillJobRecord.started_at_utc.desc())
                .limit(limit)
                .all()
            )
            return [BackfillJobState.model_validate_json(r.job_json) for r in rows]

    def upsert_checkpoint(self, cp: BackfillCheckpointState) -> None:
        with get_db_session() as db:
            rec = (
                db.query(DisclosureBackfillCheckpointRecord)
                .filter(
                    DisclosureBackfillCheckpointRecord.job_id == cp.job_id,
                    DisclosureBackfillCheckpointRecord.nse_symbol == cp.nse_symbol,
                    DisclosureBackfillCheckpointRecord.window_start == cp.window_start,
                    DisclosureBackfillCheckpointRecord.window_end == cp.window_end,
                )
                .first()
            )
            if rec is None:
                db.add(
                    DisclosureBackfillCheckpointRecord(
                        checkpoint_id=cp.checkpoint_id,
                        job_id=cp.job_id,
                        nse_symbol=cp.nse_symbol,
                        window_index=cp.window_index,
                        window_start=cp.window_start,
                        window_end=cp.window_end,
                        status=cp.status.value,
                        fetched_count=cp.fetched_count,
                        persisted_count=cp.persisted_count,
                        duplicate_count=cp.duplicate_count,
                        revised_count=cp.revised_count,
                        error_message=cp.error_message,
                        updated_at_utc=cp.updated_at_utc,
                    )
                )
            else:
                rec.status = cp.status.value
                rec.fetched_count = cp.fetched_count
                rec.persisted_count = cp.persisted_count
                rec.duplicate_count = cp.duplicate_count
                rec.revised_count = cp.revised_count
                rec.error_message = cp.error_message
                rec.updated_at_utc = cp.updated_at_utc

    def list_checkpoints(self, job_id: str) -> List[BackfillCheckpointState]:
        with get_db_session() as db:
            rows = (
                db.query(DisclosureBackfillCheckpointRecord)
                .filter(DisclosureBackfillCheckpointRecord.job_id == job_id)
                .order_by(
                    DisclosureBackfillCheckpointRecord.nse_symbol.asc(),
                    DisclosureBackfillCheckpointRecord.window_index.asc(),
                )
                .all()
            )
            return [
                BackfillCheckpointState(
                    checkpoint_id=r.checkpoint_id,
                    job_id=r.job_id,
                    nse_symbol=r.nse_symbol,
                    window_index=r.window_index,
                    window_start=r.window_start,
                    window_end=r.window_end,
                    status=CheckpointStatus(r.status),
                    fetched_count=r.fetched_count,
                    persisted_count=r.persisted_count,
                    duplicate_count=r.duplicate_count,
                    revised_count=r.revised_count,
                    error_message=r.error_message,
                    updated_at_utc=r.updated_at_utc,
                )
                for r in rows
            ]

    def save_quality_audit(self, audit: HistoricalDisclosureQualityAudit) -> None:
        with get_db_session() as db:
            db.add(
                HistoricalDisclosureQualityAuditRecord(
                    audit_id=audit.audit_id,
                    universe_mode=audit.universe_mode.value,
                    start_date=audit.start_date,
                    end_date=audit.end_date,
                    eligibility_status=audit.eligibility_status.value,
                    is_survivorship_bias_free=audit.is_survivorship_bias_free,
                    total_events_audited=audit.total_events_audited,
                    eligible_events_count=audit.eligible_events_count,
                    created_at_utc=audit.created_at_utc,
                    audit_json=audit.model_dump_json(),
                )
            )

    def save_event_study(self, study: EventStudyExperimentResult) -> None:
        with get_db_session() as db:
            db.add(
                EventStudyExperimentRecord(
                    study_id=study.study_id,
                    dataset_id=study.dataset_id,
                    dataset_hash=study.dataset_hash,
                    benchmark=study.benchmark,
                    eligibility_status=study.eligibility_status.value,
                    total_events_analyzed=study.total_events_analyzed,
                    created_at_utc=study.created_at_utc,
                    study_json=study.model_dump_json(),
                )
            )

    def get_event_study(self, study_id: str) -> Optional[EventStudyExperimentResult]:
        with get_db_session() as db:
            rec = db.query(EventStudyExperimentRecord).filter(EventStudyExperimentRecord.study_id == study_id).first()
            return EventStudyExperimentResult.model_validate_json(rec.study_json) if rec else None

    def upsert_policy(self, policy: EventRiskPolicyConfig, created_at_utc: str) -> None:
        with get_db_session() as db:
            rec = db.query(EventRiskPolicyRecord).filter(EventRiskPolicyRecord.policy_id == policy.policy_id).first()
            if rec is None:
                db.add(
                    EventRiskPolicyRecord(
                        policy_id=policy.policy_id,
                        policy_name=policy.policy_name,
                        policy_type=policy.policy_type.value,
                        policy_version=policy.policy_version,
                        config_hash=policy.compute_hash(),
                        policy_json=policy.model_dump_json(),
                        created_at_utc=created_at_utc,
                    )
                )
            else:
                rec.policy_name = policy.policy_name
                rec.config_hash = policy.compute_hash()
                rec.policy_json = policy.model_dump_json()

    def get_policy(self, policy_id: str) -> Optional[EventRiskPolicyConfig]:
        with get_db_session() as db:
            rec = db.query(EventRiskPolicyRecord).filter(EventRiskPolicyRecord.policy_id == policy_id).first()
            return EventRiskPolicyConfig.model_validate_json(rec.policy_json) if rec else None

    def list_policies(self) -> List[EventRiskPolicyConfig]:
        with get_db_session() as db:
            rows = db.query(EventRiskPolicyRecord).order_by(EventRiskPolicyRecord.policy_id.asc()).all()
            return [EventRiskPolicyConfig.model_validate_json(r.policy_json) for r in rows]

    def save_strategy_experiment(
        self,
        res: EventAwareExperimentResult,
        decision_audits: Optional[List[EventPolicyEvaluationDecision]] = None,
    ) -> None:
        with get_db_session() as db:
            existing = (
                db.query(EventAwareStrategyExperimentRecord)
                .filter(EventAwareStrategyExperimentRecord.experiment_id == res.experiment_id)
                .first()
            )
            payload = res.model_dump_json()
            if existing is None:
                db.add(
                    EventAwareStrategyExperimentRecord(
                        experiment_id=res.experiment_id,
                        strategy_id=res.strategy_id,
                        strategy_version_id=res.strategy_version_id,
                        policy_id=res.policy_id,
                        dataset_id=res.dataset_id,
                        dataset_hash=res.dataset_hash,
                        experiment_mode=res.experiment_mode,
                        start_date=res.start_date,
                        end_date=res.end_date,
                        acceptance_status=res.acceptance_status.value,
                        config_hash=res.config_hash,
                        created_at_utc=res.created_at_utc,
                        result_json=payload,
                    )
                )
            else:
                existing.acceptance_status = res.acceptance_status.value
                existing.result_json = payload
            db.flush()

            if decision_audits:
                for dec in decision_audits[:500]:  # Bound row bloat while preserving audit trail
                    db.add(
                        EventDecisionAuditRecord(
                            audit_row_id=f"EDEC_{uuid.uuid4().hex[:10].upper()}",
                            experiment_id=res.experiment_id,
                            symbol=dec.symbol,
                            decision_date=dec.decision_date,
                            decision_timestamp_utc=dec.decision_timestamp_utc,
                            policy_id=dec.policy_id,
                            decision=dec.decision.value,
                            reason=dec.reason,
                            matched_event_ids_json=json.dumps(dec.matched_event_ids),
                        )
                    )

    def get_strategy_experiment(self, experiment_id: str) -> Optional[EventAwareExperimentResult]:
        with get_db_session() as db:
            rec = (
                db.query(EventAwareStrategyExperimentRecord)
                .filter(EventAwareStrategyExperimentRecord.experiment_id == experiment_id)
                .first()
            )
            return EventAwareExperimentResult.model_validate_json(rec.result_json) if rec else None

    def save_forward_collection_run(self, run: ForwardCollectionRunSummary) -> None:
        with get_db_session() as db:
            db.add(
                ForwardDisclosureCollectionRunRecord(
                    collection_id=run.collection_id,
                    trigger_mode=run.trigger_mode,
                    status=run.status,
                    total_sources_polled=run.total_sources_polled,
                    healthy_sources=run.healthy_sources,
                    stale_or_failed_sources=run.stale_or_failed_sources,
                    new_articles=run.new_articles,
                    revised_articles=run.revised_articles,
                    new_events=run.new_events,
                    started_at_utc=run.started_at_utc,
                    completed_at_utc=run.completed_at_utc,
                    summary_json=run.model_dump_json(),
                )
            )

    def list_forward_collection_runs(self, limit: int = 20) -> List[ForwardCollectionRunSummary]:
        with get_db_session() as db:
            rows = (
                db.query(ForwardDisclosureCollectionRunRecord)
                .order_by(ForwardDisclosureCollectionRunRecord.started_at_utc.desc())
                .limit(limit)
                .all()
            )
            return [ForwardCollectionRunSummary.model_validate_json(r.summary_json) for r in rows]

