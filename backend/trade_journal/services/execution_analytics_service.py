"""
Execution Analytics Engine for PS-06 Trade Journal.
Computes actual fill-weighted execution prices, itemized PS-03 transaction costs
(zero double-counting), order completion/fill/rejection statistics, fill duration,
and strictly non-look-ahead slippage metrics against valid pre-execution references.
"""

from datetime import datetime
from typing import Dict, List, Optional

from backend.paper_trading.schemas.fill_schema import PaperFill
from backend.paper_trading.schemas.order_schema import PaperOrder, PaperOrderSide, PaperOrderStatus
from backend.trade_journal.config import TradeJournalConfig
from backend.trade_journal.schemas import (
    ItemizedCosts,
    OrderExecutionSummary,
    OriginalTradePlanSnapshot,
    TradeExecutionAnalytics,
)
from backend.trade_journal.services.source_loader import AccountSourceBundle, JournalSourceLoader
from backend.trade_journal.services.trade_discovery_service import DiscoveredEpisode
from backend.utils.helpers import MARKET_TZ


def _parse_dt(ts: Optional[str]) -> Optional[datetime]:
    if not ts:
        return None
    try:
        dt = datetime.fromisoformat(ts)
        if dt.tzinfo is None:
            dt = MARKET_TZ.localize(dt)
        return dt.astimezone(MARKET_TZ)
    except Exception:
        return None


class ExecutionAnalyticsService:
    """Computes order-level and trade-level execution quality metrics."""

    def __init__(self, config: Optional[TradeJournalConfig] = None):
        self.config = config or TradeJournalConfig()

    @staticmethod
    def _aggregate_costs(fills: List[PaperFill]) -> ItemizedCosts:
        brok = stt = exch = sebi = gst = stamp = tot = 0.0
        for f in fills:
            cb = f.cost_breakdown
            brok += float(getattr(cb, "brokerage", 0.0) or 0.0)
            stt += float(getattr(cb, "stt", 0.0) or 0.0)
            exch += float(getattr(cb, "exchange_txn_charge", 0.0) or 0.0)
            sebi += float(getattr(cb, "sebi_charge", 0.0) or 0.0)
            gst += float(getattr(cb, "gst", 0.0) or 0.0)
            stamp += float(getattr(cb, "stamp_duty", 0.0) or 0.0)
            tot += float(getattr(cb, "total_transaction_cost", 0.0) or 0.0)
        return ItemizedCosts(
            brokerage=round(brok, 2),
            stt=round(stt, 2),
            exchange_txn_charge=round(exch, 2),
            sebi_charge=round(sebi, 2),
            gst=round(gst, 2),
            stamp_duty=round(stamp, 2),
            total_transaction_cost=round(tot, 2),
            is_estimated=False,
        )

    def _resolve_valid_reference(
        self,
        order: PaperOrder,
        order_fills: List[PaperFill],
        plan: OriginalTradePlanSnapshot,
        bundle: AccountSourceBundle,
    ) -> tuple[Optional[float], str, Optional[str], bool]:
        """
        Determine a strictly valid, non-look-ahead reference price before/at order execution.
        Returns `(price, ref_type, ref_timestamp, is_valid)`.
        """
        ref_cutoff = (
            order_fills[0].fill_timestamp
            if order_fills
            else (order.submitted_at or order.accepted_at)
        )
        max_age = self.config.execution_analytics.max_reference_age_seconds

        # 1. Check PS-04 market observation strictly <= execution time
        ps04_list = bundle.ps04_quotes_by_symbol.get(order.symbol, [])
        q = JournalSourceLoader.find_latest_ps04_quote_at_or_before(ps04_list, ref_cutoff)
        if q is not None and q.last_price is not None and q.last_price > 0 and not q.is_stale:
            q_dt = _parse_dt(q.event_timestamp)
            cut_dt = _parse_dt(ref_cutoff)
            if q_dt is not None and cut_dt is not None and (cut_dt - q_dt).total_seconds() <= max_age:
                return float(q.last_price), "PS04_OBSERVATION", q.event_timestamp, True

        # 2. Check fill.reference_price only if market_source is valid (non-stale/non-missing) and timestamps valid
        if order_fills:
            f0 = order_fills[0]
            f_ref = float(f0.reference_price or 0.0)
            mkt_src = (f0.market_source or "").upper()
            if f_ref > 0 and "STALE" not in mkt_src and "MISSING" not in mkt_src and "INVALID" not in mkt_src:
                m_dt = _parse_dt(f0.market_timestamp)
                f_dt = _parse_dt(f0.fill_timestamp)
                if m_dt is not None and f_dt is not None and m_dt <= f_dt and (f_dt - m_dt).total_seconds() <= max_age:
                    return f_ref, "FILL_REFERENCE", f0.market_timestamp, True

        # 3. Check order reference metadata or original planned entry
        meta_ref = order.execution_metadata.get("reference_price") if order.execution_metadata else None
        if meta_ref is not None and float(meta_ref) > 0:
            return float(meta_ref), "ORDER_REFERENCE", order.submitted_at, True

        side_val = order.side.value if hasattr(order.side, "value") else str(order.side)
        if side_val == PaperOrderSide.BUY.value and plan.planned_entry is not None and plan.planned_entry > 0:
            return float(plan.planned_entry), "PLANNED_ENTRY", plan.planning_timestamp, True

        return None, "UNAVAILABLE", None, False

    def analyze_episode(
        self,
        ep: DiscoveredEpisode,
        plan: OriginalTradePlanSnapshot,
        bundle: AccountSourceBundle,
    ) -> TradeExecutionAnalytics:
        fills_by_order: Dict[str, List[PaperFill]] = {}
        for f in ep.fills:
            fills_by_order.setdefault(f.order_id, []).append(f)

        order_summaries: List[OrderExecutionSummary] = []
        partial_cnt = rej_cnt = canc_cnt = exp_cnt = 0
        durations: List[float] = []
        entry_bps_weighted: List[tuple[float, int]] = []
        exit_bps_weighted: List[tuple[float, int]] = []
        total_slip_cost = 0.0
        any_valid_slip = False
        buy_notional = 0.0
        buy_qty = 0
        sell_notional = 0.0
        sell_qty = 0

        for o in sorted(ep.orders, key=lambda x: (x.submitted_at, x.order_id)):
            o_fills = sorted(fills_by_order.get(o.order_id, []), key=lambda f: (f.fill_timestamp, f.fill_id))
            st_val = o.order_status.value if hasattr(o.order_status, "value") else str(o.order_status)
            side_val = o.side.value if hasattr(o.side, "value") else str(o.side)
            type_val = o.order_type.value if hasattr(o.order_type, "value") else str(o.order_type)

            if st_val == PaperOrderStatus.PARTIALLY_FILLED.value or (len(o_fills) > 1 and sum(x.quantity for x in o_fills) <= o.quantity):
                if o.filled_quantity < o.quantity and o.filled_quantity > 0:
                    partial_cnt += 1
            if st_val in {PaperOrderStatus.REJECTED.value, PaperOrderStatus.RISK_REJECTED.value, PaperOrderStatus.BROKER_REJECTED.value}:
                rej_cnt += 1
            elif st_val == PaperOrderStatus.CANCELLED.value:
                canc_cnt += 1
            elif st_val == PaperOrderStatus.EXPIRED.value:
                exp_cnt += 1

            filled_q = sum(int(f.quantity) for f in o_fills)
            avg_fill: Optional[float] = None
            if filled_q > 0:
                notional = sum(float(f.fill_price) * int(f.quantity) for f in o_fills)
                avg_fill = round(notional / filled_q, 4)
                if side_val == PaperOrderSide.BUY.value:
                    buy_notional += notional
                    buy_qty += filled_q
                else:
                    sell_notional += notional
                    sell_qty += filled_q

            costs = self._aggregate_costs(o_fills)

            # Duration
            dur_sec: Optional[float] = None
            sub_dt = _parse_dt(o.submitted_at)
            end_dt = _parse_dt(o.completed_at or (o_fills[-1].fill_timestamp if o_fills else None))
            if sub_dt is not None and end_dt is not None and o_fills:
                dur_sec = round(max(0.0, (end_dt - sub_dt).total_seconds()), 2)
                durations.append(dur_sec)

            # Slippage against strictly time-valid reference
            ref_px, ref_type, ref_ts, ref_valid = self._resolve_valid_reference(o, o_fills, plan, bundle)
            slip_ps: Optional[float] = None
            slip_amt: Optional[float] = None
            slip_bps: Optional[float] = None
            improved = False

            if self.config.execution_analytics.calculate_slippage and avg_fill is not None and ref_valid and ref_px and ref_px > 0:
                any_valid_slip = True
                if side_val == PaperOrderSide.BUY.value:
                    slip_ps = round(avg_fill - ref_px, 4)
                else:
                    slip_ps = round(ref_px - avg_fill, 4)
                slip_amt = round(slip_ps * filled_q, 2)
                slip_bps = round((slip_ps / ref_px) * 10000.0, 2)
                improved = slip_ps < 0
                total_slip_cost += slip_amt
                if side_val == PaperOrderSide.BUY.value:
                    entry_bps_weighted.append((slip_bps, filled_q))
                else:
                    exit_bps_weighted.append((slip_bps, filled_q))

            order_summaries.append(
                OrderExecutionSummary(
                    order_id=o.order_id,
                    client_order_id=o.client_order_id,
                    side=side_val,
                    order_type=type_val,
                    order_status=st_val,
                    requested_quantity=int(o.quantity),
                    filled_quantity=int(filled_q),
                    remaining_quantity=int(max(0, o.quantity - filled_q)),
                    limit_price=o.limit_price,
                    trigger_price=o.trigger_price,
                    average_fill_price=avg_fill,
                    reference_price=ref_px,
                    reference_type=ref_type,
                    reference_timestamp=ref_ts,
                    reference_valid=ref_valid,
                    slippage_per_share=slip_ps,
                    slippage_amount=slip_amt,
                    slippage_bps=slip_bps,
                    is_price_improvement=improved,
                    costs=costs,
                    submitted_at=o.submitted_at,
                    first_fill_at=o.first_fill_at or (o_fills[0].fill_timestamp if o_fills else None),
                    completed_at=o.completed_at,
                    fill_duration_seconds=dur_sec,
                    fills_count=len(o_fills),
                    rejection_reason=o.rejection_reason,
                    cancellation_reason=o.cancellation_reason,
                )
            )

        all_costs = self._aggregate_costs(ep.fills)
        avg_entry_px = round(buy_notional / buy_qty, 4) if buy_qty > 0 else None
        avg_exit_px = round(sell_notional / sell_qty, 4) if sell_qty > 0 else None

        def _wavg_bps(pairs: List[tuple[float, int]]) -> Optional[float]:
            tot_q = sum(q for _, q in pairs)
            return round(sum(b * q for b, q in pairs) / tot_q, 2) if tot_q > 0 else None

        filled_ords = sum(1 for osum in order_summaries if osum.filled_quantity > 0)
        comp_rate = round((filled_ords / len(order_summaries)) * 100.0, 2) if order_summaries else None

        return TradeExecutionAnalytics(
            trade_id=ep.trade_id,
            orders_count=len(order_summaries),
            fills_count=len(ep.fills),
            partial_fill_orders_count=partial_cnt,
            rejected_orders_count=rej_cnt,
            cancelled_orders_count=canc_cnt,
            expired_orders_count=exp_cnt,
            avg_entry_price=avg_entry_px,
            avg_exit_price=avg_exit_px,
            total_traded_notional=round(buy_notional + sell_notional, 2),
            avg_entry_slippage_bps=_wavg_bps(entry_bps_weighted),
            avg_exit_slippage_bps=_wavg_bps(exit_bps_weighted),
            total_slippage_cost=round(total_slip_cost, 2),
            slippage_valid=any_valid_slip,
            avg_fill_duration_seconds=round(sum(durations) / len(durations), 2) if durations else None,
            order_completion_rate_pct=comp_rate,
            total_costs=all_costs,
            orders=order_summaries,
        )

