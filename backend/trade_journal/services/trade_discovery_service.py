"""
Trade Lifecycle Discovery Service for PS-06 Trade Journal Engine.
Groups PS-03 orders and fills into deterministic, non-overlapping trade episodes
respecting account, instrument, position holding cycle (0 -> >0 -> 0 -> >0),
multi-entry/partial-exit scaling, multi-fill orders, and unexecuted terminal orders.
"""

import hashlib
from dataclasses import dataclass, field
from typing import Dict, List, Optional

from backend.paper_trading.schemas.fill_schema import PaperFill
from backend.paper_trading.schemas.order_schema import (
    ACTIVE_OPEN_ORDER_STATUSES,
    PaperOrder,
    PaperOrderSide,
    PaperOrderStatus,
)
from backend.trade_journal.enums import TradeLifecycleStatus
from backend.trade_journal.services.source_loader import AccountSourceBundle


@dataclass
class DiscoveredEpisode:
    """Raw grouped source entities belonging to one deterministic trade episode."""

    trade_id: str
    account_id: str
    symbol: str
    direction: str
    trade_status: TradeLifecycleStatus
    is_executed: bool
    has_open_position: bool
    orders: List[PaperOrder] = field(default_factory=list)
    fills: List[PaperFill] = field(default_factory=list)
    position_id: Optional[str] = None
    total_entered_qty: int = 0
    closed_qty: int = 0
    remaining_qty: int = 0
    entry_timestamp: Optional[str] = None
    exit_timestamp: Optional[str] = None
    anomaly_notes: List[str] = field(default_factory=list)


class TradeDiscoveryService:
    """Deterministic position-episode grouper over authoritative PS-03 records."""

    TERMINAL_UNFILLED = {
        PaperOrderStatus.CANCELLED,
        PaperOrderStatus.REJECTED,
        PaperOrderStatus.RISK_REJECTED,
        PaperOrderStatus.BROKER_REJECTED,
        PaperOrderStatus.EXPIRED,
    }

    @staticmethod
    def build_trade_id(account_id: str, symbol: str, direction: str, anchor_id: str) -> str:
        digest = hashlib.sha256(f"{account_id}|{symbol}|{direction}|{anchor_id}".encode("utf-8")).hexdigest()[:14].upper()
        return f"TRD_{digest}"

    def discover(self, bundle: AccountSourceBundle) -> List[DiscoveredEpisode]:
        """Discover all executed, open, and terminal non-executed episodes for `bundle.account`."""
        account_id = bundle.account.account_id
        orders_by_id: Dict[str, PaperOrder] = {o.order_id: o for o in bundle.orders}
        pos_by_sym = {p.symbol: p for p in bundle.positions}

        # Group fills and orders per symbol
        fills_by_sym: Dict[str, List[PaperFill]] = {}
        for f in bundle.fills:
            fills_by_sym.setdefault(f.symbol, []).append(f)

        orders_by_sym: Dict[str, List[PaperOrder]] = {}
        for o in bundle.orders:
            orders_by_sym.setdefault(o.symbol, []).append(o)

        all_syms = sorted(set(fills_by_sym.keys()) | set(orders_by_sym.keys()))
        episodes: List[DiscoveredEpisode] = []

        for sym in all_syms:
            sym_fills = sorted(fills_by_sym.get(sym, []), key=lambda x: (x.fill_timestamp, x.fill_id))
            sym_orders = sorted(orders_by_sym.get(sym, []), key=lambda x: (x.submitted_at, x.order_id))

            # Build position episodes strictly along running_qty holding boundaries: 0 -> >0 -> 0
            exec_episodes: List[DiscoveredEpisode] = []
            cur_ep: Optional[DiscoveredEpisode] = None
            running_qty = 0
            assigned_order_ids: set = set()

            for f in sym_fills:
                side_val = f.side.value if hasattr(f.side, "value") else str(f.side)
                ord_obj = orders_by_id.get(f.order_id)

                if side_val == PaperOrderSide.BUY.value:
                    if cur_ep is None:
                        anchor = ord_obj.order_id if ord_obj else f.fill_id
                        cur_ep = DiscoveredEpisode(
                            trade_id=self.build_trade_id(account_id, sym, "LONG", anchor),
                            account_id=account_id,
                            symbol=sym,
                            direction="LONG",
                            trade_status=TradeLifecycleStatus.OPEN,
                            is_executed=True,
                            has_open_position=True,
                            entry_timestamp=f.fill_timestamp,
                        )
                        exec_episodes.append(cur_ep)

                    cur_ep.fills.append(f)
                    if ord_obj and ord_obj.order_id not in assigned_order_ids:
                        cur_ep.orders.append(ord_obj)
                        assigned_order_ids.add(ord_obj.order_id)
                    cur_ep.total_entered_qty += int(f.quantity)
                    running_qty += int(f.quantity)
                    cur_ep.remaining_qty = running_qty

                else:  # SELL fill
                    if cur_ep is None or running_qty <= 0:
                        # Anomalous sell without active open long holding -> preserve cleanly under REQUIRES_REVIEW
                        anchor = ord_obj.order_id if ord_obj else f.fill_id
                        anom_ep = DiscoveredEpisode(
                            trade_id=self.build_trade_id(account_id, sym, "LONG", f"ANOM_{anchor}"),
                            account_id=account_id,
                            symbol=sym,
                            direction="LONG",
                            trade_status=TradeLifecycleStatus.REQUIRES_REVIEW,
                            is_executed=True,
                            has_open_position=False,
                            fills=[f],
                            orders=[ord_obj] if ord_obj else [],
                            closed_qty=int(f.quantity),
                            exit_timestamp=f.fill_timestamp,
                            anomaly_notes=[f"Orphan SELL fill {f.fill_id} encountered with running_qty=0."],
                        )
                        if ord_obj:
                            assigned_order_ids.add(ord_obj.order_id)
                        exec_episodes.append(anom_ep)
                        continue

                    cur_ep.fills.append(f)
                    if ord_obj and ord_obj.order_id not in assigned_order_ids:
                        cur_ep.orders.append(ord_obj)
                        assigned_order_ids.add(ord_obj.order_id)

                    if f.quantity > running_qty:
                        cur_ep.anomaly_notes.append(
                            f"SELL fill {f.fill_id} qty {f.quantity} exceeded open holding {running_qty}."
                        )
                        cur_ep.trade_status = TradeLifecycleStatus.REQUIRES_REVIEW

                    cur_ep.closed_qty += int(f.quantity)
                    running_qty = max(0, running_qty - int(f.quantity))
                    cur_ep.remaining_qty = running_qty

                    if running_qty == 0:
                        if cur_ep.trade_status != TradeLifecycleStatus.REQUIRES_REVIEW:
                            cur_ep.trade_status = TradeLifecycleStatus.CLOSED
                        cur_ep.has_open_position = False
                        cur_ep.exit_timestamp = f.fill_timestamp
                        cur_ep = None
                    else:
                        if cur_ep.trade_status != TradeLifecycleStatus.REQUIRES_REVIEW:
                            cur_ep.trade_status = TradeLifecycleStatus.PARTIALLY_CLOSED
                        cur_ep.has_open_position = True

            # Link PS-03 position_id onto the latest open episode (or latest closed if net_qty == 0)
            ps03_pos = pos_by_sym.get(sym)
            if ps03_pos is not None and exec_episodes:
                if cur_ep is not None:
                    cur_ep.position_id = ps03_pos.position_id
                elif exec_episodes[-1].remaining_qty == 0 and ps03_pos.net_quantity == 0:
                    exec_episodes[-1].position_id = ps03_pos.position_id

            # Classify any remaining fills-count==0 orders for this symbol
            for o in sym_orders:
                if o.order_id in assigned_order_ids:
                    continue

                # If order has same trade_plan_id as an existing executed episode OR is an active SELL/ADD-ON within an open episode
                attached = False
                if o.trade_plan_id:
                    for ep in exec_episodes:
                        if any(eo.trade_plan_id == o.trade_plan_id for eo in ep.orders):
                            # Attach active/partially-filled orders of same plan, unless order is terminal unfilled after ep closed
                            if o.order_status not in self.TERMINAL_UNFILLED or ep.has_open_position:
                                ep.orders.append(o)
                                assigned_order_ids.add(o.order_id)
                                attached = True
                                break
                if attached:
                    continue

                if o.order_status in ACTIVE_OPEN_ORDER_STATUSES:
                    # Active SELL waiting on the currently open holding attaches to open episode
                    if (o.side.value if hasattr(o.side, "value") else str(o.side)) == PaperOrderSide.SELL.value and cur_ep is not None:
                        cur_ep.orders.append(o)
                        assigned_order_ids.add(o.order_id)
                        continue

                    ep_status = (
                        TradeLifecycleStatus.PARTIALLY_FILLED
                        if o.order_status == PaperOrderStatus.PARTIALLY_FILLED
                        else TradeLifecycleStatus.ORDER_SUBMITTED
                    )
                    exec_episodes.append(
                        DiscoveredEpisode(
                            trade_id=self.build_trade_id(account_id, sym, "LONG", o.order_id),
                            account_id=account_id,
                            symbol=sym,
                            direction="LONG",
                            trade_status=ep_status,
                            is_executed=o.filled_quantity > 0,
                            has_open_position=o.filled_quantity > 0,
                            orders=[o],
                            total_entered_qty=int(o.filled_quantity),
                            remaining_qty=int(o.filled_quantity),
                        )
                    )
                    assigned_order_ids.add(o.order_id)
                elif o.order_status in self.TERMINAL_UNFILLED:
                    if o.order_status == PaperOrderStatus.CANCELLED:
                        t_stat = TradeLifecycleStatus.CANCELLED
                    elif o.order_status == PaperOrderStatus.EXPIRED:
                        t_stat = TradeLifecycleStatus.EXPIRED
                    else:
                        t_stat = TradeLifecycleStatus.REJECTED

                    exec_episodes.append(
                        DiscoveredEpisode(
                            trade_id=self.build_trade_id(account_id, sym, "LONG", o.order_id),
                            account_id=account_id,
                            symbol=sym,
                            direction="LONG",
                            trade_status=t_stat,
                            is_executed=False,
                            has_open_position=False,
                            orders=[o],
                        )
                    )
                    assigned_order_ids.add(o.order_id)
                else:
                    # CREATED / PENDING_* transient state -> INCOMPLETE
                    exec_episodes.append(
                        DiscoveredEpisode(
                            trade_id=self.build_trade_id(account_id, sym, "LONG", o.order_id),
                            account_id=account_id,
                            symbol=sym,
                            direction="LONG",
                            trade_status=TradeLifecycleStatus.INCOMPLETE,
                            is_executed=False,
                            has_open_position=False,
                            orders=[o],
                        )
                    )
                    assigned_order_ids.add(o.order_id)

            # Check if an open BUY order with 1 partial fill exists while partially closed or OPEN
            for ep in exec_episodes:
                if ep.is_executed and ep.has_open_position:
                    if ep.fills and any(o.order_status == PaperOrderStatus.PARTIALLY_FILLED and ep.closed_qty == 0 for o in ep.orders):
                        ep.trade_status = TradeLifecycleStatus.PARTIALLY_FILLED

            episodes.extend(exec_episodes)

        # Deterministic chronological order across account
        episodes.sort(
            key=lambda e: (
                e.entry_timestamp or (e.orders[0].submitted_at if e.orders else ""),
                e.symbol,
                e.trade_id,
            )
        )
        return episodes

