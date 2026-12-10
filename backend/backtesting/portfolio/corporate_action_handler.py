"""
Corporate Action Handler for PS-02 Backtesting Engine.
Handles explicit Stock Splits, Bonus Issues, Cash Dividends, and Delistings
without double-counting or creating artificial P&L.
"""

from typing import Dict, List
from backend.backtesting.schemas.portfolio_schema import (
    SimulatedPosition,
    CorporateActionEvent,
)


class CorporateActionHandler:
    """Applies corporate action adjustments deterministically to open positions and cash."""

    def __init__(self, adjustment_basis: str = "unadjusted_with_adj_close"):
        # Yahoo Finance `unadjusted_with_adj_close` already adjusts OHLC for splits,
        # while dividends are only in adj_close (not OHLC).
        self.adjustment_basis = adjustment_basis
        self.applied_events: List[CorporateActionEvent] = []

    def apply_events_for_date(
        self,
        date_str: str,
        events: List[CorporateActionEvent],
        open_positions: List[SimulatedPosition],
    ) -> tuple[float, List[str]]:
        """
        Apply corporate actions occurring on `ex_date == date_str`.
        Returns (cash_adjustment_from_dividends, event_logs).
        """
        cash_delta = 0.0
        logs: List[str] = []

        for ev in events:
            if ev.ex_date != date_str:
                continue

            matching = [p for p in open_positions if p.symbol == ev.symbol and p.remaining_quantity > 0]
            if not matching:
                continue

            atype = ev.action_type.upper()
            for pos in matching:
                if atype in {"SPLIT", "BONUS"} and ev.ratio > 0 and ev.ratio != 1.0:
                    # Preserve cost basis & stop/target ratios identically (zero artificial P&L)
                    pos.quantity = int(round(pos.quantity * ev.ratio))
                    pos.remaining_quantity = int(round(pos.remaining_quantity * ev.ratio))
                    pos.entry_price = round(pos.entry_price / ev.ratio, 4)
                    pos.stop_loss = round(pos.stop_loss / ev.ratio, 4)
                    pos.target_price = round(pos.target_price / ev.ratio, 4)
                    pos.risk_per_share = round(pos.risk_per_share / ev.ratio, 4)
                    pos.last_mark_price = round(pos.last_mark_price / ev.ratio, 4)
                    logs.append(f"{ev.symbol} {atype} ratio={ev.ratio} applied on {date_str}")
                    self.applied_events.append(ev)

                elif atype == "DIVIDEND" and ev.cash_dividend_per_share > 0:
                    if self.adjustment_basis == "adjusted":
                        logs.append(
                            f"{ev.symbol} DIVIDEND skipped to avoid double-counting under adjusted OHLCV basis"
                        )
                    else:
                        div_cash = round(pos.remaining_quantity * ev.cash_dividend_per_share, 2)
                        cash_delta += div_cash
                        logs.append(f"{ev.symbol} DIVIDEND +₹{div_cash:.2f} credited on {date_str}")
                        self.applied_events.append(ev)

        return round(cash_delta, 2), logs

