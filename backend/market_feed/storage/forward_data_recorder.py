"""
Forward Market Observation Recorder, Gap/Incident Persistence, Parquet Archiver,
and Feed Restart-Recovery Storage for PS-04.
"""

import hashlib
import json
from datetime import datetime, timedelta
from pathlib import Path
from typing import Dict, List, Optional, Any
import pandas as pd
from sqlalchemy import desc

from backend.config.settings import settings
from backend.database.connection import get_db_session
from backend.database.models import (
    ForwardMarketObservationRecord,
    FeedSessionRecord,
    ProviderHealthRecord,
    FeedIncidentRecord,
    DataGapRecord,
    FeedQualitySnapshotRecord,
    ForwardValidationRecord,
)
from backend.market_feed.config.feed_config import FEED_ENGINE_VERSION
from backend.market_feed.schemas.quote_schema import (
    ForwardValidationSummary,
    NormalizedQuote,
    PollCycleSummary,
    ProviderHealthSnapshot,
)
from backend.utils.helpers import MARKET_TZ, atomic_write, get_current_ist_time
from backend.utils.logger import get_logger

logger = get_logger("forward_data_recorder")


class ForwardDataRecorder:
    """Transactional SQLite + Parquet persistence layer for PS-04."""

    def __init__(self, feed_dir: Optional[Path] = None):
        self.feed_dir = feed_dir or settings.market_feed_dir
        self.feed_dir.mkdir(parents=True, exist_ok=True)

    @staticmethod
    def build_dedupe_key(q: NormalizedQuote) -> str:
        raw = f"{q.canonical_symbol}|{q.provider}|{q.event_timestamp}|{q.last_price}"
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:32]

    def record_observations_batch(
        self,
        quotes: List[NormalizedQuote],
        session_id: Optional[str] = None,
        deduplicate: bool = True,
        write_parquet: bool = True,
    ) -> tuple[int, int]:
        """
        Atomically persist a batch of validated NormalizedQuotes.
        Returns (inserted_count, duplicates_skipped).
        """
        if not quotes:
            return 0, 0

        inserted = 0
        skipped = 0
        accepted_rows: List[NormalizedQuote] = []

        with get_db_session() as session:
            for q in quotes:
                d_key = self.build_dedupe_key(q) if deduplicate else q.observation_id
                if deduplicate:
                    exists = session.query(ForwardMarketObservationRecord).filter_by(dedupe_key=d_key).first()
                    if exists is not None:
                        skipped += 1
                        continue

                rec = ForwardMarketObservationRecord(
                    observation_id=q.observation_id,
                    dedupe_key=d_key,
                    session_id=session_id,
                    symbol=q.symbol,
                    canonical_symbol=q.canonical_symbol,
                    exchange=q.exchange,
                    event_timestamp=q.event_timestamp,
                    provider_timestamp=q.provider_timestamp,
                    received_timestamp=q.received_timestamp,
                    processed_timestamp=q.processed_timestamp,
                    provider=q.provider,
                    data_mode=q.data_mode.value,
                    last_price=q.last_price,
                    open_price=q.open,
                    high_price=q.high,
                    low_price=q.low,
                    previous_close=q.previous_close,
                    traded_volume=q.traded_volume,
                    cumulative_volume=q.cumulative_volume,
                    bid_price=q.bid_price,
                    ask_price=q.ask_price,
                    quality_status=q.quality_status.value,
                    freshness_seconds=q.freshness_seconds,
                    is_stale=q.is_stale,
                    configuration_version=FEED_ENGINE_VERSION,
                    observation_json=q.model_dump_json(),
                )
                session.add(rec)
                accepted_rows.append(q)
                inserted += 1

        if write_parquet and accepted_rows:
            self._append_to_daily_parquet(accepted_rows)

        return inserted, skipped

    def _append_to_daily_parquet(self, quotes: List[NormalizedQuote]) -> None:
        date_tag = quotes[0].processed_timestamp[:10].replace("-", "")
        pq_path = self.feed_dir / f"forward_observations_{date_tag}.parquet"
        flat_rows = []
        for q in quotes:
            d = q.model_dump(mode="json")
            d["metadata"] = json.dumps(d.get("metadata") or {}, default=str)
            d["validation_issues"] = json.dumps(d.get("validation_issues") or [], default=str)
            d["anomaly_flags"] = json.dumps(d.get("anomaly_flags") or [], default=str)
            flat_rows.append(d)
        new_df = pd.DataFrame(flat_rows)
        if pq_path.exists():
            try:
                old_df = pd.read_parquet(pq_path)
                comb = pd.concat([old_df, new_df], ignore_index=True)
                comb = comb.drop_duplicates(subset=["observation_id"])
            except Exception:
                comb = new_df
        else:
            comb = new_df
        atomic_write(pq_path, lambda tmp: comb.to_parquet(tmp, index=False, engine="pyarrow"))

    def load_observations(
        self,
        symbol: Optional[str] = None,
        after_timestamp: Optional[str] = None,
        limit: int = 500,
    ) -> List[NormalizedQuote]:
        with get_db_session() as session:
            q = session.query(ForwardMarketObservationRecord)
            if symbol:
                q = q.filter(
                    (ForwardMarketObservationRecord.symbol == symbol)
                    | (ForwardMarketObservationRecord.canonical_symbol == symbol)
                )
            if after_timestamp:
                q = q.filter(ForwardMarketObservationRecord.event_timestamp > after_timestamp)
            rows = q.order_by(ForwardMarketObservationRecord.event_timestamp).limit(limit).all()
            return [NormalizedQuote.model_validate_json(r.observation_json) for r in rows]

    def save_feed_session(self, sess_dict: Dict[str, Any]) -> None:
        with get_db_session() as session:
            row = session.query(FeedSessionRecord).filter_by(session_id=sess_dict["session_id"]).first()
            if row is None:
                row = FeedSessionRecord(
                    session_id=sess_dict["session_id"],
                    universe=sess_dict["universe"],
                    polling_mode=sess_dict["polling_mode"],
                    primary_provider=sess_dict["primary_provider"],
                    status=sess_dict["status"],
                    started_at=sess_dict["started_at"],
                    config_json=json.dumps(sess_dict.get("config", {}), default=str),
                )
                session.add(row)
            row.status = sess_dict["status"]
            row.ended_at = sess_dict.get("ended_at")
            row.last_poll_at = sess_dict.get("last_poll_at")
            row.total_polls = int(sess_dict.get("total_polls", 0))
            row.total_observations_recorded = int(sess_dict.get("total_observations_recorded", 0))

    def load_latest_session(self) -> Optional[Dict[str, Any]]:
        with get_db_session() as session:
            row = session.query(FeedSessionRecord).order_by(desc(FeedSessionRecord.id)).first()
            if not row:
                return None
            return {
                "session_id": row.session_id,
                "universe": row.universe,
                "polling_mode": row.polling_mode,
                "primary_provider": row.primary_provider,
                "status": row.status,
                "started_at": row.started_at,
                "ended_at": row.ended_at,
                "last_poll_at": row.last_poll_at,
                "total_polls": row.total_polls,
                "total_observations_recorded": row.total_observations_recorded,
            }

    def save_provider_health(self, snap: ProviderHealthSnapshot, checked_at: str) -> None:
        import uuid
        with get_db_session() as session:
            session.add(
                ProviderHealthRecord(
                    health_id=f"PHLT_{snap.provider_name}_{uuid.uuid4().hex[:8].upper()}",
                    provider_name=snap.provider_name,
                    data_mode=snap.data_mode.value,
                    connected=snap.connected,
                    circuit_state=snap.circuit_state,
                    avg_latency_ms=snap.avg_latency_ms,
                    error_count=snap.error_count,
                    timeout_count=snap.timeout_count,
                    rate_limit_count=snap.rate_limit_count,
                    checked_at=checked_at,
                    health_json=snap.model_dump_json(),
                )
            )

    def save_incident(
        self,
        incident_type: str,
        severity: str,
        message: str,
        provider: Optional[str] = None,
        symbol: Optional[str] = None,
        session_id: Optional[str] = None,
        details: Optional[Dict[str, Any]] = None,
        as_of: Optional[datetime] = None,
    ) -> str:
        import uuid
        ts = (as_of or get_current_ist_time()).isoformat()
        inc_id = f"FINC_{uuid.uuid4().hex[:10].upper()}"
        with get_db_session() as session:
            session.add(
                FeedIncidentRecord(
                    incident_id=inc_id,
                    session_id=session_id,
                    incident_type=incident_type,
                    provider=provider,
                    symbol=symbol,
                    severity=severity,
                    occurred_at=ts,
                    message=message,
                    details_json=json.dumps(details or {}, default=str),
                )
            )
        return inc_id

    def save_gaps_batch(
        self,
        missing_symbols: List[str],
        expected_date: str,
        provider: Optional[str],
        gap_reason: str = "MISSING_QUOTE_IN_POLL",
        session_id: Optional[str] = None,
        as_of: Optional[datetime] = None,
    ) -> None:
        if not missing_symbols:
            return
        import uuid
        ts = (as_of or get_current_ist_time()).isoformat()
        with get_db_session() as session:
            for sym in missing_symbols:
                session.add(
                    DataGapRecord(
                        gap_id=f"FGAP_{uuid.uuid4().hex[:10].upper()}",
                        session_id=session_id,
                        symbol=sym,
                        expected_date=expected_date,
                        gap_reason=gap_reason,
                        provider=provider,
                        detected_at=ts,
                    )
                )

    def save_quality_snapshot(self, summary: PollCycleSummary) -> None:
        with get_db_session() as session:
            session.add(
                FeedQualitySnapshotRecord(
                    snapshot_id=summary.snapshot_id,
                    session_id=summary.session_id,
                    provider=summary.provider,
                    data_mode=summary.data_mode.value,
                    expected_count=summary.expected_count,
                    received_count=summary.received_count,
                    valid_count=summary.valid_count,
                    warning_count=summary.warning_count,
                    stale_count=summary.stale_count,
                    invalid_count=summary.invalid_count,
                    missing_count=summary.missing_count,
                    completion_pct=summary.completion_pct,
                    captured_at=summary.captured_at,
                    summary_json=summary.model_dump_json(),
                )
            )

    def load_quality_snapshots(self, limit: int = 50) -> List[PollCycleSummary]:
        with get_db_session() as session:
            rows = session.query(FeedQualitySnapshotRecord).order_by(desc(FeedQualitySnapshotRecord.id)).limit(limit).all()
            return [PollCycleSummary.model_validate_json(r.summary_json) for r in rows]

    def load_gaps(self, limit: int = 100) -> List[Dict[str, Any]]:
        with get_db_session() as session:
            rows = session.query(DataGapRecord).order_by(desc(DataGapRecord.id)).limit(limit).all()
            return [
                {
                    "gap_id": r.gap_id,
                    "symbol": r.symbol,
                    "expected_date": r.expected_date,
                    "gap_reason": r.gap_reason,
                    "provider": r.provider,
                    "detected_at": r.detected_at,
                }
                for r in rows
            ]

    def load_incidents(self, limit: int = 50) -> List[Dict[str, Any]]:
        with get_db_session() as session:
            rows = session.query(FeedIncidentRecord).order_by(desc(FeedIncidentRecord.id)).limit(limit).all()
            return [
                {
                    "incident_id": r.incident_id,
                    "incident_type": r.incident_type,
                    "provider": r.provider,
                    "symbol": r.symbol,
                    "severity": r.severity,
                    "occurred_at": r.occurred_at,
                    "message": r.message,
                }
                for r in rows
            ]

    def save_forward_validation(self, val: ForwardValidationSummary) -> None:
        now_iso = get_current_ist_time().isoformat()
        with get_db_session() as session:
            row = session.query(ForwardValidationRecord).filter_by(signal_id=val.signal_id).first()
            if row is None:
                row = ForwardValidationRecord(
                    validation_id=val.validation_id,
                    signal_id=val.signal_id,
                    account_id=val.account_id,
                    evaluation_date=val.evaluation_date,
                    signal_timestamp=val.signal_timestamp,
                    strategy_id=val.strategy_id,
                    symbol=val.symbol,
                    risk_decision=val.risk_decision,
                    reference_price=val.reference_price,
                    stop_loss=val.stop_loss,
                    target_price=val.target_price,
                    market_regime=val.market_regime,
                    data_source=val.data_source,
                    data_quality=val.data_quality,
                    record_json=val.model_dump_json(),
                    updated_at=now_iso,
                )
                session.add(row)
            row.outcome_status = val.outcome_status
            row.horizon_sessions = val.horizon_sessions
            row.observations_collected = val.observations_collected
            row.forward_return_pct = val.forward_return_pct
            row.mfe_pct = val.mfe_pct
            row.mae_pct = val.mae_pct
            row.stop_breached = val.stop_breached
            row.target_reached = val.target_reached
            row.record_json = val.model_dump_json()
            row.updated_at = now_iso

    def load_forward_validations(self, limit: int = 200) -> List[ForwardValidationSummary]:
        with get_db_session() as session:
            rows = session.query(ForwardValidationRecord).order_by(desc(ForwardValidationRecord.id)).limit(limit).all()
            return [ForwardValidationSummary.model_validate_json(r.record_json) for r in rows]

    def purge_observations_older_than(self, retention_days: int, as_of: Optional[datetime] = None) -> int:
        cutoff = ((as_of or get_current_ist_time()) - timedelta(days=retention_days)).isoformat()
        with get_db_session() as session:
            deleted = (
                session.query(ForwardMarketObservationRecord)
                .filter(ForwardMarketObservationRecord.event_timestamp < cutoff)
                .delete(synchronize_session=False)
            )
            return int(deleted)

