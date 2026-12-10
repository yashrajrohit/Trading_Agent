"""
Order Lifecycle State Machine & Order Manager for PS-03 MockBroker.
Enforces strict state transitions, idempotency, atomic modifications, and expiry checks.
"""

from datetime import datetime
from typing import Dict, List, Optional, Tuple

from backend.paper_trading.market.market_session_manager import MarketSessionManager
from backend.paper_trading.orders.order_validator import OrderValidator
from backend.paper_trading.schemas.order_schema import (
    PaperOrder,
    PaperOrderStatus,
    VALID_ORDER_TRANSITIONS,
    TERMINAL_ORDER_STATUSES,
    ACTIVE_OPEN_ORDER_STATUSES,
    OrderModificationRequest,
)
from backend.utils.logger import get_logger

logger = get_logger("paper_order_manager")


class OrderStateTransitionError(ValueError):
    """Raised when an invalid order status transition is attempted."""


class OrderManager:
    """Authoritative per-account OMS managing valid transitions and open order books."""

    def __init__(self, account_id: str, initial_orders: Optional[List[PaperOrder]] = None):
        self.account_id = account_id
        self.orders: Dict[str, PaperOrder] = {}
        self.client_order_ids: Dict[str, str] = {}  # client_order_id -> order_id
        self._seq: int = 0

        if initial_orders:
            for o in initial_orders:
                self.orders[o.order_id] = o
                self.client_order_ids[o.client_order_id] = o.order_id
            self._seq = len(initial_orders)

    def next_order_ids(self, as_of: Optional[datetime] = None) -> Tuple[str, str]:
        self._seq += 1
        dt = MarketSessionManager.ensure_ist(as_of)
        stamp = dt.strftime("%Y%m%d_%H%M%S")
        oid = f"PORD_{self.account_id}_{stamp}_{self._seq:04d}"
        bid = f"BRK_{self.account_id}_{self._seq:06d}"
        return oid, bid

    def get_by_client_id(self, client_order_id: str) -> Optional[PaperOrder]:
        oid = self.client_order_ids.get(client_order_id)
        return self.orders.get(oid) if oid else None

    def register_order(self, order: PaperOrder) -> PaperOrder:
        if order.account_id != self.account_id:
            raise ValueError(f"Order account_id {order.account_id} mismatches OrderManager {self.account_id}")
        if order.order_id in self.orders:
            raise ValueError(f"Duplicate order_id '{order.order_id}'")
        if order.client_order_id in self.client_order_ids:
            raise ValueError(f"Duplicate client_order_id '{order.client_order_id}'")
        upd = order.model_copy(update={"remaining_quantity": order.quantity - order.filled_quantity})
        self.orders[upd.order_id] = upd
        self.client_order_ids[upd.client_order_id] = upd.order_id
        return upd

    def transition(
        self,
        order_id: str,
        target_status: PaperOrderStatus,
        **updates,
    ) -> PaperOrder:
        order = self.orders.get(order_id)
        if not order:
            raise KeyError(f"Unknown order_id '{order_id}'")
        allowed = VALID_ORDER_TRANSITIONS.get(order.order_status, set())
        if target_status not in allowed:
            raise OrderStateTransitionError(
                f"Invalid order transition for {order_id}: {order.order_status.value} -> {target_status.value}"
            )
        updates["order_status"] = target_status
        updated = order.model_copy(update=updates)
        self.orders[order_id] = updated
        return updated

    def record_fill(
        self,
        order_id: str,
        fill_qty: int,
        fill_price: float,
        fill_timestamp: str,
    ) -> PaperOrder:
        order = self.orders.get(order_id)
        if not order:
            raise KeyError(f"Unknown order_id '{order_id}'")
        if order.order_status in TERMINAL_ORDER_STATUSES:
            raise OrderStateTransitionError(f"Cannot fill terminal order {order_id} ({order.order_status.value})")
        if fill_qty <= 0 or fill_qty > order.remaining_quantity:
            raise ValueError(
                f"Invalid fill_qty={fill_qty} for order {order_id} (remaining={order.remaining_quantity})"
            )

        prev_filled = order.filled_quantity
        prev_notional = (order.average_fill_price or 0.0) * prev_filled
        new_filled = prev_filled + fill_qty
        new_remaining = order.quantity - new_filled
        new_avg_px = round((prev_notional + fill_qty * fill_price) / new_filled, 4)

        target_status = PaperOrderStatus.FILLED if new_remaining == 0 else PaperOrderStatus.PARTIALLY_FILLED
        upd_fields = {
            "filled_quantity": new_filled,
            "remaining_quantity": new_remaining,
            "average_fill_price": new_avg_px,
            "first_fill_at": order.first_fill_at or fill_timestamp,
        }
        if target_status == PaperOrderStatus.FILLED:
            upd_fields["completed_at"] = fill_timestamp

        return self.transition(order_id, target_status, **upd_fields)

    def modify_order(
        self,
        order_id: str,
        req: OrderModificationRequest,
        tick_size: float = 0.05,
        decimals: int = 2,
    ) -> Tuple[bool, str, Optional[PaperOrder]]:
        order = self.orders.get(order_id)
        if not order:
            return False, f"Order {order_id} not found.", None
        if order.order_status not in {PaperOrderStatus.ACCEPTED, PaperOrderStatus.PARTIALLY_FILLED}:
            return False, f"Cannot modify order in status {order.order_status.value}.", order

        updates = {}
        if req.new_quantity is not None:
            if req.new_quantity < order.filled_quantity or req.new_quantity <= 0:
                return False, f"new_quantity ({req.new_quantity}) cannot be below filled_quantity ({order.filled_quantity}).", order
            updates["quantity"] = req.new_quantity
            updates["remaining_quantity"] = req.new_quantity - order.filled_quantity

        if req.new_limit_price is not None:
            if order.order_type.value not in {"LIMIT", "STOP_LIMIT"}:
                return False, f"Order type {order.order_type.value} does not support limit_price.", order
            ok, norm, err = OrderValidator.validate_tick_and_precision(req.new_limit_price, tick_size, decimals)
            if not ok:
                return False, f"INVALID_LIMIT_PRICE: {err}", order
            updates["limit_price"] = norm

        if req.new_trigger_price is not None:
            if order.order_type.value not in {"STOP_MARKET", "STOP_LIMIT"}:
                return False, f"Order type {order.order_type.value} does not support trigger_price.", order
            if order.stop_triggered:
                return False, "Cannot modify trigger_price after stop has already triggered.", order
            ok, norm, err = OrderValidator.validate_tick_and_precision(req.new_trigger_price, tick_size, decimals)
            if not ok:
                return False, f"INVALID_TRIGGER_PRICE: {err}", order
            updates["trigger_price"] = norm

        if not updates:
            return False, "No valid modification fields supplied.", order

        modified = order.model_copy(update=updates)
        self.orders[order_id] = modified
        return True, f"Order {order_id} modified ({req.reason}).", modified

    def cancel_order(
        self,
        order_id: str,
        reason: str = "CANCELLED_BY_USER",
        as_of: Optional[datetime] = None,
    ) -> Tuple[bool, str, Optional[PaperOrder]]:
        order = self.orders.get(order_id)
        if not order:
            return False, f"Order {order_id} not found.", None
        if order.order_status in TERMINAL_ORDER_STATUSES:
            return False, f"Cannot cancel already terminal order {order_id} ({order.order_status.value}).", order
        ts = MarketSessionManager.ensure_ist(as_of).isoformat()
        cancelled = self.transition(
            order_id,
            PaperOrderStatus.CANCELLED,
            cancellation_reason=reason,
            completed_at=ts,
        )
        return True, f"Order {order_id} cancelled.", cancelled

    def expire_due_orders(self, as_of: Optional[datetime] = None) -> List[PaperOrder]:
        now_ist = MarketSessionManager.ensure_ist(as_of)
        now_iso = now_ist.isoformat()
        expired: List[PaperOrder] = []
        for oid in sorted(self.orders.keys()):
            o = self.orders[oid]
            if o.order_status not in {PaperOrderStatus.ACCEPTED, PaperOrderStatus.PARTIALLY_FILLED}:
                continue
            if o.expiry_at and now_iso > o.expiry_at:
                upd = self.transition(
                    oid,
                    PaperOrderStatus.EXPIRED,
                    cancellation_reason="TIME_IN_FORCE_EXPIRED",
                    completed_at=now_iso,
                )
                expired.append(upd)
        return expired

    def get_open_orders(self) -> List[PaperOrder]:
        out = [o for o in self.orders.values() if o.order_status in ACTIVE_OPEN_ORDER_STATUSES]
        out.sort(key=lambda o: (o.submitted_at, o.order_id))
        return out

