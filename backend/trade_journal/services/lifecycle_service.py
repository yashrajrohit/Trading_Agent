"""
Append-Only Lifecycle Event Builder for PS-06 Trade Journal Engine.
Transforms source signals, risk decisions, order transitions, fills, partial/full exits,
and stop/target modifications into deduplicated historical events preserving source timestamps.
"""

import hashlib
import uuid
from datetime import datetime
from typing import Any, Dict, List

from backend.trade_journal.enums import TradeEventType
from backend.trade_journal.schemas import SignalAttribution, TradeLifecycleEvent
from backend.trade_journal.services.source_loader import AccountSourceBundle
from backend.trade_journal.services.trade_discovery_service import DiscoveredEpisode
from backend.utils.helpers import get_current_ist_time


class LifecycleService:
    """Builds strictly deduplicated, append-only lifecycle events per trade episode."""

    @staticmethod
    def _make_dedupe_key(
        account_id: str,
        trade_id: str,
        event_type: TradeEventType,
        source_record_id: str,
        event_timestamp: str,
    ) -> str:
        raw = f"{account_id}|{trade_id}|{event_type.value}|{source_record_id}|{event_timestamp}"
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:32]

    @classmethod
    def _evt(
        cls,
        trade_id: str,
        account_id: str,
        event_type: TradeEventType,
        event_ts: str,
        recorded_ts: str,
        source_system: str,
        source_record_id: str,
        symbol: str,
        quantity: int = None,
        price: float = None,
        status: str = None,
        metadata: Dict[str, Any] = None,
    ) -> TradeLifecycleEvent:
        dkey = cls._make_dedupe_key(account_id, trade_id, event_type, source_record_id, event_ts)
        eid = f"TEVT_{dkey[:12].upper()}"
        return TradeLifecycleEvent(
            event_id=eid,
            dedupe_key=dkey,
            trade_id=trade_id,
            account_id=account_id,
            event_type=event_type,
            event_timestamp=event_ts,
            recorded_timestamp=recorded_ts,
            source_system=source_system,
            source_record_id=source_record_id,
            symbol=symbol,
            quantity=quantity,
            price=price,
            status=status,
            metadata=metadata or {},
        )

    def build_events_for_episode(
        self,
        ep: DiscoveredEpisode,
        attribution: SignalAttribution,
        bundle: AccountSourceBundle,
        recorded_at: str = None,
    ) -> List[TradeLifecycleEvent]:
        rec_ts = recorded_at or get_current_ist_time().isoformat()
        events: List[TradeLifecycleEvent] = []
        acc_id = ep.account_id
        tid = ep.trade_id
        sym = ep.symbol

        # 1. Signal & Risk Approval events (if traceable)
        if attribution.signal_id and attribution.signal_timestamp:
            events.append(
                self._evt(
                    tid,
                    acc_id,
                    TradeEventType.SIGNAL_CREATED,
                    attribution.signal_timestamp,
                    rec_ts,
                    "PS02_STRATEGY",
                    attribution.signal_id,
                    sym,
                    status=attribution.strategy_id or "UNKNOWN",
                    metadata={"strategy_id": attribution.strategy_id, "market_regime": attribution.market_regime},
                )
            )
        if attribution.risk_approval_id:
            dec_str = attribution.risk_decision or "APPROVED"
            r_evt_type = (
                TradeEventType.RISK_REJECTED if dec_str == "REJECTED" else TradeEventType.RISK_APPROVED
            )
            r_ts = attribution.signal_timestamp or (ep.orders[0].submitted_at if ep.orders else rec_ts)
            events.append(
                self._evt(
                    tid,
                    acc_id,
                    r_evt_type,
                    r_ts,
                    rec_ts,
                    "PS02_RISK",
                    attribution.risk_approval_id,
                    sym,
                    status=dec_str,
                    metadata={"risk_amount": attribution.risk_amount, "risk_pct": attribution.risk_percentage},
                )
            )

        # 2. Order lifecycle & broker events
        order_ids_set = {o.order_id for o in ep.orders}
        for o in sorted(ep.orders, key=lambda x: (x.submitted_at, x.order_id)):
            side_val = o.side.value if hasattr(o.side, "value") else str(o.side)
            st_val = o.order_status.value if hasattr(o.order_status, "value") else str(o.order_status)
            events.append(
                self._evt(
                    tid,
                    acc_id,
                    TradeEventType.ORDER_SUBMITTED,
                    o.submitted_at,
                    rec_ts,
                    "PS03_OMS",
                    o.order_id,
                    sym,
                    quantity=o.quantity,
                    price=o.limit_price or o.trigger_price,
                    status=side_val,
                    metadata={"order_type": o.order_type.value if hasattr(o.order_type, "value") else str(o.order_type)},
                )
            )
            if o.accepted_at:
                events.append(
                    self._evt(
                        tid,
                        acc_id,
                        TradeEventType.ORDER_ACKNOWLEDGED,
                        o.accepted_at,
                        rec_ts,
                        "PS03_BROKER",
                        o.order_id,
                        sym,
                        quantity=o.quantity,
                        status="ACCEPTED",
                    )
                )
            if st_val in {"REJECTED", "RISK_REJECTED", "BROKER_REJECTED"}:
                events.append(
                    self._evt(
                        tid,
                        acc_id,
                        TradeEventType.ORDER_REJECTED,
                        o.completed_at or o.submitted_at,
                        rec_ts,
                        "PS03_BROKER",
                        o.order_id,
                        sym,
                        quantity=o.quantity,
                        status=st_val,
                        metadata={"reason": o.rejection_reason},
                    )
                )
            elif st_val == "CANCELLED":
                events.append(
                    self._evt(
                        tid,
                        acc_id,
                        TradeEventType.ORDER_CANCELLED,
                        o.completed_at or o.submitted_at,
                        rec_ts,
                        "PS03_BROKER",
                        o.order_id,
                        sym,
                        quantity=o.remaining_quantity,
                        status="CANCELLED",
                        metadata={"reason": o.cancellation_reason},
                    )
                )
            elif st_val == "EXPIRED":
                events.append(
                    self._evt(
                        tid,
                        acc_id,
                        TradeEventType.ORDER_EXPIRED,
                        o.completed_at or o.expiry_at or o.submitted_at,
                        rec_ts,
                        "PS03_BROKER",
                        o.order_id,
                        sym,
                        quantity=o.remaining_quantity,
                        status="EXPIRED",
                    )
                )

        # Broker modification events (limit/stop/order modifications if recorded)
        for bev in bundle.broker_events:
            if bev.get("order_id") in order_ids_set and bev.get("event_type") == "ORDER_MODIFIED":
                events.append(
                    self._evt(
                        tid,
                        acc_id,
                        TradeEventType.STOP_MODIFIED,
                        bev["timestamp"],
                        rec_ts,
                        "PS03_BROKER",
                        bev["event_id"],
                        sym,
                        metadata=bev.get("details") or {},
                    )
                )

        # 3. Fills & position evolution events
        running = 0
        for f in sorted(ep.fills, key=lambda x: (x.fill_timestamp, x.fill_id)):
            side_val = f.side.value if hasattr(f.side, "value") else str(f.side)
            ord_obj = next((o for o in ep.orders if o.order_id == f.order_id), None)
            is_partial_order = ord_obj is not None and f.quantity < ord_obj.quantity
            f_evt_type = (
                TradeEventType.ORDER_PARTIALLY_FILLED if is_partial_order else TradeEventType.ORDER_FILLED
            )
            events.append(
                self._evt(
                    tid,
                    acc_id,
                    f_evt_type,
                    f.fill_timestamp,
                    rec_ts,
                    "PS03_EXECUTION",
                    f.fill_id,
                    sym,
                    quantity=f.quantity,
                    price=f.fill_price,
                    status=side_val,
                    metadata={
                        "order_id": f.order_id,
                        "costs": f.cost_breakdown.total_transaction_cost,
                        "slippage_amount": f.slippage_amount,
                    },
                )
            )
            if side_val == "BUY":
                pos_evt = TradeEventType.POSITION_OPENED if running == 0 else TradeEventType.POSITION_INCREASED
                running += f.quantity
                events.append(
                    self._evt(
                        tid,
                        acc_id,
                        pos_evt,
                        f.fill_timestamp,
                        rec_ts,
                        "PS03_PORTFOLIO",
                        f"POS_{f.fill_id}",
                        sym,
                        quantity=running,
                        price=f.fill_price,
                        status="OPEN",
                    )
                )
            else:
                running = max(0, running - f.quantity)
                pos_evt = TradeEventType.POSITION_CLOSED if running == 0 else TradeEventType.PARTIAL_EXIT
                events.append(
                    self._evt(
                        tid,
                        acc_id,
                        pos_evt,
                        f.fill_timestamp,
                        rec_ts,
                        "PS03_PORTFOLIO",
                        f"POS_{f.fill_id}",
                        sym,
                        quantity=f.quantity,
                        price=f.fill_price,
                        status="CLOSED" if running == 0 else "PARTIALLY_CLOSED",
                        metadata={"remaining_qty": running, "realized_pnl_delta": f.realized_pnl},
                    )
                )

        if ep.anomaly_notes:
            events.append(
                self._evt(
                    tid,
                    acc_id,
                    TradeEventType.RECONCILIATION_EXCEPTION,
                    ep.exit_timestamp or ep.entry_timestamp or rec_ts,
                    rec_ts,
                    "PS06_RECON",
                    f"ANOM_{tid}",
                    sym,
                    status="REQUIRES_REVIEW",
                    metadata={"anomalies": ep.anomaly_notes},
                )
            )

        events.sort(key=lambda e: (e.event_timestamp, e.source_record_id, e.event_type.value))
        return events

