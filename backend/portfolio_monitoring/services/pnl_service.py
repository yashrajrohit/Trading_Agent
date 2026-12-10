"""
P&L & Accounting Integrity Service for PS-05 Portfolio Monitoring Engine.
Strictly observes PS-03 realized P&L, cash, and cost basis without modifying PS-03 ledgers,
computes unrealized/total P&L from PS-04 marks, and verifies the PS-03 balance-sheet invariant.
"""

from typing import List, Optional

from backend.paper_trading.schemas.fill_schema import PaperFill
from backend.portfolio_monitoring.config import PortfolioMonitoringConfig
from backend.portfolio_monitoring.schemas import (
    MonitoredPosition,
    PnLSummary,
    PortfolioSnapshotModel,
    PortfolioStateView,
    PortfolioValuationSummary,
)


class PnLService:
    """Computes Realized, Unrealized, Day, and Total P&L strictly honoring PS-03 accounting."""

    def __init__(self, config: Optional[PortfolioMonitoringConfig] = None):
        self.config = config or PortfolioMonitoringConfig()

    def compute_pnl(
        self,
        state: PortfolioStateView,
        positions: List[MonitoredPosition],
        valuation: PortfolioValuationSummary,
        fills: Optional[List[PaperFill]] = None,
        previous_snapshot: Optional[PortfolioSnapshotModel] = None,
    ) -> PnLSummary:
        total_fees_slippage = 0.0
        if fills:
            total_fees_slippage = round(
                sum(
                    float(getattr(f.cost_breakdown, "total_transaction_cost", 0.0) or 0.0)
                    + float(getattr(f, "slippage_amount", 0.0) or 0.0)
                    for f in fills
                ),
                2,
            )
        else:
            total_fees_slippage = round(
                sum(p.entry_costs_paid + p.exit_costs_paid + p.slippage_paid for p in positions),
                2,
            )

        realized = round(float(state.ps03_realized_pnl), 2)
        initial_cap = float(state.initial_capital)

        if not valuation.valuation_complete or valuation.total_equity is None or valuation.total_market_value is None:
            return PnLSummary(
                account_id=state.account_id,
                initial_capital=initial_cap,
                realized_pnl=realized,
                unrealized_pnl=None,
                total_pnl=None,
                net_return_pct=None,
                total_fees_and_slippage_paid=total_fees_slippage,
                day_pnl=None,
                day_pnl_pct=None,
                day_pnl_basis="UNAVAILABLE",
                accounting_invariant_ok=True,
                accounting_invariant_diff_inr=None,
                invariant_note="Total equity/unrealized P&L deferred because one or more open positions lack valid PS-04 prices.",
                is_provisional=True,
            )

        unrealized = round(sum(float(p.unrealized_pnl or 0.0) for p in positions), 2)
        total_pnl = round(realized + unrealized, 2)
        net_ret_pct = round((total_pnl / initial_cap) * 100.0, 4) if initial_cap > 0 else None

        # Verify exact PS-03 accounting invariant:
        # current_cash + total_market_value == initial_capital + realized_pnl + unrealized_pnl
        lhs_equity = round(state.current_cash + valuation.total_market_value, 2)
        rhs_equity = round(initial_cap + realized + unrealized, 2)
        diff = round(abs(lhs_equity - rhs_equity), 4)
        inv_ok = diff <= self.config.accounting_tolerance_inr
        inv_note = (
            "Balance-sheet invariant verified: cash + market_value == initial_capital + realized + unrealized."
            if inv_ok
            else f"ACCOUNTING INVARIANT MISMATCH: |({lhs_equity:,.2f}) - ({rhs_equity:,.2f})| = ₹{diff:,.4f} > ₹{self.config.accounting_tolerance_inr:.2f}"
        )

        # Day P&L computation (never fabricated when baseline missing)
        day_pnl: Optional[float] = None
        day_pnl_pct: Optional[float] = None
        day_basis = "UNAVAILABLE"

        if not positions:
            if previous_snapshot is not None and previous_snapshot.total_equity is not None:
                day_pnl = round(valuation.total_equity - previous_snapshot.total_equity, 2)
                day_pnl_pct = (
                    round((day_pnl / previous_snapshot.total_equity) * 100.0, 4)
                    if previous_snapshot.total_equity > 0
                    else None
                )
                day_basis = "VS_PREVIOUS_SNAPSHOT"
            else:
                day_pnl = 0.0
                day_pnl_pct = 0.0
                day_basis = "EMPTY_PORTFOLIO"
        elif all(p.intraday_pnl is not None for p in positions):
            day_pnl = round(sum(float(p.intraday_pnl or 0.0) for p in positions), 2)
            day_pnl_pct = round((day_pnl / valuation.total_equity) * 100.0, 4) if valuation.total_equity > 0 else None
            day_basis = "INTRADAY_VS_PREV_CLOSE"
        elif previous_snapshot is not None and previous_snapshot.total_equity is not None:
            day_pnl = round(valuation.total_equity - previous_snapshot.total_equity, 2)
            day_pnl_pct = (
                round((day_pnl / previous_snapshot.total_equity) * 100.0, 4)
                if previous_snapshot.total_equity > 0
                else None
            )
            day_basis = "VS_PREVIOUS_SNAPSHOT"

        return PnLSummary(
            account_id=state.account_id,
            initial_capital=initial_cap,
            realized_pnl=realized,
            unrealized_pnl=unrealized,
            total_pnl=total_pnl,
            net_return_pct=net_ret_pct,
            total_fees_and_slippage_paid=total_fees_slippage,
            day_pnl=day_pnl,
            day_pnl_pct=day_pnl_pct,
            day_pnl_basis=day_basis,
            accounting_invariant_ok=inv_ok,
            accounting_invariant_diff_inr=diff,
            invariant_note=inv_note,
            is_provisional=valuation.is_provisional,
        )
