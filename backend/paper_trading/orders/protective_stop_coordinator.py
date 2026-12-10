"""
Application-Level Protective Stop-Loss Coordinator for PS-03 MockBroker.

MockBroker does not provide native exchange-side bracket/OCO linking; therefore this
coordinator synchronizes protective `SELL STOP_MARKET` orders deterministically around
open BUY fills, partial fills, manual exits, and restart recovery:
  - Covers only filled net long position quantity (never creates short exposure).
  - Avoids duplicate active protective stop orders per symbol.
  - Updates protective stop quantity when additional fills or partial exits occur.
  - Cancels stale/orphaned protective stops when position net_quantity returns to 0.
  - Emits CRITICAL BrokerEvents and blocks new BUY exposure if protection cannot be established.
"""

from datetime import datetime
from typing import Any, Dict, List, Optional

from backend.paper_trading.broker.mock_broker import MockBroker
from backend.paper_trading.market.market_session_manager import MarketSessionManager
from backend.paper_trading.schemas.fill_schema import BrokerEvent, BrokerEventType
from backend.paper_trading.schemas.order_schema import (
    ACTIVE_OPEN_ORDER_STATUSES,
    PaperOrder,
    PaperOrderSide,
    PaperOrderType,
    PaperTimeInForce,
)
from backend.utils.logger import get_logger

logger = get_logger("protective_stop_coordinator")

PROTECTIVE_CLIENT_PREFIX = "PSTOP_"


class ProtectiveStopCoordinator:
    """Deterministic application-level stop-loss guardian for PS-03 MockBroker."""

    @staticmethod
    def _is_protective_stop(order: PaperOrder) -> bool:
        return (
            order.side == PaperOrderSide.SELL
            and order.order_type == PaperOrderType.STOP_MARKET
            and order.client_order_id.startswith(PROTECTIVE_CLIENT_PREFIX)
        )

    @classmethod
    def _active_stops_by_symbol(cls, broker: MockBroker, account_id: str) -> Dict[str, List[PaperOrder]]:
        res: Dict[str, List[PaperOrder]] = {}
        for o in broker.get_open_orders(account_id):
            if cls._is_protective_stop(o) and o.order_status in ACTIVE_OPEN_ORDER_STATUSES:
                res.setdefault(o.symbol, []).append(o)
        return res

    @staticmethod
    def _resolve_stop_trigger_price(
        broker: MockBroker, account_id: str, symbol: str, avg_entry: float
    ) -> Optional[float]:
        """Resolve authoritative planned_stop_loss from originating BUY order metadata."""
        hist = broker.get_order_history(account_id)
        for o in reversed(hist):
            if (
                o.symbol == symbol
                and o.side == PaperOrderSide.BUY
                and o.filled_quantity > 0
                and o.planned_stop_loss is not None
                and o.planned_stop_loss > 0
            ):
                return round(float(o.planned_stop_loss), 2)
        if avg_entry > 0:
            # Conservative fallback only when entry happened without explicit stop metadata
            return None
        return None

    @staticmethod
    def _resolve_strategy_origin(broker: MockBroker, account_id: str, symbol: str) -> tuple[Optional[str], Optional[str], Optional[str]]:
        for o in reversed(broker.get_order_history(account_id)):
            if o.symbol == symbol and o.side == PaperOrderSide.BUY and o.filled_quantity > 0:
                return o.strategy_id, o.trade_plan_id, o.risk_approval_id
        return None, None, None

    @classmethod
    def get_protection_status(cls, broker: MockBroker, account_id: str) -> Dict[str, Any]:
        """Inspect real protective stop coverage across all currently open positions."""
        positions = [p for p in broker.get_positions(account_id) if p.net_quantity > 0]
        stops_map = cls._active_stops_by_symbol(broker, account_id)

        protected: List[Dict[str, Any]] = []
        unprotected: List[Dict[str, Any]] = []
        active_ids: List[str] = []

        for pos in positions:
            stops = stops_map.get(pos.symbol, [])
            covered_qty = sum(s.remaining_quantity for s in stops)
            active_ids.extend(s.order_id for s in stops)
            if covered_qty == pos.net_quantity and len(stops) == 1 and stops[0].trigger_price:
                protected.append(
                    {
                        "symbol": pos.symbol,
                        "position_qty": pos.net_quantity,
                        "stop_order_id": stops[0].order_id,
                        "trigger_price": stops[0].trigger_price,
                        "covered_qty": covered_qty,
                    }
                )
            else:
                unprotected.append(
                    {
                        "symbol": pos.symbol,
                        "position_qty": pos.net_quantity,
                        "covered_qty": covered_qty,
                        "active_stops_count": len(stops),
                        "reason": "MISSING_OR_MISMATCHED_PROTECTIVE_STOP",
                    }
                )

        return {
            "account_id": account_id,
            "positions_count": len(positions),
            "protected_positions": protected,
            "unprotected_positions": unprotected,
            "active_stop_order_ids": active_ids,
            "is_fully_protected": len(unprotected) == 0,
            "limitation_note": "Application-level MockBroker coordinator (native broker OCO unavailable).",
        }

    @classmethod
    def release_for_manual_exit(
        cls,
        broker: MockBroker,
        account_id: str,
        symbol: str,
        as_of: Optional[datetime] = None,
    ) -> int:
        """Cancel active protective stops for `symbol` so an explicit operator SELL can execute cleanly."""
        cancelled = 0
        stops = cls._active_stops_by_symbol(broker, account_id).get(symbol, [])
        for st in stops:
            resp = broker.cancel_order(account_id, st.order_id, reason="RELEASED_FOR_EXPLICIT_SELL_EXIT", as_of=as_of)
            if resp.success:
                cancelled += 1
        return cancelled

    @classmethod
    def sync_protective_stops(
        cls,
        broker: MockBroker,
        account_id: str,
        as_of: Optional[datetime] = None,
    ) -> Dict[str, Any]:
        """
        Synchronize protective SELL STOP_MARKET coverage for all positions in `account_id`:
        - Cancels orphaned protective stops when position qty == 0.
        - Consolidates / replaces mismatched stops when partial or additional fills change qty.
        - Raises CRITICAL BrokerEvent if an open position with planned_stop_loss cannot be protected.
        """
        acc = broker.get_account(account_id)
        if acc is None:
            raise KeyError(f"Paper account '{account_id}' not found.")

        now_ist = MarketSessionManager.ensure_ist(as_of)
        now_iso = now_ist.isoformat()

        positions = {p.symbol: p for p in broker.get_positions(account_id) if p.net_quantity > 0}
        stops_map = cls._active_stops_by_symbol(broker, account_id)

        created_ids: List[str] = []
        updated_ids: List[str] = []
        cancelled_ids: List[str] = []
        critical_alerts: List[str] = []

        # 1. Cancel any active protective stop whose position was closed (qty == 0)
        for sym, stops in stops_map.items():
            if sym not in positions:
                for st in stops:
                    c_resp = broker.cancel_order(
                        account_id, st.order_id, reason="POSITION_CLOSED_STOP_CLEANUP", as_of=now_ist
                    )
                    if c_resp.success:
                        cancelled_ids.append(st.order_id)

        if not acc.config.auto_attach_protective_stops:
            return {
                "enabled": False,
                "created_stop_ids": created_ids,
                "updated_stop_ids": updated_ids,
                "cancelled_stop_ids": cancelled_ids,
                "critical_alerts": critical_alerts,
                "status": cls.get_protection_status(broker, account_id),
            }

        # 2. Ensure exact single STOP_MARKET coverage for each open position
        for sym, pos in positions.items():
            trig_px = cls._resolve_stop_trigger_price(broker, account_id, sym, pos.average_entry_price)
            existing = stops_map.get(sym, [])

            if trig_px is None or trig_px <= 0:
                # No explicit planned stop metadata attached on originating order
                continue

            # Already cleanly covered by exactly 1 stop matching exact quantity & trigger price?
            if (
                len(existing) == 1
                and existing[0].remaining_quantity == pos.net_quantity
                and existing[0].trigger_price is not None
                and abs(float(existing[0].trigger_price) - trig_px) < 0.05
            ):
                continue

            had_existing = len(existing) > 0
            # Cancel any duplicate or differently-sized stops cleanly before placing exact right-sized stop
            for st in existing:
                c_resp = broker.cancel_order(
                    account_id, st.order_id, reason="PROTECTIVE_STOP_RESIZE", as_of=now_ist
                )
                if c_resp.success:
                    cancelled_ids.append(st.order_id)

            # Never request stop quantity > unreserved holdings (strict short-sell prevention)
            fresh_pos = next((p for p in broker.get_positions(account_id) if p.symbol == sym), None)
            avail_to_protect = fresh_pos.unreserved_quantity if fresh_pos else 0
            target_qty = min(pos.net_quantity, avail_to_protect)

            if target_qty <= 0 or target_qty != pos.net_quantity:
                msg = (
                    f"CRITICAL_UNPROTECTED_POSITION: {sym} has net_qty={pos.net_quantity} "
                    f"but only {avail_to_protect} unreserved shares available for protective stop."
                )
                critical_alerts.append(msg)
                broker.storage.save_broker_event(
                    BrokerEvent(
                        event_id=broker._next_event_id(account_id, now_ist),
                        account_id=account_id,
                        event_type=BrokerEventType.PROTECTIVE_STOP_CRITICAL,
                        symbol=sym,
                        severity="CRITICAL",
                        timestamp=now_iso,
                        details={"message": msg, "net_qty": pos.net_quantity, "available_qty": avail_to_protect},
                    )
                )
                continue

            strat_id, plan_id, risk_id = cls._resolve_strategy_origin(broker, account_id, sym)
            seq_idx = len(broker.get_order_history(account_id)) + 1
            cid = f"{PROTECTIVE_CLIENT_PREFIX}{account_id}_{sym}_{target_qty}_{seq_idx}_{now_ist.strftime('%H%M%S%f')}"
            stop_order = PaperOrder(
                order_id="",
                client_order_id=cid[:64],
                account_id=account_id,
                symbol=sym,
                exchange="NSE",
                side=PaperOrderSide.SELL,
                order_type=PaperOrderType.STOP_MARKET,
                quantity=target_qty,
                trigger_price=trig_px,
                time_in_force=PaperTimeInForce.GTC,
                submitted_at=now_iso,
                strategy_id=strat_id,
                trade_plan_id=plan_id,
                risk_approval_id=risk_id,
                planned_stop_loss=trig_px,
                sector=pos.sector,
                execution_metadata={"protective_stop": True, "covered_qty": target_qty, "reason": "AUTO_PROTECTIVE_STOP_MARKET"},
            )
            sub_resp = broker.submit_order(stop_order, as_of=now_ist)
            if sub_resp.success and sub_resp.order is not None:
                oid = sub_resp.order.order_id
                if had_existing:
                    updated_ids.append(oid)
                    ev_t = BrokerEventType.PROTECTIVE_STOP_UPDATED
                else:
                    created_ids.append(oid)
                    ev_t = BrokerEventType.PROTECTIVE_STOP_CREATED
                broker.storage.save_broker_event(
                    BrokerEvent(
                        event_id=broker._next_event_id(account_id, now_ist),
                        account_id=account_id,
                        event_type=ev_t,
                        order_id=oid,
                        symbol=sym,
                        severity="INFO",
                        timestamp=now_iso,
                        details={"quantity": target_qty, "trigger_price": trig_px},
                    )
                )
            else:
                msg = f"CRITICAL_PROTECTIVE_STOP_FAILED: {sym} stop submission rejected ({sub_resp.message})."
                critical_alerts.append(msg)
                broker.storage.save_broker_event(
                    BrokerEvent(
                        event_id=broker._next_event_id(account_id, now_ist),
                        account_id=account_id,
                        event_type=BrokerEventType.PROTECTIVE_STOP_CRITICAL,
                        symbol=sym,
                        severity="CRITICAL",
                        timestamp=now_iso,
                        details={"message": msg, "reason": sub_resp.message},
                    )
                )

        return {
            "enabled": True,
            "created_stop_ids": created_ids,
            "updated_stop_ids": updated_ids,
            "cancelled_stop_ids": cancelled_ids,
            "critical_alerts": critical_alerts,
            "status": cls.get_protection_status(broker, account_id),
        }
