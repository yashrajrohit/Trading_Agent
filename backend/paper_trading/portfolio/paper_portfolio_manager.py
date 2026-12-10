"""
Paper Portfolio & Financial Cash Ledger Manager for PS-03.
Maintains strict weighted-average cost basis, cash reservations, long-only sell
quantity reservations, corporate-action adjustments, and exact ledger conservation:
  current_cash + market_value == initial_capital + realized_pnl + unrealized_pnl
"""

from datetime import datetime
from typing import Dict, List, Optional, Tuple

from backend.backtesting.schemas.portfolio_schema import CorporateActionEvent
from backend.paper_trading.config.paper_config import PaperAccountConfig
from backend.paper_trading.market.market_session_manager import MarketSessionManager
from backend.paper_trading.schemas.account_schema import (
    PaperAccount,
    PaperAccountSnapshot,
    PaperTransaction,
    TransactionType,
)
from backend.paper_trading.schemas.fill_schema import (
    MarketQuote,
    PaperClosedTrade,
    PaperFill,
    PaperPosition,
)
from backend.paper_trading.schemas.order_schema import PaperOrder, PaperOrderSide


class PaperPortfolioManager:
    """Authoritative cash, position, and equity accounting manager for a single PaperAccount."""

    def __init__(
        self,
        account: PaperAccount,
        positions: Optional[Dict[str, PaperPosition]] = None,
        transactions: Optional[List[PaperTransaction]] = None,
        closed_trades: Optional[List[PaperClosedTrade]] = None,
        reserved_cash_by_order: Optional[Dict[str, float]] = None,
        reserved_sell_by_order: Optional[Dict[str, Tuple[str, int]]] = None,
    ):
        self.account = account
        self.positions: Dict[str, PaperPosition] = dict(positions or {})
        self.transactions: List[PaperTransaction] = list(transactions or [])
        self.closed_trades: List[PaperClosedTrade] = list(closed_trades or [])
        self.reserved_cash_by_order: Dict[str, float] = dict(reserved_cash_by_order or {})
        self.reserved_sell_by_order: Dict[str, Tuple[str, int]] = dict(reserved_sell_by_order or {})

        # Re-synchronize reserved_sell_quantity deterministically from active open SELL orders on recovery
        if self.positions and self.reserved_sell_by_order is not None:
            sell_totals: Dict[str, int] = {}
            for _, (sym, qty) in self.reserved_sell_by_order.items():
                sell_totals[sym] = sell_totals.get(sym, 0) + qty
            for sym, p in self.positions.items():
                p.reserved_sell_quantity = sell_totals.get(sym, 0)
        self._txn_seq: int = len(self.transactions)
        self._trade_seq: int = len(self.closed_trades)
        self._peak_equity: float = max(account.initial_capital, account.total_equity)
        self._prev_equity: float = account.total_equity

        # Record initial deposit ledger entry if empty
        if not self.transactions:
            self._append_txn(
                txn_type=TransactionType.INITIAL_DEPOSIT,
                cash_delta=account.initial_capital,
                timestamp=account.created_at,
                description=f"Initial capital deposit for paper account '{account.account_name}'",
                realized_pnl_delta=0.0,
            )

    def _append_txn(
        self,
        txn_type: TransactionType,
        cash_delta: float,
        timestamp: str,
        description: str,
        symbol: Optional[str] = None,
        order_id: Optional[str] = None,
        fill_id: Optional[str] = None,
        fees: float = 0.0,
        realized_pnl_delta: float = 0.0,
    ) -> PaperTransaction:
        self._txn_seq += 1
        tx = PaperTransaction(
            transaction_id=f"PTXN_{self.account.account_id}_{self._txn_seq:06d}",
            account_id=self.account.account_id,
            transaction_type=txn_type,
            symbol=symbol,
            order_id=order_id,
            fill_id=fill_id,
            cash_delta=round(cash_delta, 2),
            cash_balance_after=round(self.account.current_cash, 2),
            fees=round(fees, 2),
            realized_pnl_delta=round(realized_pnl_delta, 2),
            timestamp=timestamp,
            description=description,
        )
        self.transactions.append(tx)
        return tx

    def reserve_for_order(
        self,
        order: PaperOrder,
        reference_price: Optional[float] = None,
        as_of: Optional[datetime] = None,
    ) -> Tuple[bool, str]:
        """Reserve cash for BUY order or unreserved position shares for SELL order."""
        now_iso = MarketSessionManager.ensure_ist(as_of).isoformat()
        cfg: PaperAccountConfig = self.account.config

        if order.side == PaperOrderSide.BUY:
            est_px = order.limit_price or reference_price or 0.0
            if est_px <= 0:
                return False, "Missing price estimate for BUY reservation."
            req = round(order.quantity * est_px * (1.0 + cfg.buy_reservation_buffer_pct / 100.0), 2)
            if req > self.account.available_cash + 1e-6:
                return False, f"Insufficient available cash ₹{self.account.available_cash:,.2f} for reservation ₹{req:,.2f}."
            self.reserved_cash_by_order[order.order_id] = req
            self._sync_cash_and_equity(now_iso)
            return True, "OK"

        # SELL side: reserve unreserved holdings
        pos = self.positions.get(order.symbol)
        if not pos or order.quantity > pos.unreserved_quantity:
            avail_qty = pos.unreserved_quantity if pos else 0
            return False, f"Insufficient unreserved shares ({avail_qty}) for SELL quantity {order.quantity}."
        pos.reserved_sell_quantity += order.quantity
        pos.updated_at = now_iso
        self.reserved_sell_by_order[order.order_id] = (order.symbol, order.quantity)
        return True, "OK"

    def release_order_reservation(self, order_id: str, as_of: Optional[datetime] = None) -> None:
        now_iso = MarketSessionManager.ensure_ist(as_of).isoformat()
        changed = False
        if order_id in self.reserved_cash_by_order:
            self.reserved_cash_by_order.pop(order_id, None)
            changed = True
        if order_id in self.reserved_sell_by_order:
            sym, qty = self.reserved_sell_by_order.pop(order_id)
            pos = self.positions.get(sym)
            if pos:
                pos.reserved_sell_quantity = max(0, pos.reserved_sell_quantity - qty)
                pos.updated_at = now_iso
        if changed:
            self._sync_cash_and_equity(now_iso)

    def apply_fill(
        self,
        fill: PaperFill,
        updated_order: PaperOrder,
    ) -> Tuple[PaperFill, Optional[PaperClosedTrade]]:
        """
        Apply confirmed PaperFill atomically using weighted-average acquisition cost.
        Returns (updated_fill_with_realized_pnl, optional_closed_trade).
        """
        ts = fill.fill_timestamp
        fees = round(fill.cost_breakdown.total_transaction_cost, 2)
        notional = round(fill.fill_price * fill.quantity, 2)
        closed_trade: Optional[PaperClosedTrade] = None

        if fill.side == PaperOrderSide.BUY:
            total_debit = round(notional + fees, 2)
            if total_debit > self.account.current_cash + 1e-6:
                raise ValueError(
                    f"Cash overdraft prevented for {fill.order_id}: debit ₹{total_debit:,.2f} > cash ₹{self.account.current_cash:,.2f}"
                )

            self.account.current_cash = round(self.account.current_cash - total_debit, 2)
            # Expense buy-side transaction cost in realized_pnl immediately so accounting identity holds cleanly:
            # current_cash + market_value == initial_capital + realized_pnl + unrealized_pnl
            self.account.realized_pnl = round(self.account.realized_pnl - fees, 2)

            # Update BUY cash reservation
            if updated_order.remaining_quantity == 0:
                self.reserved_cash_by_order.pop(updated_order.order_id, None)
            elif updated_order.order_id in self.reserved_cash_by_order:
                est_px = updated_order.limit_price or fill.fill_price
                self.reserved_cash_by_order[updated_order.order_id] = round(
                    updated_order.remaining_quantity * est_px * (1.0 + self.account.config.buy_reservation_buffer_pct / 100.0),
                    2,
                )

            pos = self.positions.get(fill.symbol)
            if pos is None:
                pos = PaperPosition(
                    position_id=f"PPOS_{self.account.account_id}_{fill.symbol}",
                    account_id=self.account.account_id,
                    symbol=fill.symbol,
                    net_quantity=fill.quantity,
                    average_entry_price=round(fill.fill_price, 4),
                    total_acquisition_cost=notional,
                    current_price=round(fill.fill_price, 4),
                    market_value=notional,
                    unrealized_pnl=0.0,
                    entry_costs_paid=fees,
                    slippage_paid=round(fill.slippage_amount, 2),
                    valuation_source=fill.market_source,
                    valuation_timestamp=fill.market_timestamp,
                    strategy_id=updated_order.strategy_id,
                    sector=updated_order.sector,
                    entry_timestamp=ts,
                    updated_at=ts,
                )
                self.positions[fill.symbol] = pos
            else:
                new_qty = pos.net_quantity + fill.quantity
                new_cost = round(pos.total_acquisition_cost + notional, 2)
                pos.net_quantity = new_qty
                pos.total_acquisition_cost = new_cost
                pos.average_entry_price = round(new_cost / new_qty, 4) if new_qty > 0 else 0.0
                pos.current_price = round(fill.fill_price, 4)
                pos.market_value = round(new_qty * pos.current_price, 2)
                pos.unrealized_pnl = round(pos.market_value - pos.total_acquisition_cost, 2)
                pos.entry_costs_paid = round(pos.entry_costs_paid + fees, 2)
                pos.slippage_paid = round(pos.slippage_paid + fill.slippage_amount, 2)
                pos.valuation_source = fill.market_source
                pos.valuation_timestamp = fill.market_timestamp
                pos.updated_at = ts

            self._append_txn(
                txn_type=TransactionType.BUY_FILL,
                cash_delta=-total_debit,
                timestamp=ts,
                description=f"BUY {fill.quantity} {fill.symbol} @ ₹{fill.fill_price:.2f} (fees ₹{fees:.2f})",
                symbol=fill.symbol,
                order_id=fill.order_id,
                fill_id=fill.fill_id,
                fees=fees,
                realized_pnl_delta=-fees,
            )

        else:  # SELL fill (strictly long-only)
            pos = self.positions.get(fill.symbol)
            if pos is None or fill.quantity > pos.net_quantity:
                raise ValueError(f"Short selling prohibited: cannot sell {fill.quantity} {fill.symbol}")

            # Release filled portion of sell reservation
            if updated_order.order_id in self.reserved_sell_by_order:
                sym_res, rem_res = self.reserved_sell_by_order[updated_order.order_id]
                new_res = max(0, rem_res - fill.quantity)
                pos.reserved_sell_quantity = max(0, pos.reserved_sell_quantity - min(fill.quantity, rem_res))
                if updated_order.remaining_quantity == 0 or new_res == 0:
                    self.reserved_sell_by_order.pop(updated_order.order_id, None)
                else:
                    self.reserved_sell_by_order[updated_order.order_id] = (sym_res, new_res)

            net_proceeds = round(notional - fees, 2)
            self.account.current_cash = round(self.account.current_cash + net_proceeds, 2)

            avg_entry = pos.average_entry_price
            gross_pnl = round((fill.fill_price - avg_entry) * fill.quantity, 2)
            sell_realized_delta = round(gross_pnl - fees, 2)
            self.account.realized_pnl = round(self.account.realized_pnl + sell_realized_delta, 2)

            # Pro-rata entry fees attributed to this trade summary for reporting only
            prop_entry_fee = round(pos.entry_costs_paid * (fill.quantity / pos.net_quantity), 2) if pos.net_quantity > 0 else 0.0
            pos.entry_costs_paid = round(max(0.0, pos.entry_costs_paid - prop_entry_fee), 2)
            pos.exit_costs_paid = round(pos.exit_costs_paid + fees, 2)
            pos.slippage_paid = round(pos.slippage_paid + fill.slippage_amount, 2)
            pos.realized_pnl = round(pos.realized_pnl + sell_realized_delta, 2)

            new_qty = pos.net_quantity - fill.quantity
            pos.net_quantity = new_qty
            pos.total_acquisition_cost = round(avg_entry * new_qty, 2)
            pos.current_price = round(fill.fill_price, 4)
            pos.market_value = round(new_qty * pos.current_price, 2)
            pos.unrealized_pnl = round(pos.market_value - pos.total_acquisition_cost, 2)
            pos.updated_at = ts

            fill = fill.model_copy(update={"realized_pnl": sell_realized_delta})
            self._append_txn(
                txn_type=TransactionType.SELL_FILL,
                cash_delta=net_proceeds,
                timestamp=ts,
                description=f"SELL {fill.quantity} {fill.symbol} @ ₹{fill.fill_price:.2f} (realized ₹{sell_realized_delta:+,.2f})",
                symbol=fill.symbol,
                order_id=fill.order_id,
                fill_id=fill.fill_id,
                fees=fees,
                realized_pnl_delta=sell_realized_delta,
            )

            self._trade_seq += 1
            entry_notional = avg_entry * fill.quantity
            total_trade_net = round(gross_pnl - fees - prop_entry_fee, 2)
            ret_pct = round((total_trade_net / entry_notional) * 100.0, 2) if entry_notional > 0 else 0.0
            closed_trade = PaperClosedTrade(
                trade_id=f"PTRD_{self.account.account_id}_{self._trade_seq:05d}",
                account_id=self.account.account_id,
                fill_id=fill.fill_id,
                order_id=fill.order_id,
                symbol=fill.symbol,
                strategy_id=pos.strategy_id or updated_order.strategy_id,
                quantity=fill.quantity,
                entry_price=avg_entry,
                exit_price=fill.fill_price,
                gross_pnl=gross_pnl,
                transaction_cost=round(fees + prop_entry_fee, 2),
                slippage_cost=round(fill.slippage_amount, 2),
                net_pnl=total_trade_net,
                return_pct=ret_pct,
                entry_timestamp=pos.entry_timestamp,
                exit_timestamp=ts,
            )
            self.closed_trades.append(closed_trade)

        self._sync_cash_and_equity(ts)
        return fill, closed_trade

    def apply_corporate_action(
        self,
        event: CorporateActionEvent,
        adjustment_basis: str = "unadjusted_with_adj_close",
        as_of: Optional[datetime] = None,
    ) -> Tuple[float, str]:
        """Apply SPLIT, BONUS, or cash DIVIDEND without double-counting."""
        pos = self.positions.get(event.symbol)
        if not pos or pos.net_quantity <= 0:
            return 0.0, f"No open position in {event.symbol} for corporate action {event.action_type}"

        now_iso = MarketSessionManager.ensure_ist(as_of).isoformat()
        atype = event.action_type.upper()

        if atype in {"SPLIT", "BONUS"} and event.ratio > 0 and event.ratio != 1.0:
            pos.net_quantity = int(round(pos.net_quantity * event.ratio))
            pos.reserved_sell_quantity = int(round(pos.reserved_sell_quantity * event.ratio))
            pos.average_entry_price = round(pos.average_entry_price / event.ratio, 4)
            pos.current_price = round(pos.current_price / event.ratio, 4)
            pos.total_acquisition_cost = round(pos.average_entry_price * pos.net_quantity, 2)
            pos.market_value = round(pos.current_price * pos.net_quantity, 2)
            pos.unrealized_pnl = round(pos.market_value - pos.total_acquisition_cost, 2)
            pos.updated_at = now_iso
            self._append_txn(
                txn_type=TransactionType.CORPORATE_ACTION_ADJUSTMENT,
                cash_delta=0.0,
                timestamp=now_iso,
                description=f"{event.symbol} {atype} ratio={event.ratio} ex_date={event.ex_date}",
                symbol=event.symbol,
            )
            self._sync_cash_and_equity(now_iso)
            return 0.0, f"Applied {atype} ratio={event.ratio} on {event.symbol}"

        if atype == "DIVIDEND" and event.cash_dividend_per_share > 0:
            if adjustment_basis == "adjusted":
                return 0.0, f"Skipped dividend cash for {event.symbol} under adjusted price basis"
            div_cash = round(pos.net_quantity * event.cash_dividend_per_share, 2)
            self.account.current_cash = round(self.account.current_cash + div_cash, 2)
            self.account.realized_pnl = round(self.account.realized_pnl + div_cash, 2)
            pos.realized_pnl = round(pos.realized_pnl + div_cash, 2)
            pos.updated_at = now_iso
            self._append_txn(
                txn_type=TransactionType.DIVIDEND_CREDIT,
                cash_delta=div_cash,
                timestamp=now_iso,
                description=f"{event.symbol} cash dividend +₹{div_cash:.2f} (ex_date={event.ex_date})",
                symbol=event.symbol,
                realized_pnl_delta=div_cash,
            )
            self._sync_cash_and_equity(now_iso)
            return div_cash, f"Credited dividend +₹{div_cash:.2f} for {event.symbol}"

        return 0.0, f"Unsupported corporate action '{event.action_type}' for {event.symbol}"

    def mark_to_market(
        self,
        quotes: Dict[str, MarketQuote],
        as_of: Optional[datetime] = None,
        market_regime: str = "UNKNOWN",
    ) -> PaperAccountSnapshot:
        """Value all open positions using valid fresh quotes, flagging stale ones honestly."""
        now_ist = MarketSessionManager.ensure_ist(as_of)
        now_iso = now_ist.isoformat()
        stale_syms: List[str] = []

        for pos in self.positions.values():
            if pos.net_quantity <= 0:
                pos.market_value = 0.0
                pos.unrealized_pnl = 0.0
                continue
            q = quotes.get(pos.symbol)
            if q is not None and not q.is_stale and q.data_quality != "STALE" and q.last_price > 0:
                pos.current_price = round(float(q.last_price), 4)
                pos.is_stale_valuation = False
                pos.valuation_source = q.source
                pos.valuation_timestamp = q.timestamp
            else:
                pos.is_stale_valuation = True
                stale_syms.append(pos.symbol)
            pos.market_value = round(pos.net_quantity * pos.current_price, 2)
            pos.unrealized_pnl = round(pos.market_value - pos.total_acquisition_cost, 2)
            pos.updated_at = now_iso

        self._sync_cash_and_equity(now_iso)
        self._peak_equity = max(self._peak_equity, self.account.total_equity)
        dd_pct = (
            round(((self.account.total_equity - self._peak_equity) / self._peak_equity) * 100.0, 2)
            if self._peak_equity > 0
            else 0.0
        )
        cum_ret = (
            round(((self.account.total_equity - self.account.initial_capital) / self.account.initial_capital) * 100.0, 2)
            if self.account.initial_capital > 0
            else 0.0
        )
        daily_ret = (
            round(((self.account.total_equity - self._prev_equity) / self._prev_equity) * 100.0, 2)
            if self._prev_equity > 0
            else 0.0
        )
        self._prev_equity = self.account.total_equity

        open_cnt = sum(1 for p in self.positions.values() if p.net_quantity > 0)
        return PaperAccountSnapshot(
            snapshot_id=f"PSNP_{self.account.account_id}_{now_ist.strftime('%Y%m%d_%H%M%S_%f')}",
            account_id=self.account.account_id,
            session_date=now_ist.strftime("%Y-%m-%d"),
            timestamp=now_iso,
            current_cash=self.account.current_cash,
            available_cash=self.account.available_cash,
            reserved_cash=self.account.reserved_cash,
            deployed_capital=self.account.deployed_capital,
            realized_pnl=self.account.realized_pnl,
            unrealized_pnl=self.account.unrealized_pnl,
            total_equity=self.account.total_equity,
            daily_return_pct=daily_ret,
            cumulative_return_pct=cum_ret,
            drawdown_pct=dd_pct,
            open_positions_count=open_cnt,
            stale_position_symbols=sorted(stale_syms),
            market_regime=market_regime,
        )

    def _sync_cash_and_equity(self, updated_at: str) -> None:
        res_cash = round(sum(self.reserved_cash_by_order.values()), 2)
        avail_cash = round(max(0.0, self.account.current_cash - res_cash), 2)
        deployed = round(sum(p.total_acquisition_cost for p in self.positions.values() if p.net_quantity > 0), 2)
        mkt_val = round(sum(p.market_value for p in self.positions.values() if p.net_quantity > 0), 2)
        unreal = round(sum(p.unrealized_pnl for p in self.positions.values() if p.net_quantity > 0), 2)

        self.account.reserved_cash = res_cash
        self.account.available_cash = avail_cash
        self.account.buying_power = avail_cash
        self.account.deployed_capital = deployed
        self.account.unrealized_pnl = unreal
        self.account.total_equity = round(self.account.current_cash + mkt_val, 2)
        self.account.updated_at = updated_at

    def get_open_positions(self) -> List[PaperPosition]:
        return sorted(
            [p for p in self.positions.values() if p.net_quantity > 0],
            key=lambda p: p.symbol,
        )
