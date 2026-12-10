"""
SQLite persistence repository for PS-05 Portfolio Monitoring Engine.
Strictly manages ONLY PS-05 monitoring tables (portfolio_snapshots, portfolio_alerts,
portfolio_metrics). Never modifies PS-03 accounting tables or PS-04 market data tables.
"""

import json
import uuid
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional, Tuple

from backend.database.connection import get_db_session
from backend.database.models import (
    PortfolioAlertRecord,
    PortfolioMetricRecord,
    PortfolioSnapshotRecord,
)
from backend.portfolio_monitoring.schemas import (
    AlertCategory,
    AlertSeverity,
    AlertStatus,
    PortfolioAlertModel,
    PortfolioSnapshotModel,
    ReconciliationStatus,
    SnapshotType,
    ValuationStatus,
)
from backend.utils.logger import get_logger

logger = get_logger("portfolio_monitoring_repo")


class PortfolioMonitoringRepository:
    """Transactional persistence adapter for PS-05 snapshots, alerts, and metrics."""

    @staticmethod
    def _row_to_snapshot(row: PortfolioSnapshotRecord) -> PortfolioSnapshotModel:
        try:
            details = json.loads(row.snapshot_json) if row.snapshot_json else {}
        except Exception:
            details = {}
        return PortfolioSnapshotModel(
            snapshot_id=row.snapshot_id,
            dedupe_key=row.dedupe_key,
            account_id=row.account_id,
            snapshot_timestamp=row.snapshot_timestamp,
            snapshot_type=SnapshotType(row.snapshot_type),
            initial_capital=row.initial_capital,
            cash_balance=row.cash_balance,
            available_cash=row.available_cash,
            reserved_cash=row.reserved_cash,
            invested_cost_basis=row.invested_cost_basis,
            market_value=row.market_value,
            total_equity=row.total_equity,
            realized_pnl=row.realized_pnl,
            unrealized_pnl=row.unrealized_pnl,
            total_pnl=row.total_pnl,
            net_return_pct=row.net_return_pct,
            open_positions_count=row.open_positions_count,
            valuation_status=ValuationStatus(row.valuation_status),
            stale_positions_count=row.stale_positions_count,
            missing_positions_count=row.missing_positions_count,
            feed_data_mode=row.feed_data_mode,
            reconciliation_status=ReconciliationStatus(row.reconciliation_status),
            running_peak_equity=row.running_peak_equity,
            drawdown_inr=row.drawdown_inr,
            drawdown_pct=row.drawdown_pct,
            config_hash=row.config_hash,
            created_at=row.created_at,
            details=details,
        )

    @staticmethod
    def _row_to_alert(row: PortfolioAlertRecord) -> PortfolioAlertModel:
        try:
            details = json.loads(row.details_json) if row.details_json else {}
        except Exception:
            details = {}
        return PortfolioAlertModel(
            alert_id=row.alert_id,
            account_id=row.account_id,
            category=AlertCategory(row.category),
            alert_type=row.alert_type,
            severity=AlertSeverity(row.severity),
            status=AlertStatus(row.status),
            deduplication_key=row.deduplication_key,
            symbol=row.symbol,
            metric_name=row.metric_name,
            metric_value=row.metric_value,
            threshold_value=row.threshold_value,
            message=row.message,
            details=details,
            first_triggered_at=row.first_triggered_at,
            last_seen_at=row.last_seen_at,
            cooldown_until=row.cooldown_until,
            acknowledged_at=row.acknowledged_at,
            acknowledged_by=row.acknowledged_by,
            resolved_at=row.resolved_at,
            occurrence_count=row.occurrence_count,
        )

    # ------------------------------------------------------------------
    # SNAPSHOTS (IMMUTABLE)
    # ------------------------------------------------------------------
    def save_snapshot(self, snapshot: PortfolioSnapshotModel) -> Tuple[PortfolioSnapshotModel, bool]:
        """
        Persist an immutable portfolio snapshot.
        If `dedupe_key` is provided and already exists, return the existing row unchanged
        alongside `created=False` (preserving snapshot immutability and cycle idempotency).
        """
        with get_db_session() as db:
            if snapshot.dedupe_key:
                existing = (
                    db.query(PortfolioSnapshotRecord)
                    .filter(PortfolioSnapshotRecord.dedupe_key == snapshot.dedupe_key)
                    .first()
                )
                if existing is not None:
                    return self._row_to_snapshot(existing), False

            existing_id = (
                db.query(PortfolioSnapshotRecord)
                .filter(PortfolioSnapshotRecord.snapshot_id == snapshot.snapshot_id)
                .first()
            )
            if existing_id is not None:
                return self._row_to_snapshot(existing_id), False

            row = PortfolioSnapshotRecord(
                snapshot_id=snapshot.snapshot_id,
                dedupe_key=snapshot.dedupe_key,
                account_id=snapshot.account_id,
                snapshot_timestamp=snapshot.snapshot_timestamp,
                snapshot_type=snapshot.snapshot_type.value,
                initial_capital=snapshot.initial_capital,
                cash_balance=snapshot.cash_balance,
                available_cash=snapshot.available_cash,
                reserved_cash=snapshot.reserved_cash,
                invested_cost_basis=snapshot.invested_cost_basis,
                market_value=snapshot.market_value,
                total_equity=snapshot.total_equity,
                realized_pnl=snapshot.realized_pnl,
                unrealized_pnl=snapshot.unrealized_pnl,
                total_pnl=snapshot.total_pnl,
                net_return_pct=snapshot.net_return_pct,
                open_positions_count=snapshot.open_positions_count,
                valuation_status=snapshot.valuation_status.value,
                stale_positions_count=snapshot.stale_positions_count,
                missing_positions_count=snapshot.missing_positions_count,
                feed_data_mode=snapshot.feed_data_mode,
                reconciliation_status=snapshot.reconciliation_status.value,
                running_peak_equity=snapshot.running_peak_equity,
                drawdown_inr=snapshot.drawdown_inr,
                drawdown_pct=snapshot.drawdown_pct,
                config_hash=snapshot.config_hash,
                snapshot_json=json.dumps(snapshot.details, sort_keys=True, default=str),
                created_at=snapshot.created_at,
            )
            db.add(row)
            db.flush()
            return self._row_to_snapshot(row), True

    def load_snapshots(
        self,
        account_id: str,
        limit: int = 200,
        ascending: bool = False,
        after_timestamp: Optional[str] = None,
        before_timestamp: Optional[str] = None,
    ) -> List[PortfolioSnapshotModel]:
        with get_db_session() as db:
            q = db.query(PortfolioSnapshotRecord).filter(
                PortfolioSnapshotRecord.account_id == account_id
            )
            if after_timestamp:
                q = q.filter(PortfolioSnapshotRecord.snapshot_timestamp >= after_timestamp)
            if before_timestamp:
                q = q.filter(PortfolioSnapshotRecord.snapshot_timestamp <= before_timestamp)
            order_col = (
                PortfolioSnapshotRecord.snapshot_timestamp.asc()
                if ascending
                else PortfolioSnapshotRecord.snapshot_timestamp.desc()
            )
            id_col = (
                PortfolioSnapshotRecord.id.asc()
                if ascending
                else PortfolioSnapshotRecord.id.desc()
            )
            rows = q.order_by(order_col, id_col).limit(limit).all()
            return [self._row_to_snapshot(r) for r in rows]

    def load_latest_snapshot(self, account_id: str) -> Optional[PortfolioSnapshotModel]:
        snaps = self.load_snapshots(account_id=account_id, limit=1, ascending=False)
        return snaps[0] if snaps else None

    # ------------------------------------------------------------------
    # ALERTS (DEDUPLICATED LIFECYCLE)
    # ------------------------------------------------------------------
    def upsert_or_update_alerts(
        self,
        account_id: str,
        candidates: List[Dict[str, Any]],
        evaluated_at: str,
        cooldown_minutes: int,
    ) -> Tuple[List[PortfolioAlertModel], int]:
        """
        Sync candidate active conditions against persisted alerts for `account_id`:
        - Existing ACTIVE/ACKNOWLEDGED alerts whose key is in `candidates` are updated
          in place (`last_seen_at`, `metric_value`, `occurrence_count += 1` only if cooldown passed
          or severity escalated).
        - New keys insert new ACTIVE alert rows.
        - Existing ACTIVE/ACKNOWLEDGED alerts whose key is NO LONGER triggered are marked RESOLVED.
        Returns `(newly_created_alerts, resolved_count)`.
        """
        newly_created: List[PortfolioAlertModel] = []
        resolved_count = 0
        cand_by_key: Dict[str, Dict[str, Any]] = {c["deduplication_key"]: c for c in candidates}

        with get_db_session() as db:
            open_rows = (
                db.query(PortfolioAlertRecord)
                .filter(
                    PortfolioAlertRecord.account_id == account_id,
                    PortfolioAlertRecord.status.in_([AlertStatus.ACTIVE.value, AlertStatus.ACKNOWLEDGED.value]),
                )
                .all()
            )
            open_by_key = {r.deduplication_key: r for r in open_rows}

            # Resolve conditions that cleared cleanly
            for row in open_rows:
                if row.deduplication_key not in cand_by_key:
                    row.status = AlertStatus.RESOLVED.value
                    row.resolved_at = evaluated_at
                    resolved_count += 1

            # Update existing open alerts or create new ones
            try:
                now_dt = datetime.fromisoformat(evaluated_at)
                cooldown_str = (now_dt + timedelta(minutes=cooldown_minutes)).isoformat()
            except Exception:
                now_dt = None
                cooldown_str = None

            sev_rank = {"INFO": 1, "WARNING": 2, "CRITICAL": 3}

            for key, cand in cand_by_key.items():
                existing = open_by_key.get(key)
                if existing is not None:
                    # Cooldown check before incrementing occurrence_count or re-notifying
                    existing.last_seen_at = evaluated_at
                    existing.metric_value = cand.get("metric_value")
                    existing.threshold_value = cand.get("threshold_value")
                    existing.message = cand["message"]
                    if cand.get("details") is not None:
                        existing.details_json = json.dumps(cand["details"], sort_keys=True, default=str)

                    escalated = sev_rank.get(cand["severity"], 0) > sev_rank.get(existing.severity, 0)
                    if escalated:
                        existing.severity = cand["severity"]
                        existing.status = AlertStatus.ACTIVE.value
                        existing.acknowledged_at = None
                        existing.acknowledged_by = None

                    cooldown_expired = True
                    if existing.cooldown_until and now_dt is not None:
                        try:
                            cooldown_expired = now_dt >= datetime.fromisoformat(existing.cooldown_until)
                        except Exception:
                            cooldown_expired = True

                    if escalated or cooldown_expired:
                        existing.occurrence_count += 1
                        existing.cooldown_until = cooldown_str
                else:
                    alert_id = f"ALT_{uuid.uuid4().hex[:12].upper()}"
                    row = PortfolioAlertRecord(
                        alert_id=alert_id,
                        account_id=account_id,
                        category=cand["category"],
                        alert_type=cand["alert_type"],
                        severity=cand["severity"],
                        status=AlertStatus.ACTIVE.value,
                        deduplication_key=key,
                        symbol=cand.get("symbol"),
                        metric_name=cand.get("metric_name"),
                        metric_value=cand.get("metric_value"),
                        threshold_value=cand.get("threshold_value"),
                        message=cand["message"],
                        details_json=json.dumps(cand.get("details") or {}, sort_keys=True, default=str),
                        first_triggered_at=evaluated_at,
                        last_seen_at=evaluated_at,
                        cooldown_until=cooldown_str,
                        occurrence_count=1,
                    )
                    db.add(row)
                    db.flush()
                    newly_created.append(self._row_to_alert(row))

        return newly_created, resolved_count

    def load_alerts(
        self,
        account_id: str,
        status: Optional[str] = None,
        severity: Optional[str] = None,
        limit: int = 100,
    ) -> List[PortfolioAlertModel]:
        with get_db_session() as db:
            q = db.query(PortfolioAlertRecord).filter(
                PortfolioAlertRecord.account_id == account_id
            )
            if status:
                q = q.filter(PortfolioAlertRecord.status == status)
            if severity:
                q = q.filter(PortfolioAlertRecord.severity == severity)
            rows = (
                q.order_by(
                    PortfolioAlertRecord.first_triggered_at.desc(),
                    PortfolioAlertRecord.id.desc(),
                )
                .limit(limit)
                .all()
            )
            return [self._row_to_alert(r) for r in rows]

    def acknowledge_alert(
        self,
        alert_id: str,
        acknowledged_by: str = "cli_user",
        acknowledged_at: Optional[str] = None,
    ) -> Optional[PortfolioAlertModel]:
        ts = acknowledged_at or datetime.now().astimezone().isoformat()
        with get_db_session() as db:
            row = (
                db.query(PortfolioAlertRecord)
                .filter(PortfolioAlertRecord.alert_id == alert_id)
                .first()
            )
            if row is None:
                return None
            if row.status == AlertStatus.RESOLVED.value:
                return self._row_to_alert(row)
            row.status = AlertStatus.ACKNOWLEDGED.value
            row.acknowledged_at = ts
            row.acknowledged_by = acknowledged_by
            db.flush()
            return self._row_to_alert(row)

    def resolve_alert(
        self,
        alert_id: str,
        resolved_at: Optional[str] = None,
    ) -> Optional[PortfolioAlertModel]:
        ts = resolved_at or datetime.now().astimezone().isoformat()
        with get_db_session() as db:
            row = (
                db.query(PortfolioAlertRecord)
                .filter(PortfolioAlertRecord.alert_id == alert_id)
                .first()
            )
            if row is None:
                return None
            row.status = AlertStatus.RESOLVED.value
            row.resolved_at = ts
            db.flush()
            return self._row_to_alert(row)

    # ------------------------------------------------------------------
    # METRICS
    # ------------------------------------------------------------------
    def save_metrics_batch(self, metrics: List[Dict[str, Any]]) -> int:
        if not metrics:
            return 0
        with get_db_session() as db:
            for item in metrics:
                row = PortfolioMetricRecord(
                    metric_id=item.get("metric_id") or f"MET_{uuid.uuid4().hex[:12].upper()}",
                    account_id=item["account_id"],
                    snapshot_id=item.get("snapshot_id"),
                    metric_date=item["metric_date"],
                    metric_timestamp=item["metric_timestamp"],
                    metric_category=item["metric_category"],
                    metric_name=item["metric_name"],
                    metric_value=item.get("metric_value"),
                    metric_unit=item.get("metric_unit", "count"),
                    metadata_json=json.dumps(item.get("metadata") or {}, sort_keys=True, default=str),
                )
                db.add(row)
            db.flush()
            return len(metrics)

    def load_metrics(
        self,
        account_id: str,
        metric_name: Optional[str] = None,
        limit: int = 200,
    ) -> List[Dict[str, Any]]:
        with get_db_session() as db:
            q = db.query(PortfolioMetricRecord).filter(
                PortfolioMetricRecord.account_id == account_id
            )
            if metric_name:
                q = q.filter(PortfolioMetricRecord.metric_name == metric_name)
            rows = (
                q.order_by(
                    PortfolioMetricRecord.metric_timestamp.desc(),
                    PortfolioMetricRecord.id.desc(),
                )
                .limit(limit)
                .all()
            )
            return [
                {
                    "metric_id": r.metric_id,
                    "account_id": r.account_id,
                    "snapshot_id": r.snapshot_id,
                    "metric_date": r.metric_date,
                    "metric_timestamp": r.metric_timestamp,
                    "metric_category": r.metric_category,
                    "metric_name": r.metric_name,
                    "metric_value": r.metric_value,
                    "metric_unit": r.metric_unit,
                    "metadata": json.loads(r.metadata_json) if r.metadata_json else {},
                }
                for r in rows
            ]

