"""
Portfolio & Cash Ledger Manager for PS-02 Event-Driven Backtesting Engine.
Maintains strict cash conservation, pending-order cash reservation, mark-to-market
equity accounting, stale valuation detection, and daily PortfolioSnapshots.
"""

from typing import Dict, List, Optional, Any
from backend.utils.helpers import clean_numeric
from backend.backtesting.schemas.execution_schema import SimulatedFill, SimulatedOrder, OrderSide
from backend.backtesting.schemas.portfolio_schema import SimulatedPosition, PortfolioSnapshot
from backend.backtesting.schemas.backtest_schema import BacktestDataQualityIssue


class PortfolioManager:
    """Authoritative cash and portfolio equity accounting ledger for backtests."""

    def __init__(self, backtest_id: str, initial_capital: float):
        self.backtest_id = backtest_id
        self.initial_capital = float(initial_capital)
        self.cash: float = float(initial_capital)
        self.reserved_cash_by_order: Dict[str, float] = {}
        self.realized_pnl_cum: float = 0.0
        self.total_dividend_cash: float = 0.0
        self.running_peak_equity: float = float(initial_capital)
        self.prev_session_equity: float = float(initial_capital)
        self.snapshots: List[PortfolioSnapshot] = []
        self._snap_seq = 0

    @property
    def total_reserved_cash(self) -> float:
        return round(sum(self.reserved_cash_by_order.values()), 2)

    @property
    def available_cash(self) -> float:
        return round(max(0.0, self.cash - self.total_reserved_cash), 2)

    def reserve_cash_for_order(self, order: SimulatedOrder, est_cost_buffer_pct: float = 0.25) -> bool:
        """Reserve cash for a pending BUY order so capital is never double-spent."""
        if order.side != OrderSide.BUY:
            return True
        est_px = order.limit_price or float(order.metadata.get("planned_entry_price") or 0.0)
        if est_px <= 0:
            return True
        req = round(order.quantity * est_px * (1.0 + est_cost_buffer_pct / 100.0), 2)
        if req > self.available_cash + 1e-6:
            return False
        self.reserved_cash_by_order[order.order_id] = req
        return True

    def release_order_reservation(self, order_id: str) -> None:
        self.reserved_cash_by_order.pop(order_id, None)

    def apply_entry_fill(self, fill: SimulatedFill, order: SimulatedOrder) -> None:
        """Debit cash on confirmed BUY fill and release remaining reservation if order completed."""
        total_debit = round((fill.fill_price * fill.quantity) + fill.transaction_cost, 2)
        self.cash = round(self.cash - total_debit, 2)
        if order.remaining_quantity == 0:
            self.release_order_reservation(order.order_id)
        else:
            # Adjust reservation down for filled portion
            if order.order_id in self.reserved_cash_by_order:
                est_px = order.limit_price or float(order.metadata.get("planned_entry_price") or fill.fill_price)
                self.reserved_cash_by_order[order.order_id] = round(order.remaining_quantity * est_px, 2)

    def apply_exit_fill(self, fill: SimulatedFill, realized_trade_net_pnl: Optional[float] = None) -> None:
        """Credit cash proceeds net of sell-side costs on confirmed SELL fill."""
        net_proceeds = round((fill.fill_price * fill.quantity) - fill.transaction_cost, 2)
        self.cash = round(self.cash + net_proceeds, 2)
        if realized_trade_net_pnl is not None:
            self.realized_pnl_cum = round(self.realized_pnl_cum + realized_trade_net_pnl, 2)

    def credit_dividend_cash(self, amount: float) -> None:
        if amount > 0:
            self.cash = round(self.cash + amount, 2)
            self.total_dividend_cash = round(self.total_dividend_cash + amount, 2)
            self.realized_pnl_cum = round(self.realized_pnl_cum + amount, 2)

    def mark_to_market_and_snapshot(
        self,
        date_str: str,
        open_positions: List[SimulatedPosition],
        market_bars: Dict[str, Dict[str, Any]],
        market_regime: str = "UNKNOWN",
        dq_issues: Optional[List[BacktestDataQualityIssue]] = None,
    ) -> PortfolioSnapshot:
        """
        Value open positions using closing prices on `date_str`.
        If close is missing, preserve last valid mark price and flag stale valuation.
        """
        invested_cost_basis = 0.0
        market_value = 0.0
        unrealized_pnl = 0.0
        stale_symbols: List[str] = []

        for pos in open_positions:
            if pos.remaining_quantity <= 0:
                continue
            bar = market_bars.get(pos.symbol)
            close_px = clean_numeric(bar.get("close")) if bar else None

            if close_px is not None and close_px > 0:
                pos.last_mark_price = close_px
                pos.is_stale_valuation = False
            else:
                pos.is_stale_valuation = True
                stale_symbols.append(pos.symbol)
                if dq_issues is not None:
                    dq_issues.append(
                        BacktestDataQualityIssue(
                            date=date_str,
                            symbol=pos.symbol,
                            issue_type="STALE_VALUATION",
                            severity="WARNING",
                            details=f"Missing close price on {date_str}; valuing at last valid mark ₹{pos.last_mark_price:.2f}",
                        )
                    )

            mark_px = pos.last_mark_price if pos.last_mark_price > 0 else pos.entry_price
            cost_val = pos.entry_price * pos.remaining_quantity
            mkt_val = mark_px * pos.remaining_quantity
            pos_unrl = (mark_px - pos.entry_price) * pos.remaining_quantity
            pos.unrealized_pnl = round(pos_unrl, 2)

            invested_cost_basis += cost_val
            market_value += mkt_val
            unrealized_pnl += pos_unrl

        total_equity = round(self.cash + market_value, 2)
        daily_pnl = round(total_equity - self.prev_session_equity, 2)
        daily_ret = (
            round((daily_pnl / self.prev_session_equity) * 100.0, 4)
            if self.prev_session_equity > 0
            else 0.0
        )

        if total_equity > self.running_peak_equity:
            self.running_peak_equity = total_equity

        drawdown = (
            round(((total_equity - self.running_peak_equity) / self.running_peak_equity) * 100.0, 4)
            if self.running_peak_equity > 0
            else 0.0
        )
        exposure_pct = round((market_value / total_equity) * 100.0, 2) if total_equity > 0 else 0.0

        self.prev_session_equity = total_equity
        self._snap_seq += 1

        snap = PortfolioSnapshot(
            snapshot_id=f"SNAP_{date_str.replace('-', '')}_{self._snap_seq:05d}",
            backtest_id=self.backtest_id,
            timestamp=date_str,
            cash=round(self.cash, 2),
            reserved_cash=self.total_reserved_cash,
            invested_capital=round(invested_cost_basis, 2),
            market_value=round(market_value, 2),
            realized_pnl=round(self.realized_pnl_cum, 2),
            unrealized_pnl=round(unrealized_pnl, 2),
            total_equity=total_equity,
            daily_pnl=daily_pnl,
            daily_return=daily_ret,
            drawdown=drawdown,
            open_positions=len([p for p in open_positions if p.remaining_quantity > 0]),
            portfolio_exposure=exposure_pct,
            market_regime=market_regime,
            stale_valuation_symbols=stale_symbols,
        )
        self.snapshots.append(snap)
        return snap

