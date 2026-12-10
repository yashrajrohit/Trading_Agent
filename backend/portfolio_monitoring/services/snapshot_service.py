"""
Snapshot Manager Service for PS-05 Portfolio Monitoring Engine.
Builds and persists immutable point-in-time monitoring snapshots and derived metrics,
and computes deterministic snapshot-to-snapshot comparison deltas.
"""

import uuid
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

from backend.portfolio_monitoring.config import PortfolioMonitoringConfig
from backend.portfolio_monitoring.repositories.monitoring_repository import PortfolioMonitoringRepository
from backend.portfolio_monitoring.schemas import (
    ConcentrationReport,
    DrawdownStatus,
    ExposureSummary,
    MonitoredPosition,
    PnLSummary,
    PortfolioSnapshotModel,
    PortfolioStateView,
    PortfolioValuationSummary,
    ReconciliationStatus,
    RiskUtilizationReport,
    SnapshotType,
)
from backend.utils.helpers import MARKET_TZ, get_current_ist_time


class SnapshotService:
    """Creates, deduplicates, retrieves, and compares immutable portfolio monitoring snapshots."""

    def __init__(
        self,
        config: Optional[PortfolioMonitoringConfig] = None,
        repository: Optional[PortfolioMonitoringRepository] = None,
    ):
        self.config = config or PortfolioMonitoringConfig()
        self.repository = repository or PortfolioMonitoringRepository()

    def _build_dedupe_key(
        self,
        account_id: str,
        snapshot_type: SnapshotType,
        ts_dt: datetime,
        config_hash: str,
    ) -> Optional[str]:
        if snapshot_type == SnapshotType.MANUAL:
            return None
        bucket = max(1, int(self.config.snapshots.cycle_dedupe_bucket_seconds))
        epoch_bucket = int(ts_dt.timestamp()) // bucket
        return f"{account_id}:{snapshot_type.value}:{epoch_bucket}:{config_hash}"

    def create_and_persist_snapshot(
        self,
        state: PortfolioStateView,
        positions: List[MonitoredPosition],
        valuation: PortfolioValuationSummary,
        pnl: PnLSummary,
        exposure: ExposureSummary,
        concentration: ConcentrationReport,
        drawdown: DrawdownStatus,
        risk_utilization: RiskUtilizationReport,
        reconciliation_status: ReconciliationStatus,
        snapshot_type: SnapshotType = SnapshotType.MONITORING_CYCLE,
        as_of: Optional[datetime] = None,
        dedupe_override: Optional[str] = None,
    ) -> Tuple[PortfolioSnapshotModel, bool]:
        eval_dt = (as_of or get_current_ist_time()).astimezone(MARKET_TZ)
        now_iso = eval_dt.isoformat()
        cfg_hash = self.config.compute_hash()
        dedupe_key = (
            dedupe_override
            if dedupe_override is not None
            else self._build_dedupe_key(state.account_id, snapshot_type, eval_dt, cfg_hash)
        )

        snap_id = f"PSNAP_{uuid.uuid4().hex[:12].upper()}"
        details = {
            "account_name": state.account_name,
            "execution_mode": state.execution_mode,
            "kill_switch_state": state.kill_switch_state,
            "open_orders_count": state.open_orders_count,
            "positions": [p.model_dump(mode="json") for p in positions],
            "sector_exposure": [s.model_dump(mode="json") for s in exposure.sectors],
            "strategy_exposure": [st.model_dump(mode="json") for st in exposure.strategies],
            "hhi_invested": concentration.hhi_invested,
            "overall_risk_level": risk_utilization.overall_risk_level.value,
            "valuation_notes": valuation.status_notes,
        }

        snap = PortfolioSnapshotModel(
            snapshot_id=snap_id,
            dedupe_key=dedupe_key,
            account_id=state.account_id,
            snapshot_timestamp=valuation.as_of or now_iso,
            snapshot_type=snapshot_type,
            initial_capital=state.initial_capital,
            cash_balance=valuation.cash_balance,
            available_cash=valuation.available_cash,
            reserved_cash=valuation.reserved_cash,
            invested_cost_basis=valuation.invested_cost_basis,
            market_value=valuation.total_market_value,
            total_equity=valuation.total_equity,
            realized_pnl=pnl.realized_pnl,
            unrealized_pnl=pnl.unrealized_pnl,
            total_pnl=pnl.total_pnl,
            net_return_pct=pnl.net_return_pct,
            open_positions_count=len(positions),
            valuation_status=valuation.valuation_status,
            stale_positions_count=valuation.stale_positions_count,
            missing_positions_count=valuation.unpriced_positions_count,
            feed_data_mode=valuation.feed_data_mode,
            reconciliation_status=reconciliation_status,
            running_peak_equity=drawdown.running_peak_equity,
            drawdown_inr=drawdown.current_drawdown_inr,
            drawdown_pct=drawdown.current_drawdown_pct,
            config_hash=cfg_hash,
            created_at=now_iso,
            details=details,
        )

        persisted, created = self.repository.save_snapshot(snap)

        if created and self.config.snapshots.persist_metrics_on_snapshot:
            metric_date = eval_dt.strftime("%Y-%m-%d")
            batch: List[Dict[str, Any]] = [
                {
                    "account_id": state.account_id,
                    "snapshot_id": persisted.snapshot_id,
                    "metric_date": metric_date,
                    "metric_timestamp": persisted.snapshot_timestamp,
                    "metric_category": "VALUATION",
                    "metric_name": "total_equity",
                    "metric_value": persisted.total_equity,
                    "metric_unit": "INR",
                },
                {
                    "account_id": state.account_id,
                    "snapshot_id": persisted.snapshot_id,
                    "metric_date": metric_date,
                    "metric_timestamp": persisted.snapshot_timestamp,
                    "metric_category": "PNL",
                    "metric_name": "realized_pnl",
                    "metric_value": persisted.realized_pnl,
                    "metric_unit": "INR",
                },
                {
                    "account_id": state.account_id,
                    "snapshot_id": persisted.snapshot_id,
                    "metric_date": metric_date,
                    "metric_timestamp": persisted.snapshot_timestamp,
                    "metric_category": "PNL",
                    "metric_name": "unrealized_pnl",
                    "metric_value": persisted.unrealized_pnl,
                    "metric_unit": "INR",
                },
                {
                    "account_id": state.account_id,
                    "snapshot_id": persisted.snapshot_id,
                    "metric_date": metric_date,
                    "metric_timestamp": persisted.snapshot_timestamp,
                    "metric_category": "RISK",
                    "metric_name": "drawdown_pct",
                    "metric_value": persisted.drawdown_pct,
                    "metric_unit": "%",
                },
                {
                    "account_id": state.account_id,
                    "snapshot_id": persisted.snapshot_id,
                    "metric_date": metric_date,
                    "metric_timestamp": persisted.snapshot_timestamp,
                    "metric_category": "EXPOSURE",
                    "metric_name": "cash_pct",
                    "metric_value": concentration.cash_pct,
                    "metric_unit": "%",
                },
            ]
            self.repository.save_metrics_batch(batch)

        return persisted, created

    def get_history(self, account_id: str, limit: int = 100) -> List[PortfolioSnapshotModel]:
        return self.repository.load_snapshots(account_id=account_id, limit=limit, ascending=False)

    @staticmethod
    def compare_snapshots(
        older: PortfolioSnapshotModel,
        newer: PortfolioSnapshotModel,
    ) -> Dict[str, Any]:
        def _delta(a: Optional[float], b: Optional[float]) -> Optional[float]:
            if a is None or b is None:
                return None
            return round(b - a, 2)

        return {
            "older_snapshot_id": older.snapshot_id,
            "newer_snapshot_id": newer.snapshot_id,
            "older_timestamp": older.snapshot_timestamp,
            "newer_timestamp": newer.snapshot_timestamp,
            "equity_change_inr": _delta(older.total_equity, newer.total_equity),
            "cash_change_inr": _delta(older.cash_balance, newer.cash_balance),
            "realized_pnl_change_inr": _delta(older.realized_pnl, newer.realized_pnl),
            "unrealized_pnl_change_inr": _delta(older.unrealized_pnl, newer.unrealized_pnl),
            "total_pnl_change_inr": _delta(older.total_pnl, newer.total_pnl),
            "positions_count_delta": newer.open_positions_count - older.open_positions_count,
            "drawdown_pct_change": _delta(older.drawdown_pct, newer.drawdown_pct),
        }

