"""
Deterministic Historical Execution Simulator for PS-02 Backtesting Engine.
Implements BaseExecutionSimulator and models MARKET, LIMIT, STOP_MARKET, and
STOP_LIMIT orders with volume-participation partial fills, gap-through handling,
slippage, and itemized NSE cash-equity transaction costs.
"""

import math
from typing import Dict, List, Optional, Any

from backend.backtesting.backtest_config import (
    ExecutionConfig,
    SlippageConfig,
    TransactionCostConfig,
)
from backend.backtesting.data.point_in_time_context import DataQualityChecker
from backend.backtesting.execution.execution_interface import BaseExecutionSimulator
from backend.backtesting.execution.slippage_model import SlippageModel
from backend.backtesting.execution.transaction_cost_model import TransactionCostModel
from backend.backtesting.schemas.execution_schema import (
    OrderType,
    OrderSide,
    OrderStatus,
    SimulatedOrder,
    SimulatedFill,
    ExecutionStatsSummary,
)


class ExecutionSimulator(BaseExecutionSimulator):
    """Deterministic daily-OHLCV order execution simulator."""

    def __init__(
        self,
        execution_config: Optional[ExecutionConfig] = None,
        slippage_config: Optional[SlippageConfig] = None,
        cost_config: Optional[TransactionCostConfig] = None,
    ):
        self.exec_config = execution_config or ExecutionConfig()
        self.slippage_model = SlippageModel(slippage_config)
        self.cost_model = TransactionCostModel(cost_config)
        self.orders: Dict[str, SimulatedOrder] = {}
        self.fills: List[SimulatedFill] = []
        self._fill_seq = 0
        self.stats = ExecutionStatsSummary()

    def submit_order(self, order: SimulatedOrder) -> SimulatedOrder:
        """Accept validated risk-approved order into execution book."""
        self.stats.total_orders += 1

        if order.quantity <= 0:
            rejected = order.model_copy(
                update={"order_status": OrderStatus.REJECTED, "rejection_reason": "NON_POSITIVE_QUANTITY"}
            )
            self.orders[rejected.order_id] = rejected
            self.stats.rejected_orders += 1
            return rejected

        if order.order_type == OrderType.LIMIT and (order.limit_price is None or order.limit_price <= 0):
            rejected = order.model_copy(
                update={"order_status": OrderStatus.REJECTED, "rejection_reason": "INVALID_LIMIT_PRICE"}
            )
            self.orders[rejected.order_id] = rejected
            self.stats.rejected_orders += 1
            return rejected

        if order.order_type in {OrderType.STOP_MARKET, OrderType.STOP_LIMIT} and (order.stop_price is None or order.stop_price <= 0):
            rejected = order.model_copy(
                update={"order_status": OrderStatus.REJECTED, "rejection_reason": "INVALID_STOP_PRICE"}
            )
            self.orders[rejected.order_id] = rejected
            self.stats.rejected_orders += 1
            return rejected

        accepted = order.model_copy(
            update={
                "order_status": OrderStatus.ACCEPTED,
                "remaining_quantity": order.quantity,
                "filled_quantity": 0,
            }
        )
        self.orders[accepted.order_id] = accepted
        return accepted

    def get_order_status(self, order_id: str) -> Optional[OrderStatus]:
        o = self.orders.get(order_id)
        return o.order_status if o else None

    def cancel_order(self, order_id: str, reason: str = "CANCELLED_BY_SYSTEM") -> bool:
        o = self.orders.get(order_id)
        if not o or o.order_status in {OrderStatus.FILLED, OrderStatus.REJECTED, OrderStatus.EXPIRED, OrderStatus.CANCELLED}:
            return False
        self.orders[order_id] = o.model_copy(
            update={"order_status": OrderStatus.CANCELLED, "rejection_reason": reason}
        )
        self.stats.cancelled_orders += 1
        return True

    def expire_stale_orders(self, current_date: str) -> List[SimulatedOrder]:
        """Expire active orders past their `expiry_date`."""
        expired: List[SimulatedOrder] = []
        for oid, o in list(self.orders.items()):
            if o.order_status in {OrderStatus.ACCEPTED, OrderStatus.PARTIALLY_FILLED}:
                if o.expiry_date and current_date > o.expiry_date:
                    upd = o.model_copy(
                        update={"order_status": OrderStatus.EXPIRED, "rejection_reason": "ORDER_EXPIRED_UNFILLED"}
                    )
                    self.orders[oid] = upd
                    self.stats.expired_orders += 1
                    expired.append(upd)
        return expired

    def _determine_reference_price(
        self, order: SimulatedOrder, bar: Dict[str, Any]
    ) -> tuple[Optional[float], bool, str, bool]:
        """
        Determine whether order triggers/fills on `bar`.
        Returns (reference_fill_price, is_gap_through, reason, updated_stop_triggered).
        """
        b_open = float(bar["open"])
        b_high = float(bar["high"])
        b_low = float(bar["low"])
        otype = order.order_type
        side = order.side

        if otype == OrderType.MARKET:
            return b_open, False, "NEXT_SESSION_MARKET_OPEN", order.stop_triggered

        if otype == OrderType.LIMIT:
            assert order.limit_price is not None
            if side == OrderSide.BUY:
                if b_open <= order.limit_price:
                    return b_open, True, "BUY_LIMIT_GAP_OPEN_FILL", False
                if b_low <= order.limit_price:
                    return order.limit_price, False, "BUY_LIMIT_INTRADAY_FILL", False
                return None, False, "LIMIT_NOT_REACHED", False
            else:  # SELL LIMIT
                if b_open >= order.limit_price:
                    return b_open, True, "SELL_LIMIT_GAP_OPEN_FILL", False
                if b_high >= order.limit_price:
                    return order.limit_price, False, "SELL_LIMIT_INTRADAY_FILL", False
                return None, False, "LIMIT_NOT_REACHED", False

        if otype == OrderType.STOP_MARKET:
            assert order.stop_price is not None
            if side == OrderSide.SELL:
                if b_open <= order.stop_price:
                    return b_open, True, "STOP_MARKET_GAP_THROUGH_OPEN", True
                if b_low <= order.stop_price:
                    return order.stop_price, False, "STOP_MARKET_TRIGGERED", True
                return None, False, "STOP_NOT_TRIGGERED", False
            else:  # BUY STOP_MARKET
                if b_open >= order.stop_price:
                    return b_open, True, "BUY_STOP_GAP_OPEN", True
                if b_high >= order.stop_price:
                    return order.stop_price, False, "BUY_STOP_TRIGGERED", True
                return None, False, "STOP_NOT_TRIGGERED", False

        if otype == OrderType.STOP_LIMIT:
            assert order.stop_price is not None and order.limit_price is not None
            triggered = order.stop_triggered
            if side == OrderSide.SELL:
                if not triggered:
                    if b_open <= order.stop_price:
                        triggered = True
                        # Gap-open below limit: check if intraday rebound reaches limit_price
                        if b_open >= order.limit_price:
                            return b_open, False, "STOP_LIMIT_GAP_FILLED", True
                        if b_high >= order.limit_price:
                            return order.limit_price, False, "STOP_LIMIT_INTRADAY_FILLED", True
                        return None, True, "STOP_LIMIT_TRIGGERED_UNFILLED_BELOW_LIMIT", True
                    elif b_low <= order.stop_price:
                        triggered = True
                        if order.limit_price <= order.stop_price and b_high >= order.limit_price:
                            return max(order.limit_price, min(order.stop_price, b_open)), False, "STOP_LIMIT_FILLED", True
                        return None, False, "STOP_LIMIT_TRIGGERED_UNFILLED", True
                    return None, False, "STOP_NOT_TRIGGERED", False
                else:
                    # Already triggered earlier; wait for rebound to limit_price
                    if b_open >= order.limit_price:
                        return b_open, False, "STOP_LIMIT_REBOUND_OPEN_FILL", True
                    if b_high >= order.limit_price:
                        return order.limit_price, False, "STOP_LIMIT_REBOUND_FILL", True
                    return None, False, "STOP_LIMIT_STILL_UNFILLED", True

        return None, False, "UNSUPPORTED_ORDER_TYPE", order.stop_triggered

    def process_market_event(
        self,
        date_str: str,
        market_bars: Dict[str, Dict[str, Any]],
        max_fill_value_by_symbol: Optional[Dict[str, float]] = None,
    ) -> List[SimulatedFill]:
        """
        Process all active eligible orders on `date_str`.
        Respects deterministic order sequence, liquidity volume participation caps,
        slippage, and itemized transaction costs.
        """
        session_fills: List[SimulatedFill] = []

        # Deterministic sort by (submitted_at, order_id)
        active_orders = [
            o for o in self.orders.values()
            if o.order_status in {OrderStatus.ACCEPTED, OrderStatus.PARTIALLY_FILLED}
            and o.eligible_execution_date <= date_str
        ]
        active_orders.sort(key=lambda o: (o.submitted_at, o.order_id))

        for order in active_orders:
            bar = market_bars.get(order.symbol)
            is_valid_bar, _ = DataQualityChecker.validate_tradable_bar(order.symbol, date_str, bar)
            if not is_valid_bar or bar is None:
                continue

            ref_px, is_gap, reason, trig_flag = self._determine_reference_price(order, bar)
            if trig_flag != order.stop_triggered:
                order = order.model_copy(update={"stop_triggered": trig_flag})
                self.orders[order.order_id] = order

            if ref_px is None:
                continue

            bar_vol = float(bar["volume"])
            max_vol_qty = math.floor(bar_vol * self.exec_config.max_volume_participation_rate)
            if max_vol_qty <= 0:
                continue

            desired_qty = order.remaining_quantity
            if desired_qty > max_vol_qty:
                if not self.exec_config.allow_partial_fills:
                    continue
                fill_qty = max_vol_qty
                is_partial = True
            else:
                fill_qty = desired_qty
                is_partial = False

            # Apply adverse slippage (Buy limit capped so buy limit never exceeds limit price on normal fills)
            fill_px, per_slip, slip_cost, eff_bps = self.slippage_model.apply_slippage(
                reference_price=ref_px,
                side=order.side,
                order_quantity=fill_qty,
                session_volume=bar_vol,
            )
            if order.order_type == OrderType.LIMIT and order.side == OrderSide.BUY and order.limit_price:
                if fill_px > order.limit_price:
                    fill_px = order.limit_price
                    per_slip = max(0.0, fill_px - ref_px)
                    slip_cost = round(per_slip * fill_qty, 2)

            cost_bd = self.cost_model.calculate_costs(
                fill_price=fill_px,
                quantity=fill_qty,
                side=order.side,
                slippage_cost=slip_cost,
            )

            self._fill_seq += 1
            fill = SimulatedFill(
                fill_id=f"FILL_{date_str.replace('-', '')}_{self._fill_seq:05d}",
                order_id=order.order_id,
                symbol=order.symbol,
                side=order.side,
                quantity=fill_qty,
                reference_price=round(ref_px, 4),
                fill_price=round(fill_px, 4),
                slippage=slip_cost,
                transaction_cost=cost_bd.total_transaction_cost,
                cost_breakdown=cost_bd,
                fill_timestamp=f"{date_str}T09:15:00+05:30" if "OPEN" in reason or is_gap else f"{date_str}T12:00:00+05:30",
                fill_date=date_str,
                execution_reason=reason,
                is_gap_through=is_gap,
                is_partial_fill=is_partial,
            )

            # Update Order State
            new_filled = order.filled_quantity + fill_qty
            new_rem = order.remaining_quantity - fill_qty
            prev_val = (order.average_fill_price or 0.0) * order.filled_quantity
            new_avg_px = round((prev_val + fill_px * fill_qty) / new_filled, 4)
            new_status = OrderStatus.FILLED if new_rem == 0 else OrderStatus.PARTIALLY_FILLED

            updated_order = order.model_copy(
                update={
                    "filled_quantity": new_filled,
                    "remaining_quantity": new_rem,
                    "average_fill_price": new_avg_px,
                    "order_status": new_status,
                }
            )
            self.orders[order.order_id] = updated_order
            self.fills.append(fill)
            session_fills.append(fill)

            # Update aggregate execution statistics
            self.stats.total_fills += 1
            if new_status == OrderStatus.FILLED:
                self.stats.filled_orders += 1
            else:
                self.stats.partially_filled_orders += 1
            if is_gap and order.order_type == OrderType.STOP_MARKET:
                self.stats.gap_through_stop_events += 1

            self.stats.total_slippage_cost = round(self.stats.total_slippage_cost + slip_cost, 2)
            self.stats.total_transaction_costs = round(self.stats.total_transaction_costs + cost_bd.total_transaction_cost, 2)
            self.stats.total_brokerage = round(self.stats.total_brokerage + cost_bd.brokerage, 2)
            self.stats.total_stt = round(self.stats.total_stt + cost_bd.stt, 2)
            self.stats.total_exchange_charges = round(self.stats.total_exchange_charges + cost_bd.exchange_charges, 2)
            self.stats.total_gst = round(self.stats.total_gst + cost_bd.gst, 2)
            self.stats.total_stamp_duty = round(self.stats.total_stamp_duty + cost_bd.stamp_duty, 2)
            self.stats.total_sebi_charges = round(self.stats.total_sebi_charges + cost_bd.sebi_charges, 2)

        return session_fills

