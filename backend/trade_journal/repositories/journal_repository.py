"""
Transactional SQLite Persistence Repository for PS-06 Trade Journal Engine.
Strictly reads/writes ONLY PS-06 journal/event/annotation/analytics tables.
Supports bounded SQL-filtered pagination, idempotent event ingestion via dedupe_key,
and versioned manual annotations without modifying historical source records.
"""

import json
import uuid
from typing import Any, Dict, List, Optional

from backend.database.connection import get_db_session
from backend.database.models import (
    TradeAnalyticsRecord,
    TradeAnnotationRecord,
    TradeJournalRecord,
    TradeLifecycleEventRecord,
)
from backend.trade_journal.enums import TradeEventType
from backend.trade_journal.schemas import (
    TradeAnnotation,
    TradeAnnotationCreate,
    TradeFilter,
    TradeJournalEntry,
    TradeLifecycleEvent,
)
from backend.utils.helpers import get_current_ist_time


class TradeJournalRepository:
    """SQLite repository for PS-06 projections, append-only events, annotations, and analytics."""

    def upsert_journal_entries(self, entries: List[TradeJournalEntry]) -> int:
        if not entries:
            return 0
        with get_db_session() as db:
            trade_ids = [e.trade_id for e in entries]
            existing_rows = {
                r.trade_id: r
                for r in db.query(TradeJournalRecord)
                .filter(TradeJournalRecord.trade_id.in_(trade_ids))
                .all()
            }
            for e in entries:
                row = existing_rows.get(e.trade_id)
                if row is None:
                    row = TradeJournalRecord(
                        trade_id=e.trade_id,
                        account_id=e.account_id,
                        symbol=e.symbol,
                        created_at=e.created_at,
                        updated_at=e.updated_at,
                        trade_status=e.trade_status.value,
                        source_order_ids_json="[]",
                        source_fill_ids_json="[]",
                        journal_json="{}",
                    )
                    db.add(row)

                row.instrument_id = e.instrument_id
                row.direction = e.direction
                row.trade_status = e.trade_status.value
                row.is_executed = e.is_executed
                row.has_open_position = e.has_open_position
                row.strategy_id = e.attribution.strategy_id
                row.strategy_name = e.attribution.strategy_name
                row.strategy_version = e.attribution.strategy_version
                row.signal_id = e.attribution.signal_id
                row.trade_plan_id = e.attribution.trade_plan_id
                row.risk_approval_id = e.attribution.risk_approval_id
                row.position_id = e.position_id
                row.market_regime = e.attribution.market_regime
                row.sector = e.sector
                row.attribution_status = e.attribution.attribution_status.value
                row.data_quality_status = e.data_quality_status

                row.planned_entry = e.original_plan.planned_entry
                row.planned_stop = e.original_plan.planned_stop
                row.planned_target = e.original_plan.planned_target
                row.planned_quantity = e.original_plan.planned_quantity
                row.planned_max_risk = e.original_plan.planned_max_risk
                row.planned_reward = e.original_plan.planned_reward
                row.planned_rr_ratio = e.original_plan.planned_rr_ratio

                row.actual_average_entry = e.execution.avg_entry_price
                row.actual_average_exit = e.execution.avg_exit_price
                row.initial_quantity = e.total_entered_quantity
                row.total_entered_quantity = e.total_entered_quantity
                row.closed_quantity = e.closed_quantity
                row.remaining_quantity = e.remaining_quantity
                row.orders_count = e.execution.orders_count
                row.fills_count = e.execution.fills_count
                row.entry_timestamp = e.entry_timestamp
                row.exit_timestamp = e.exit_timestamp
                row.holding_duration_seconds = e.holding_duration_seconds

                row.gross_realized_pnl = e.pnl.gross_realized_pnl
                row.net_realized_pnl = e.pnl.net_realized_pnl
                row.unrealized_pnl = e.pnl.unrealized_pnl
                row.entry_costs = e.pnl.entry_costs
                row.exit_costs = e.pnl.exit_costs
                row.total_costs = e.pnl.total_costs
                row.total_slippage_cost = e.pnl.total_slippage_cost
                row.avg_entry_slippage_bps = e.execution.avg_entry_slippage_bps
                row.avg_exit_slippage_bps = e.execution.avg_exit_slippage_bps
                row.realized_r_multiple = e.risk_reward.realized_r_multiple
                row.quality_classification = e.quality.classification.value
                row.reconciliation_status = e.reconciliation_status.value
                row.source_order_ids_json = json.dumps(e.source_order_ids)
                row.source_fill_ids_json = json.dumps(e.source_fill_ids)
                row.journal_json = e.model_dump_json()
                row.updated_at = e.updated_at

            db.flush()
            return len(entries)

    def insert_events_idempotent(self, events: List[TradeLifecycleEvent]) -> int:
        """Append-only batch insert skipping any already-ingested `dedupe_key`."""
        if not events:
            return 0
        keys = [ev.dedupe_key for ev in events]
        inserted = 0
        with get_db_session() as db:
            existing_keys = {
                r[0]
                for r in db.query(TradeLifecycleEventRecord.dedupe_key)
                .filter(TradeLifecycleEventRecord.dedupe_key.in_(keys))
                .all()
            }
            for ev in events:
                if ev.dedupe_key in existing_keys:
                    continue
                existing_keys.add(ev.dedupe_key)
                db.add(
                    TradeLifecycleEventRecord(
                        event_id=ev.event_id,
                        dedupe_key=ev.dedupe_key,
                        trade_id=ev.trade_id,
                        account_id=ev.account_id,
                        event_type=ev.event_type.value,
                        event_timestamp=ev.event_timestamp,
                        recorded_timestamp=ev.recorded_timestamp,
                        source_system=ev.source_system,
                        source_record_id=ev.source_record_id,
                        symbol=ev.symbol,
                        quantity=ev.quantity,
                        price=ev.price,
                        status=ev.status,
                        metadata_json=json.dumps(ev.metadata, sort_keys=True, default=str),
                    )
                )
                inserted += 1
            db.flush()
        return inserted

    def get_trade(self, account_id: str, trade_id: str) -> Optional[TradeJournalEntry]:
        with get_db_session() as db:
            row = (
                db.query(TradeJournalRecord)
                .filter(
                    TradeJournalRecord.account_id == account_id,
                    TradeJournalRecord.trade_id == trade_id,
                )
                .first()
            )
            return TradeJournalEntry.model_validate_json(row.journal_json) if row else None

    def query_trades(self, account_id: str, flt: Optional[TradeFilter] = None) -> List[TradeJournalEntry]:
        f = flt or TradeFilter()
        with get_db_session() as db:
            q = db.query(TradeJournalRecord).filter(TradeJournalRecord.account_id == account_id)

            if f.symbol:
                q = q.filter(TradeJournalRecord.symbol == f.symbol)
            if f.strategy_id:
                q = q.filter(TradeJournalRecord.strategy_id == f.strategy_id)
            if f.strategy_version:
                q = q.filter(TradeJournalRecord.strategy_version == f.strategy_version)
            if f.trade_status:
                q = q.filter(TradeJournalRecord.trade_status == f.trade_status.value)
            if f.direction:
                q = q.filter(TradeJournalRecord.direction == f.direction)
            if f.from_date:
                q = q.filter(TradeJournalRecord.entry_timestamp >= f.from_date)
            if f.to_date:
                q = q.filter(TradeJournalRecord.entry_timestamp <= f"{f.to_date}T23:59:59+05:30")
            if f.open_only:
                q = q.filter(TradeJournalRecord.has_open_position.is_(True))
            if f.closed_only:
                q = q.filter(TradeJournalRecord.trade_status == "CLOSED")
            if f.winning_only:
                q = q.filter(TradeJournalRecord.trade_status == "CLOSED", TradeJournalRecord.net_realized_pnl > 0.01)
            if f.losing_only:
                q = q.filter(TradeJournalRecord.trade_status == "CLOSED", TradeJournalRecord.net_realized_pnl < -0.01)
            if f.market_regime:
                q = q.filter(TradeJournalRecord.market_regime == f.market_regime)
            if f.sector:
                q = q.filter(TradeJournalRecord.sector == f.sector)
            if f.min_r_multiple is not None:
                q = q.filter(TradeJournalRecord.realized_r_multiple >= f.min_r_multiple)
            if f.max_r_multiple is not None:
                q = q.filter(TradeJournalRecord.realized_r_multiple <= f.max_r_multiple)
            if f.min_pnl is not None:
                q = q.filter(TradeJournalRecord.net_realized_pnl >= f.min_pnl)
            if f.max_pnl is not None:
                q = q.filter(TradeJournalRecord.net_realized_pnl <= f.max_pnl)
            if f.quality_classification:
                q = q.filter(TradeJournalRecord.quality_classification == f.quality_classification.value)
            if f.attribution_status:
                q = q.filter(TradeJournalRecord.attribution_status == f.attribution_status.value)

            order_col = (
                TradeJournalRecord.entry_timestamp.desc()
                if f.sort_desc
                else TradeJournalRecord.entry_timestamp.asc()
            )
            id_col = TradeJournalRecord.id.desc() if f.sort_desc else TradeJournalRecord.id.asc()
            rows = q.order_by(order_col, id_col).offset(f.offset).limit(f.limit).all()

            results = [TradeJournalEntry.model_validate_json(r.journal_json) for r in rows]
            if f.order_type:
                ot_upper = f.order_type.upper()
                results = [
                    res for res in results
                    if any(o.order_type.upper() == ot_upper for o in res.execution.orders)
                ]
            return results

    def load_events(self, account_id: str, trade_id: Optional[str] = None, limit: int = 1000) -> List[TradeLifecycleEvent]:
        with get_db_session() as db:
            q = db.query(TradeLifecycleEventRecord).filter(TradeLifecycleEventRecord.account_id == account_id)
            if trade_id:
                q = q.filter(TradeLifecycleEventRecord.trade_id == trade_id)
            rows = (
                q.order_by(TradeLifecycleEventRecord.event_timestamp.asc(), TradeLifecycleEventRecord.id.asc())
                .limit(limit)
                .all()
            )
            return [
                TradeLifecycleEvent(
                    event_id=r.event_id,
                    dedupe_key=r.dedupe_key,
                    trade_id=r.trade_id,
                    account_id=r.account_id,
                    event_type=TradeEventType(r.event_type),
                    event_timestamp=r.event_timestamp,
                    recorded_timestamp=r.recorded_timestamp,
                    source_system=r.source_system,
                    source_record_id=r.source_record_id,
                    symbol=r.symbol,
                    quantity=r.quantity,
                    price=r.price,
                    status=r.status,
                    metadata=json.loads(r.metadata_json) if r.metadata_json else {},
                )
                for r in rows
            ]

    def add_annotation(self, account_id: str, trade_id: str, payload: TradeAnnotationCreate) -> TradeAnnotation:
        now_iso = get_current_ist_time().isoformat()
        with get_db_session() as db:
            trade_row = (
                db.query(TradeJournalRecord)
                .filter(TradeJournalRecord.account_id == account_id, TradeJournalRecord.trade_id == trade_id)
                .first()
            )
            if trade_row is None:
                raise ValueError(f"Trade '{trade_id}' not found in account '{account_id}'.")

            max_rev = (
                db.query(TradeAnnotationRecord)
                .filter(TradeAnnotationRecord.account_id == account_id, TradeAnnotationRecord.trade_id == trade_id)
                .count()
            )
            ann_id = f"TANN_{uuid.uuid4().hex[:12].upper()}"
            rev = max_rev + 1
            db.add(
                TradeAnnotationRecord(
                    annotation_id=ann_id,
                    trade_id=trade_id,
                    account_id=account_id,
                    revision=rev,
                    trade_thesis=payload.trade_thesis,
                    entry_rationale=payload.entry_rationale,
                    exit_rationale=payload.exit_rationale,
                    lessons_learned=payload.lessons_learned,
                    review_notes=payload.review_notes,
                    tags_json=json.dumps(payload.tags),
                    author=payload.author,
                    created_at=now_iso,
                )
            )
            db.flush()
            return TradeAnnotation(
                annotation_id=ann_id,
                trade_id=trade_id,
                account_id=account_id,
                revision=rev,
                trade_thesis=payload.trade_thesis,
                entry_rationale=payload.entry_rationale,
                exit_rationale=payload.exit_rationale,
                lessons_learned=payload.lessons_learned,
                review_notes=payload.review_notes,
                tags=payload.tags,
                author=payload.author,
                created_at=now_iso,
            )

    def get_annotations(self, account_id: str, trade_id: str) -> List[TradeAnnotation]:
        with get_db_session() as db:
            rows = (
                db.query(TradeAnnotationRecord)
                .filter(TradeAnnotationRecord.account_id == account_id, TradeAnnotationRecord.trade_id == trade_id)
                .order_by(TradeAnnotationRecord.revision.asc())
                .all()
            )
            return [
                TradeAnnotation(
                    annotation_id=r.annotation_id,
                    trade_id=r.trade_id,
                    account_id=r.account_id,
                    revision=r.revision,
                    trade_thesis=r.trade_thesis,
                    entry_rationale=r.entry_rationale,
                    exit_rationale=r.exit_rationale,
                    lessons_learned=r.lessons_learned,
                    review_notes=r.review_notes,
                    tags=json.loads(r.tags_json) if r.tags_json else [],
                    author=r.author,
                    created_at=r.created_at,
                )
                for r in rows
            ]

    def save_analytics_snapshot(self, account_id: str, scope: str, config_hash: str, payload: Dict[str, Any]) -> str:
        aid = f"TANL_{uuid.uuid4().hex[:12].upper()}"
        now_iso = get_current_ist_time().isoformat()
        with get_db_session() as db:
            db.add(
                TradeAnalyticsRecord(
                    analytics_id=aid,
                    account_id=account_id,
                    scope=scope,
                    config_hash=config_hash,
                    computed_at=now_iso,
                    analytics_json=json.dumps(payload, sort_keys=True, default=str),
                )
            )
            db.flush()
        return aid

