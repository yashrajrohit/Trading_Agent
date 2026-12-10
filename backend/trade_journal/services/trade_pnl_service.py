"""
Trade P&L Engine for PS-06 Trade Journal.
Replays episode fills identically to PS-03 PaperPortfolioManager weighted-average cost
(no cost double-counting!), separates closed realized P&L from open unrealized P&L,
and uses PS-04/PS-03 valid marks for open position valuation.
"""

from typing import Optional

from backend.trade_journal.schemas import TradeExecutionAnalytics, TradePnLSummary
from backend.trade_journal.services.source_loader import AccountSourceBundle, JournalSourceLoader
from backend.trade_journal.services.trade_discovery_service import DiscoveredEpisode


class TradePnLService:
    """Computes exact trade-level realized/unrealized P&L aligned with PS-03 accounting."""

    @staticmethod
    def compute_pnl(
        ep: DiscoveredEpisode,
        execution: TradeExecutionAnalytics,
        bundle: AccountSourceBundle,
        as_of: Optional[str] = None,
    ) -> TradePnLSummary:
        if not ep.fills:
            return TradePnLSummary()

        qty_held = 0
        cost_pool = 0.0
        entry_fee_pool = 0.0
        entry_costs_total = 0.0
        exit_costs_total = 0.0
        entry_notional_total = 0.0
        closed_cost_basis_total = 0.0
        gross_realized = 0.0
        realized_prop_entry_fees = 0.0

        for f in sorted(ep.fills, key=lambda x: (x.fill_timestamp, x.fill_id)):
            side_val = f.side.value if hasattr(f.side, "value") else str(f.side)
            fees = round(float(f.cost_breakdown.total_transaction_cost or 0.0), 2)
            notional = round(float(f.fill_price) * int(f.quantity), 2)

            if side_val == "BUY":
                qty_held += int(f.quantity)
                cost_pool = round(cost_pool + notional, 2)
                entry_notional_total = round(entry_notional_total + notional, 2)
                entry_fee_pool = round(entry_fee_pool + fees, 2)
                entry_costs_total = round(entry_costs_total + fees, 2)
            else:
                exit_costs_total = round(exit_costs_total + fees, 2)
                if qty_held > 0:
                    avg_entry = cost_pool / qty_held
                    sell_qty = min(int(f.quantity), qty_held)
                    prop_entry_fee = round(entry_fee_pool * (sell_qty / qty_held), 2)
                    entry_fee_pool = round(max(0.0, entry_fee_pool - prop_entry_fee), 2)
                    realized_prop_entry_fees = round(realized_prop_entry_fees + prop_entry_fee, 2)

                    gross_leg = round((float(f.fill_price) - avg_entry) * sell_qty, 2)
                    gross_realized = round(gross_realized + gross_leg, 2)
                    closed_cost_basis_total = round(closed_cost_basis_total + (avg_entry * sell_qty), 2)

                    qty_held -= sell_qty
                    cost_pool = round(avg_entry * qty_held, 2)
                else:
                    # Orphan sell fallback
                    gross_realized = round(gross_realized + float(f.realized_pnl or 0.0), 2)

        # Trade-level Net Realized P&L across exited shares includes pro-rata entry + exit costs
        # When fully closed (qty_held == 0), realized_prop_entry_fees == entry_costs_total cleanly!
        applicable_entry_costs = entry_costs_total if qty_held == 0 else realized_prop_entry_fees
        net_realized = round(gross_realized - exit_costs_total - applicable_entry_costs, 2)
        total_costs = round(entry_costs_total + exit_costs_total, 2)

        denom = entry_notional_total if qty_held == 0 else closed_cost_basis_total
        roic_pct = (
            round((net_realized / denom) * 100.0, 2)
            if denom > 0 and ep.closed_qty > 0
            else None
        )

        # Open position unrealized valuation strictly separate from realized P&L
        unrealized: Optional[float] = None
        mark_px: Optional[float] = None
        mark_ts: Optional[str] = None
        mark_stale = False
        total_pnl: Optional[float] = None

        if qty_held > 0:
            # Prefer latest PS-04 observation at or before `as_of` (if given), else latest PS-04 or PS-03 mark
            ps04_quotes = bundle.ps04_quotes_by_symbol.get(ep.symbol, [])
            q = (
                JournalSourceLoader.find_latest_ps04_quote_at_or_before(ps04_quotes, as_of)
                if as_of
                else (ps04_quotes[-1] if ps04_quotes else None)
            )
            if q is not None and q.last_price is not None and q.last_price > 0:
                mark_px = float(q.last_price)
                mark_ts = q.event_timestamp
                mark_stale = bool(q.is_stale)
            else:
                pos = next((p for p in bundle.positions if p.symbol == ep.symbol), None)
                if pos is not None and pos.current_price > 0:
                    mark_px = float(pos.current_price)
                    mark_ts = pos.valuation_timestamp or pos.updated_at
                    mark_stale = bool(pos.is_stale_valuation)

            if mark_px is not None:
                unrealized = round((mark_px * qty_held) - cost_pool, 2)
                total_pnl = round(net_realized + unrealized, 2)
        else:
            total_pnl = net_realized

        return TradePnLSummary(
            gross_realized_pnl=gross_realized,
            net_realized_pnl=net_realized,
            unrealized_pnl=unrealized,
            total_pnl=total_pnl,
            entry_costs=entry_costs_total,
            exit_costs=exit_costs_total,
            total_costs=total_costs,
            total_slippage_cost=execution.total_slippage_cost,
            entry_notional=entry_notional_total,
            return_on_invested_capital_pct=roic_pct,
            open_mark_price=mark_px,
            open_mark_timestamp=mark_ts,
            open_mark_is_stale=mark_stale,
        )

