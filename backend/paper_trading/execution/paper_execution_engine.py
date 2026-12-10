"""
Paper Execution Engine for PS-03 MockBroker.
Adapts PS-02 SlippageModel and TransactionCostModel for forward market updates with:
- MARKET, LIMIT, STOP_MARKET, and STOP_LIMIT matching
- Gap-through handling
- Volume-participation partial fills (no fabricated liquidity when volume unavailable)
- Deterministic seeded simulated execution latency
- Stale-data blocking policies
"""

import math
import random
from datetime import datetime, timedelta
from typing import Dict, List, Optional, Tuple

from backend.backtesting.execution.slippage_model import SlippageModel
from backend.backtesting.execution.transaction_cost_model import TransactionCostModel
from backend.backtesting.schemas.execution_schema import OrderSide
from backend.paper_trading.config.paper_config import PaperAccountConfig, LatencyConfig
from backend.paper_trading.market.market_session_manager import MarketSessionManager
from backend.paper_trading.schemas.fill_schema import (
    MarketQuote,
    PaperFill,
    BrokerEvent,
    BrokerEventType,
)
from backend.paper_trading.schemas.order_schema import (
    PaperOrder,
    PaperOrderType,
    PaperOrderSide,
    PaperOrderStatus,
)


class PaperExecutionEngine:
    """Deterministic forward paper execution engine shared by MockBroker."""

    def __init__(self, account_id: str, account_config: PaperAccountConfig):
        self.account_id = account_id
        self.config = account_config
        self.exec_config = account_config.execution_config
        self.slippage_model = SlippageModel(account_config.slippage_config)
        self.cost_model = TransactionCostModel(account_config.cost_config)
        self._latency_rng = random.Random(account_config.execution_config.latency.seed)
        self._fill_seq: int = 0
        self._event_seq: int = 0

    def compute_eligibility_timestamp(self, accepted_at: str) -> str:
        """Compute earliest market-update timestamp eligible for order matching."""
        lat: LatencyConfig = self.exec_config.latency
        acc_dt = MarketSessionManager.ensure_ist(datetime.fromisoformat(accepted_at))
        if lat.mode == "ZERO":
            delay_ms = 0
        elif lat.mode == "FIXED":
            delay_ms = lat.fixed_ms
        else:
            lo = min(lat.min_ms, lat.max_ms)
            hi = max(lat.min_ms, lat.max_ms)
            delay_ms = self._latency_rng.randint(lo, hi)
        return (acc_dt + timedelta(milliseconds=delay_ms)).isoformat()

    def _next_fill_id(self, ts: datetime) -> str:
        self._fill_seq += 1
        return f"PFILL_{self.account_id}_{ts.strftime('%Y%m%d_%H%M%S')}_{self._fill_seq:05d}"

    def _next_event_id(self, ts: datetime) -> str:
        self._event_seq += 1
        return f"BEVT_{self.account_id}_{ts.strftime('%Y%m%d_%H%M%S')}_{self._event_seq:05d}"

    @staticmethod
    def _to_backtest_side(side: PaperOrderSide) -> OrderSide:
        return OrderSide.BUY if side == PaperOrderSide.BUY else OrderSide.SELL

    def _evaluate_price_match(
        self,
        order: PaperOrder,
        quote: MarketQuote,
    ) -> Tuple[Optional[float], bool, str, bool, bool]:
        """
        Evaluate whether quote satisfies order price/trigger criteria.
        Returns (reference_price, is_gap_through, reason, updated_stop_triggered, queue_priority_assumed).
        """
        ltp = float(quote.last_price)
        opn = float(quote.open_price) if quote.open_price is not None else ltp
        otype = order.order_type
        side = order.side
        allow_ltp_limit = self.exec_config.enable_conservative_limit_fill
        strict_imp = self.exec_config.limit_fill_requires_strict_improvement

        if otype == PaperOrderType.MARKET:
            return ltp, False, "MARKET_LTP_FILL", order.stop_triggered, False

        if otype == PaperOrderType.LIMIT:
            assert order.limit_price is not None
            lim = float(order.limit_price)
            if not allow_ltp_limit:
                return None, False, "CONSERVATIVE_LIMIT_FILL_DISABLED", order.stop_triggered, False
            if side == PaperOrderSide.BUY:
                cond = (ltp < lim) if strict_imp else (ltp <= lim)
                if cond:
                    is_gap = quote.open_price is not None and opn < lim and ltp == opn
                    return ltp, is_gap, "BUY_LIMIT_LTP_MATCH", False, True
                return None, False, "LIMIT_NOT_REACHED", False, False
            else:
                cond = (ltp > lim) if strict_imp else (ltp >= lim)
                if cond:
                    is_gap = quote.open_price is not None and opn > lim and ltp == opn
                    return ltp, is_gap, "SELL_LIMIT_LTP_MATCH", False, True
                return None, False, "LIMIT_NOT_REACHED", False, False

        if otype == PaperOrderType.STOP_MARKET:
            assert order.trigger_price is not None
            trig = float(order.trigger_price)
            if side == PaperOrderSide.SELL:
                triggered = ltp <= trig or (quote.low_price is not None and float(quote.low_price) <= trig)
                if not triggered:
                    return None, False, "STOP_NOT_TRIGGERED", False, False
                is_gap = ltp < trig and (quote.open_price is not None and opn < trig)
                reason = "STOP_MARKET_GAP_THROUGH" if is_gap else "STOP_MARKET_TRIGGERED"
                return ltp, is_gap, reason, True, False
            else:
                triggered = ltp >= trig or (quote.high_price is not None and float(quote.high_price) >= trig)
                if not triggered:
                    return None, False, "STOP_NOT_TRIGGERED", False, False
                is_gap = ltp > trig and (quote.open_price is not None and opn > trig)
                reason = "BUY_STOP_MARKET_GAP_THROUGH" if is_gap else "BUY_STOP_MARKET_TRIGGERED"
                return ltp, is_gap, reason, True, False

        if otype == PaperOrderType.STOP_LIMIT:
            assert order.trigger_price is not None and order.limit_price is not None
            trig = float(order.trigger_price)
            lim = float(order.limit_price)
            triggered = order.stop_triggered

            if side == PaperOrderSide.SELL:
                if not triggered and (ltp <= trig or (quote.low_price is not None and float(quote.low_price) <= trig)):
                    triggered = True
                if not triggered:
                    return None, False, "STOP_NOT_TRIGGERED", False, False
                cond = (ltp > lim) if strict_imp else (ltp >= lim)
                if cond:
                    return ltp, False, "STOP_LIMIT_TRIGGERED_AND_MATCHED", True, True
                return None, False, "STOP_LIMIT_TRIGGERED_UNFILLED_BELOW_LIMIT", True, False
            else:
                if not triggered and (ltp >= trig or (quote.high_price is not None and float(quote.high_price) >= trig)):
                    triggered = True
                if not triggered:
                    return None, False, "STOP_NOT_TRIGGERED", False, False
                cond = (ltp < lim) if strict_imp else (ltp <= lim)
                if cond:
                    return ltp, False, "BUY_STOP_LIMIT_TRIGGERED_AND_MATCHED", True, True
                return None, False, "BUY_STOP_LIMIT_TRIGGERED_UNFILLED_ABOVE_LIMIT", True, False

        return None, False, "UNSUPPORTED_ORDER_TYPE", order.stop_triggered, False

    def match_order(
        self,
        order: PaperOrder,
        quote: Optional[MarketQuote],
        as_of: Optional[datetime] = None,
    ) -> Tuple[Optional[PaperFill], bool, Optional[str], List[BrokerEvent]]:
        """
        Attempt to match a single ACCEPTED/PARTIALLY_FILLED order against `quote`.
        Returns (fill_or_none, new_stop_triggered, trigger_recorded_at, broker_events).
        """
        events: List[BrokerEvent] = []
        now_ist = MarketSessionManager.ensure_ist(as_of)

        if order.order_status not in {PaperOrderStatus.ACCEPTED, PaperOrderStatus.PARTIALLY_FILLED}:
            return None, order.stop_triggered, order.trigger_recorded_at, events
        if order.remaining_quantity <= 0:
            return None, order.stop_triggered, order.trigger_recorded_at, events
        if quote is None:
            return None, order.stop_triggered, order.trigger_recorded_at, events

        # Stale data check
        if quote.is_stale or quote.data_quality in {"STALE", "INVALID"}:
            events.append(
                BrokerEvent(
                    event_id=self._next_event_id(now_ist),
                    account_id=self.account_id,
                    event_type=BrokerEventType.FEED_STALE_WARNING,
                    order_id=order.order_id,
                    symbol=order.symbol,
                    severity="WARNING",
                    timestamp=now_ist.isoformat(),
                    details={"reason": "Skipped execution matching due to stale/invalid quote", "quality": quote.data_quality},
                )
            )
            return None, order.stop_triggered, order.trigger_recorded_at, events

        # Latency / causal timestamp protection: market quote cannot predate order eligibility
        if order.eligible_at and quote.timestamp < order.eligible_at:
            return None, order.stop_triggered, order.trigger_recorded_at, events

        ref_px, is_gap, reason, new_trig, queue_assumed = self._evaluate_price_match(order, quote)
        trig_ts = order.trigger_recorded_at
        if new_trig and not order.stop_triggered:
            trig_ts = quote.timestamp
            events.append(
                BrokerEvent(
                    event_id=self._next_event_id(now_ist),
                    account_id=self.account_id,
                    event_type=BrokerEventType.ORDER_TRIGGERED,
                    order_id=order.order_id,
                    symbol=order.symbol,
                    severity="INFO",
                    timestamp=quote.timestamp,
                    details={"trigger_price": order.trigger_price, "observed_price": quote.last_price, "reason": reason},
                )
            )

        if ref_px is None:
            return None, new_trig, trig_ts, events

        # Liquidity & Volume-participation sizing
        desired_qty = order.remaining_quantity
        liquidity_note = "VOLUME_PARTICIPATION_OK"
        if quote.is_volume_reliable and quote.traded_volume is not None and quote.traded_volume > 0:
            max_fill_qty = math.floor(float(quote.traded_volume) * self.exec_config.max_volume_participation_rate)
            if max_fill_qty <= 0:
                return None, new_trig, trig_ts, events
            if desired_qty > max_fill_qty:
                if not self.exec_config.allow_partial_fills:
                    return None, new_trig, trig_ts, events
                fill_qty = max_fill_qty
                liquidity_note = f"PARTIAL_FILL_VOLUME_CAP ({fill_qty}/{desired_qty} @ {self.exec_config.max_volume_participation_rate*100:.1f}% vol)"
            else:
                fill_qty = desired_qty
        else:
            if self.exec_config.unavailable_volume_policy == "HOLD_NO_FILL":
                return None, new_trig, trig_ts, events
            fill_qty = min(desired_qty, self.exec_config.conservative_fallback_max_shares)
            liquidity_note = f"VOLUME_UNAVAILABLE_CONSERVATIVE_CAP (max={self.exec_config.conservative_fallback_max_shares})"

        if fill_qty <= 0:
            return None, new_trig, trig_ts, events

        # Apply reused SlippageModel (Buy limit respects cap when normal match)
        bt_side = self._to_backtest_side(order.side)
        fill_px, _, slip_cost, eff_bps = self.slippage_model.apply_slippage(
            reference_price=ref_px,
            side=bt_side,
            order_quantity=fill_qty,
            session_volume=quote.traded_volume,
            atr_pct=quote.atr_pct,
        )
        if order.order_type in {PaperOrderType.LIMIT, PaperOrderType.STOP_LIMIT} and order.limit_price is not None:
            if order.side == PaperOrderSide.BUY and fill_px > order.limit_price:
                fill_px = float(order.limit_price)
                slip_cost = round(max(0.0, fill_px - ref_px) * fill_qty, 2)
            elif order.side == PaperOrderSide.SELL and fill_px < order.limit_price:
                fill_px = float(order.limit_price)
                slip_cost = round(max(0.0, ref_px - fill_px) * fill_qty, 2)

        # Apply reused NSE cash-equity TransactionCostModel
        cost_bd = self.cost_model.calculate_costs(
            fill_price=fill_px,
            quantity=fill_qty,
            side=bt_side,
            slippage_cost=slip_cost,
        )

        fill_id = self._next_fill_id(now_ist)
        # Idempotent execution_event_id tied to order + quote timestamp + remaining qty
        exec_evt_id = f"EXEC_{order.order_id}_{quote.timestamp}_{order.filled_quantity}_{fill_qty}"

        fill = PaperFill(
            fill_id=fill_id,
            execution_event_id=exec_evt_id,
            order_id=order.order_id,
            broker_order_id=order.broker_order_id,
            account_id=self.account_id,
            symbol=order.symbol,
            side=order.side,
            quantity=fill_qty,
            reference_price=ref_px,
            fill_price=fill_px,
            slippage_bps=eff_bps,
            slippage_amount=slip_cost,
            slippage_model=self.config.slippage_config.model_type,
            is_gap_through=is_gap,
            execution_reason=reason,
            queue_priority_assumed=queue_assumed,
            liquidity_note=liquidity_note,
            cost_breakdown=cost_bd,
            cost_effective_date=self.config.cost_effective_date,
            realized_pnl=0.0,  # Populated deterministically by PaperPortfolioManager on SELL fill
            market_source=quote.source,
            market_timestamp=quote.timestamp,
            fill_timestamp=now_ist.isoformat(),
        )
        return fill, new_trig, trig_ts, events

