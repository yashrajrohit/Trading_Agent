"""
Simulated MockBroker Implementation for PS-03 Paper Trading Engine.
Strict zero real-broker connections, zero live-money credentials, and atomic
single-transaction fill + order + position + ledger persistence with rollback safety.
"""

import uuid
from datetime import datetime
from typing import Dict, List, Optional, Set

from backend.backtesting.schemas.portfolio_schema import CorporateActionEvent
from backend.paper_trading.config.paper_config import PaperAccountConfig
from backend.paper_trading.broker.base_broker import BaseBroker
from backend.paper_trading.execution.paper_execution_engine import PaperExecutionEngine
from backend.paper_trading.market.market_feed_adapter import MarketFeedAdapter
from backend.paper_trading.market.market_session_manager import MarketSessionManager
from backend.paper_trading.orders.order_manager import OrderManager
from backend.paper_trading.orders.order_validator import OrderValidator
from backend.paper_trading.portfolio.account_reconciliation import AccountReconciler
from backend.paper_trading.portfolio.paper_portfolio_manager import PaperPortfolioManager
from backend.paper_trading.schemas.account_schema import (
    AccountStatus,
    AccountType,
    PaperAccount,
    PaperKillSwitchStatus,
)
from backend.paper_trading.schemas.fill_schema import (
    BrokerEvent,
    BrokerEventType,
    BrokerResponse,
    MarketQuote,
    PaperFill,
    PaperPosition,
    ReconciliationReport,
)
from backend.paper_trading.schemas.order_schema import (
    OrderModificationRequest,
    PaperOrder,
    PaperOrderSide,
    PaperOrderStatus,
    PaperTimeInForce,
)
from backend.paper_trading.storage.paper_trading_storage import PaperTradingStorage
from backend.utils.logger import get_logger

logger = get_logger("mock_broker")


class _AccountContext:
    """In-memory isolated runtime state for one recovered or created paper account."""

    def __init__(
        self,
        account: PaperAccount,
        order_mgr: OrderManager,
        portfolio_mgr: PaperPortfolioManager,
        exec_engine: PaperExecutionEngine,
        fills: List[PaperFill],
    ):
        self.account = account
        self.order_mgr = order_mgr
        self.portfolio_mgr = portfolio_mgr
        self.exec_engine = exec_engine
        self.fills: List[PaperFill] = fills
        self.reconciliation_halted: bool = False


class MockBroker(BaseBroker):
    """Deterministic simulated Indian equity brokerage for isolated paper accounts."""

    def __init__(
        self,
        storage: Optional[PaperTradingStorage] = None,
        market_feed: Optional[MarketFeedAdapter] = None,
        session_manager: Optional[MarketSessionManager] = None,
    ):
        self.storage = storage or PaperTradingStorage()
        self.market_feed = market_feed or MarketFeedAdapter()
        self.session_manager = session_manager or MarketSessionManager()
        self._accounts: Dict[str, _AccountContext] = {}
        self._evt_seq: int = 0

    def _next_event_id(self, account_id: str, ts: datetime) -> str:
        self._evt_seq += 1
        return f"BEVT_{account_id}_{ts.strftime('%Y%m%d_%H%M%S')}_{self._evt_seq:05d}"

    def _get_or_recover_context(self, account_id: str) -> _AccountContext:
        ctx = self._accounts.get(account_id)
        if ctx is not None:
            return ctx

        acc = self.storage.load_account(account_id)
        if acc is None:
            raise KeyError(f"Paper account '{account_id}' does not exist.")

        orders = self.storage.load_orders(account_id)
        fills = self.storage.load_fills(account_id)
        positions_list = self.storage.load_positions(account_id)
        transactions = self.storage.load_transactions(account_id)

        pos_map = {p.symbol: p for p in positions_list}
        res_info = self.storage.compute_active_reservations_from_orders(account_id, orders, acc.config)

        order_mgr = OrderManager(account_id=account_id, initial_orders=orders)
        port_mgr = PaperPortfolioManager(
            account=acc,
            positions=pos_map,
            transactions=transactions,
            reserved_cash_by_order=res_info["reserved_cash"],
            reserved_sell_by_order=res_info["reserved_sell"],
        )
        exec_eng = PaperExecutionEngine(account_id=account_id, account_config=acc.config)
        exec_eng._fill_seq = len(fills)

        ctx = _AccountContext(acc, order_mgr, port_mgr, exec_eng, fills)

        # Check persisted reconciliation status on recovery
        last_rec = self.storage.load_latest_reconciliation(account_id)
        if last_rec and last_rec.status == "CRITICAL_MISMATCH":
            ctx.reconciliation_halted = True

        self._accounts[account_id] = ctx
        return ctx

    def create_account(
        self,
        account_name: str,
        initial_capital: float = 1_000_000.0,
        account_type: AccountType = AccountType.DEFAULT,
        config: Optional[PaperAccountConfig] = None,
        as_of: Optional[datetime] = None,
    ) -> PaperAccount:
        existing_name = self.storage.load_account_by_name(account_name)
        if existing_name is not None:
            raise ValueError(f"Paper account named '{account_name}' already exists (id={existing_name.account_id}).")

        now_ist = MarketSessionManager.ensure_ist(as_of)
        now_iso = now_ist.isoformat()
        cfg = (config or PaperAccountConfig(initial_capital=initial_capital)).model_copy(
            update={"initial_capital": float(initial_capital)}
        )
        # Ensure RiskService starting_paper_capital matches configured initial_capital
        cfg.risk_config = cfg.risk_config.model_copy(update={"starting_paper_capital": float(initial_capital)})

        slug = "".join(c for c in account_name.lower() if c.isalnum())[:8] or "acct"
        acc_id = f"PACC_{slug}_{uuid.uuid4().hex[:6].upper()}"
        from backend.paper_trading.config.paper_config import PaperTradingConfig
        fp = PaperTradingConfig().build_config_fingerprint(cfg, data_source="PS02_MARKET_DATA")

        account = PaperAccount(
            account_id=acc_id,
            account_name=account_name,
            account_type=account_type,
            account_status=AccountStatus.ACTIVE,
            initial_capital=float(initial_capital),
            current_cash=float(initial_capital),
            available_cash=float(initial_capital),
            reserved_cash=0.0,
            deployed_capital=0.0,
            realized_pnl=0.0,
            unrealized_pnl=0.0,
            total_equity=float(initial_capital),
            buying_power=float(initial_capital),
            config=cfg,
            config_hash=fp["fingerprint_hash"],
            created_at=now_iso,
            updated_at=now_iso,
        )

        order_mgr = OrderManager(account_id=acc_id)
        port_mgr = PaperPortfolioManager(account=account)
        exec_eng = PaperExecutionEngine(account_id=acc_id, account_config=cfg)

        self.storage.save_account(account)
        for tx in port_mgr.transactions:
            self.storage.save_transaction(tx)
        self.storage.save_broker_event(
            BrokerEvent(
                event_id=self._next_event_id(acc_id, now_ist),
                account_id=acc_id,
                event_type=BrokerEventType.ACCOUNT_CREATED,
                timestamp=now_iso,
                details={"account_name": account_name, "initial_capital": initial_capital, "type": account_type.value},
            )
        )
        self._accounts[acc_id] = _AccountContext(account, order_mgr, port_mgr, exec_eng, [])
        logger.info(f"[MockBroker] Created isolated paper account '{account_name}' ({acc_id}) capital=₹{initial_capital:,.2f}")
        return account

    def get_account(self, account_id: str) -> Optional[PaperAccount]:
        try:
            return self._get_or_recover_context(account_id).account
        except KeyError:
            return None

    def set_account_status(self, account_id: str, new_status: AccountStatus, as_of: Optional[datetime] = None) -> PaperAccount:
        ctx = self._get_or_recover_context(account_id)
        ctx.account.account_status = new_status
        ctx.account.updated_at = MarketSessionManager.ensure_ist(as_of).isoformat()
        self.storage.save_account(ctx.account)
        return ctx.account

    def get_balance(self, account_id: str) -> Dict[str, float]:
        acc = self._get_or_recover_context(account_id).account
        return {
            "initial_capital": acc.initial_capital,
            "current_cash": acc.current_cash,
            "available_cash": acc.available_cash,
            "reserved_cash": acc.reserved_cash,
            "deployed_capital": acc.deployed_capital,
            "realized_pnl": acc.realized_pnl,
            "unrealized_pnl": acc.unrealized_pnl,
            "total_equity": acc.total_equity,
            "buying_power": acc.buying_power,
        }

    def get_positions(self, account_id: str) -> List[PaperPosition]:
        return self._get_or_recover_context(account_id).portfolio_mgr.get_open_positions()

    def get_open_orders(self, account_id: str) -> List[PaperOrder]:
        return self._get_or_recover_context(account_id).order_mgr.get_open_orders()

    def get_order_status(self, account_id: str, order_id: str) -> Optional[PaperOrder]:
        return self._get_or_recover_context(account_id).order_mgr.orders.get(order_id)

    def get_order_history(self, account_id: str) -> List[PaperOrder]:
        orders = list(self._get_or_recover_context(account_id).order_mgr.orders.values())
        orders.sort(key=lambda o: (o.submitted_at, o.order_id))
        return orders

    def get_trade_history(self, account_id: str) -> List[PaperFill]:
        return list(self._get_or_recover_context(account_id).fills)

    def submit_order(
        self,
        order: PaperOrder,
        as_of: Optional[datetime] = None,
        valid_symbols: Optional[Set[str]] = None,
    ) -> BrokerResponse:
        """
        Submit a Risk-Engine-approved order into MockBroker.
        Enforces strict OMS transitions, Risk approval requirement for risk-increasing BUY orders,
        HALTED/reconciliation-blocked guards, validation, cash/share reservation, and DB persistence.
        """
        now_ist = MarketSessionManager.ensure_ist(as_of)
        now_iso = now_ist.isoformat()
        ctx = self._get_or_recover_context(order.account_id)
        acc = ctx.account

        # Idempotent client_order_id guard
        dup_order = ctx.order_mgr.get_by_client_id(order.client_order_id)
        if dup_order is not None:
            return BrokerResponse(
                success=False,
                message=f"Duplicate client_order_id '{order.client_order_id}' already maps to {dup_order.order_id}.",
                order=dup_order,
            )

        # Broker-level kill switch & reconciliation freeze check for BUY (risk-increasing) orders
        if order.side == PaperOrderSide.BUY:
            if acc.kill_switch_state == PaperKillSwitchStatus.HALTED:
                return BrokerResponse(
                    success=False,
                    message=f"KILL_SWITCH_HALTED: Account {acc.account_id} rejects new BUY orders ({acc.kill_switch_reason}).",
                )
            if ctx.reconciliation_halted:
                return BrokerResponse(
                    success=False,
                    message=f"RECONCILIATION_CRITICAL_HALT: Account {acc.account_id} has unresolved reconciliation discrepancies.",
                )
            if not order.risk_approval_id:
                return BrokerResponse(
                    success=False,
                    message="MISSING_RISK_APPROVAL: Risk Engine approval (risk_approval_id) is mandatory for BUY orders.",
                )

        # Register in OMS and step through CREATED -> PENDING_VALIDATION -> PENDING_RISK_APPROVAL -> SUBMITTED
        if not order.order_id:
            oid, bid = ctx.order_mgr.next_order_ids(as_of=now_ist)
        else:
            oid = order.order_id
            bid = order.broker_order_id or f"BRK_{acc.account_id}_{len(ctx.order_mgr.orders)+1:06d}"

        if not order.expiry_at:
            exp_at = (
                self.session_manager.compute_gtc_order_expiry(acc.config.execution_config.gtc_max_calendar_days, now_ist)
                if order.time_in_force == PaperTimeInForce.GTC
                else self.session_manager.compute_day_order_expiry(now_ist)
            )
        else:
            exp_at = order.expiry_at

        base_order = order.model_copy(
            update={
                "order_id": oid,
                "broker_order_id": bid,
                "remaining_quantity": order.quantity,
                "order_status": PaperOrderStatus.CREATED,
                "expiry_at": exp_at,
                "submitted_at": order.submitted_at or now_iso,
            }
        )
        reg = ctx.order_mgr.register_order(base_order)
        reg = ctx.order_mgr.transition(reg.order_id, PaperOrderStatus.PENDING_VALIDATION)

        quote = self.market_feed.get_quote(reg.symbol, as_of=now_ist)
        pos = ctx.portfolio_mgr.positions.get(reg.symbol)
        val_res = OrderValidator.validate_new_order(
            order=reg,
            account=acc,
            quote=quote,
            existing_client_order_ids=set(ctx.order_mgr.client_order_ids.keys()) - {reg.client_order_id},
            position=pos,
            valid_symbols=valid_symbols,
            session_manager=self.session_manager,
            as_of=now_ist,
        )

        if not val_res.is_valid:
            rej_msg = "; ".join(val_res.errors)
            rej = ctx.order_mgr.transition(
                reg.order_id,
                PaperOrderStatus.REJECTED,
                rejection_reason=rej_msg,
                completed_at=now_iso,
            )
            self.storage.save_order(rej)
            ev = BrokerEvent(
                event_id=self._next_event_id(acc.account_id, now_ist),
                account_id=acc.account_id,
                event_type=BrokerEventType.ORDER_REJECTED,
                order_id=rej.order_id,
                symbol=rej.symbol,
                severity="WARNING",
                timestamp=now_iso,
                details={"reason": rej_msg},
            )
            self.storage.save_broker_event(ev)
            return BrokerResponse(success=False, message=rej_msg, order=rej, events=[ev])

        reg = ctx.order_mgr.transition(reg.order_id, PaperOrderStatus.PENDING_RISK_APPROVAL)
        if reg.side == PaperOrderSide.BUY and not reg.risk_approval_id:
            r_rej = ctx.order_mgr.transition(
                reg.order_id,
                PaperOrderStatus.RISK_REJECTED,
                rejection_reason="Missing RiskService approval",
                completed_at=now_iso,
            )
            self.storage.save_order(r_rej)
            return BrokerResponse(success=False, message="Missing RiskService approval", order=r_rej)

        reg = ctx.order_mgr.transition(reg.order_id, PaperOrderStatus.SUBMITTED)

        # Reserve cash / shares before broker ACCEPTED
        ref_px = reg.limit_price or (quote.last_price if quote else None)
        ok_res, res_msg = ctx.portfolio_mgr.reserve_for_order(reg, reference_price=ref_px, as_of=now_ist)
        if not ok_res:
            brk_rej = ctx.order_mgr.transition(
                reg.order_id,
                PaperOrderStatus.BROKER_REJECTED,
                rejection_reason=res_msg,
                completed_at=now_iso,
            )
            self.storage.save_order(brk_rej)
            return BrokerResponse(success=False, message=res_msg, order=brk_rej)

        meta = dict(reg.execution_metadata)
        if ref_px is not None:
            meta["reference_price"] = ref_px
        elig_at = ctx.exec_engine.compute_eligibility_timestamp(now_iso)
        accepted = ctx.order_mgr.transition(
            reg.order_id,
            PaperOrderStatus.ACCEPTED,
            accepted_at=now_iso,
            eligible_at=elig_at,
            execution_metadata=meta,
            limit_price=val_res.normalized_limit_price or reg.limit_price,
            trigger_price=val_res.normalized_trigger_price or reg.trigger_price,
        )

        ev = BrokerEvent(
            event_id=self._next_event_id(acc.account_id, now_ist),
            account_id=acc.account_id,
            event_type=BrokerEventType.ORDER_ACCEPTED,
            order_id=accepted.order_id,
            symbol=accepted.symbol,
            timestamp=now_iso,
            details={"eligible_at": elig_at, "order_type": accepted.order_type.value, "qty": accepted.quantity},
        )
        self.storage.save_account(acc)
        self.storage.save_order(accepted)
        if accepted.side == PaperOrderSide.SELL and accepted.symbol in ctx.portfolio_mgr.positions:
            self.storage.save_position(ctx.portfolio_mgr.positions[accepted.symbol])
        self.storage.save_broker_event(ev)

        return BrokerResponse(success=True, message=f"Order {accepted.order_id} ACCEPTED.", order=accepted, events=[ev])

    def modify_order(
        self,
        account_id: str,
        order_id: str,
        modification: OrderModificationRequest,
        as_of: Optional[datetime] = None,
    ) -> BrokerResponse:
        now_ist = MarketSessionManager.ensure_ist(as_of)
        ctx = self._get_or_recover_context(account_id)
        acc = ctx.account
        before = ctx.order_mgr.orders.get(order_id)
        if before is None:
            return BrokerResponse(success=False, message=f"Order {order_id} not found.")

        ok, msg, modified = ctx.order_mgr.modify_order(
            order_id,
            modification,
            tick_size=acc.config.execution_config.default_tick_size,
            decimals=acc.config.execution_config.price_precision_decimals,
        )
        if not ok or modified is None:
            return BrokerResponse(success=False, message=msg, order=modified)

        # Re-adjust cash/share reservation atomically
        ctx.portfolio_mgr.release_order_reservation(order_id, as_of=now_ist)
        quote = self.market_feed.get_quote(modified.symbol, as_of=now_ist)
        ref_px = modified.limit_price or (quote.last_price if quote else before.execution_metadata.get("reference_price"))
        res_ok, res_msg = ctx.portfolio_mgr.reserve_for_order(
            modified.model_copy(update={"quantity": modified.remaining_quantity}),
            reference_price=ref_px,
            as_of=now_ist,
        )
        if not res_ok:
            # Roll back order modification if new reservation exceeds funds/shares
            ctx.order_mgr.orders[order_id] = before
            ctx.portfolio_mgr.reserve_for_order(
                before.model_copy(update={"quantity": before.remaining_quantity}),
                reference_price=before.limit_price or ref_px,
                as_of=now_ist,
            )
            return BrokerResponse(success=False, message=f"Modification rejected: {res_msg}", order=before)

        ev = BrokerEvent(
            event_id=self._next_event_id(account_id, now_ist),
            account_id=account_id,
            event_type=BrokerEventType.ORDER_MODIFIED,
            order_id=order_id,
            symbol=modified.symbol,
            timestamp=now_ist.isoformat(),
            details={"reason": modification.reason, "new_qty": modified.quantity, "new_limit": modified.limit_price},
        )
        self.storage.save_account(acc)
        self.storage.save_order(modified)
        self.storage.save_broker_event(ev)
        return BrokerResponse(success=True, message=msg, order=modified, events=[ev])

    def cancel_order(
        self,
        account_id: str,
        order_id: str,
        reason: str = "CANCELLED_BY_USER",
        as_of: Optional[datetime] = None,
    ) -> BrokerResponse:
        now_ist = MarketSessionManager.ensure_ist(as_of)
        ctx = self._get_or_recover_context(account_id)
        ok, msg, cancelled = ctx.order_mgr.cancel_order(order_id, reason=reason, as_of=now_ist)
        if not ok or cancelled is None:
            return BrokerResponse(success=False, message=msg, order=cancelled)

        ctx.portfolio_mgr.release_order_reservation(order_id, as_of=now_ist)
        ev = BrokerEvent(
            event_id=self._next_event_id(account_id, now_ist),
            account_id=account_id,
            event_type=BrokerEventType.ORDER_CANCELLED,
            order_id=order_id,
            symbol=cancelled.symbol,
            timestamp=now_ist.isoformat(),
            details={"reason": reason},
        )
        self.storage.save_account(ctx.account)
        self.storage.save_order(cancelled)
        if cancelled.side == PaperOrderSide.SELL and cancelled.symbol in ctx.portfolio_mgr.positions:
            self.storage.save_position(ctx.portfolio_mgr.positions[cancelled.symbol])
        self.storage.save_broker_event(ev)
        return BrokerResponse(success=True, message=msg, order=cancelled, events=[ev])

    def expire_due_orders(self, account_id: str, as_of: Optional[datetime] = None) -> List[PaperOrder]:
        now_ist = MarketSessionManager.ensure_ist(as_of)
        ctx = self._get_or_recover_context(account_id)
        expired = ctx.order_mgr.expire_due_orders(as_of=now_ist)
        for o in expired:
            ctx.portfolio_mgr.release_order_reservation(o.order_id, as_of=now_ist)
            self.storage.save_order(o)
            self.storage.save_broker_event(
                BrokerEvent(
                    event_id=self._next_event_id(account_id, now_ist),
                    account_id=account_id,
                    event_type=BrokerEventType.ORDER_EXPIRED,
                    order_id=o.order_id,
                    symbol=o.symbol,
                    timestamp=now_ist.isoformat(),
                    details={"expiry_at": o.expiry_at},
                )
            )
        if expired:
            self.storage.save_account(ctx.account)
        return expired

    def process_market_update(
        self,
        account_id: str,
        quotes: Dict[str, MarketQuote],
        as_of: Optional[datetime] = None,
        market_regime: str = "UNKNOWN",
    ) -> BrokerResponse:
        """
        Evaluate open orders against normalized incoming quotes.
        Each simulated fill updates portfolio AND persists atomically to SQLite;
        any persistence error rolls back in-memory state cleanly and halts new BUY risk.
        """
        now_ist = MarketSessionManager.ensure_ist(as_of)
        now_iso = now_ist.isoformat()
        ctx = self._get_or_recover_context(account_id)

        # Feed incoming quotes into adapter cache cleanly
        self.market_feed.push_batch_quotes(list(quotes.values()), as_of=now_ist)

        fills_out: List[PaperFill] = []
        events_out: List[BrokerEvent] = []

        open_orders = ctx.order_mgr.get_open_orders()
        for ord_obj in open_orders:
            q = self.market_feed.get_quote(ord_obj.symbol, as_of=now_ist)
            fill, new_trig, trig_ts, m_evts = ctx.exec_engine.match_order(ord_obj, q, as_of=now_ist)
            events_out.extend(m_evts)

            if new_trig != ord_obj.stop_triggered:
                ord_obj = ord_obj.model_copy(
                    update={"stop_triggered": new_trig, "trigger_recorded_at": trig_ts}
                )
                ctx.order_mgr.orders[ord_obj.order_id] = ord_obj
                self.storage.save_order(ord_obj)

            if fill is None:
                continue

            # Snapshot pre-fill state in case DB commit fails
            acc_backup = ctx.account.model_copy(deep=True)
            ord_backup = ord_obj.model_copy(deep=True)
            pos_before = ctx.portfolio_mgr.positions.get(fill.symbol)
            pos_backup = pos_before.model_copy(deep=True) if pos_before else None
            res_cash_backup = dict(ctx.portfolio_mgr.reserved_cash_by_order)
            res_sell_backup = dict(ctx.portfolio_mgr.reserved_sell_by_order)
            txn_len_backup = len(ctx.portfolio_mgr.transactions)

            try:
                updated_order = ctx.order_mgr.record_fill(
                    ord_obj.order_id, fill.quantity, fill.fill_price, fill.fill_timestamp
                )
                updated_fill, _ = ctx.portfolio_mgr.apply_fill(fill, updated_order)
                tx = ctx.portfolio_mgr.transactions[-1]
                pos_after = ctx.portfolio_mgr.positions.get(fill.symbol)

                ev_type = (
                    BrokerEventType.ORDER_FILLED
                    if updated_order.order_status == PaperOrderStatus.FILLED
                    else BrokerEventType.ORDER_PARTIAL_FILL
                )
                fill_ev = BrokerEvent(
                    event_id=self._next_event_id(account_id, now_ist),
                    account_id=account_id,
                    event_type=ev_type,
                    order_id=updated_order.order_id,
                    symbol=updated_order.symbol,
                    timestamp=fill.fill_timestamp,
                    details={
                        "fill_id": updated_fill.fill_id,
                        "qty": updated_fill.quantity,
                        "price": updated_fill.fill_price,
                        "costs": updated_fill.cost_breakdown.total_transaction_cost,
                    },
                )
                self.storage.save_execution_atomically(
                    account=ctx.account,
                    order=updated_order,
                    fill=updated_fill,
                    position=pos_after,
                    transaction=tx,
                    events=m_evts + [fill_ev],
                )
                ctx.fills.append(updated_fill)
                fills_out.append(updated_fill)
                events_out.append(fill_ev)

            except Exception as exc:
                # Strict persistence safety rollback: never report unpersisted fill!
                ctx.account = acc_backup
                ctx.portfolio_mgr.account = acc_backup
                ctx.order_mgr.orders[ord_backup.order_id] = ord_backup
                if pos_backup is not None:
                    ctx.portfolio_mgr.positions[fill.symbol] = pos_backup
                else:
                    ctx.portfolio_mgr.positions.pop(fill.symbol, None)
                ctx.portfolio_mgr.reserved_cash_by_order = res_cash_backup
                ctx.portfolio_mgr.reserved_sell_by_order = res_sell_backup
                ctx.portfolio_mgr.transactions = ctx.portfolio_mgr.transactions[:txn_len_backup]
                ctx.reconciliation_halted = True
                logger.error(f"[MockBroker] Execution persistence failed and rolled back cleanly: {exc}")
                return BrokerResponse(
                    success=False,
                    message=f"PERSISTENCE_FAILURE_ROLLED_BACK: {exc}",
                    fills=[],
                    events=events_out,
                )

        # Mark-to-market open positions with latest valid quotes
        fresh_quotes = self.market_feed.get_all_quotes(as_of=now_ist)
        snap = ctx.portfolio_mgr.mark_to_market(fresh_quotes, as_of=now_ist, market_regime=market_regime)
        self.storage.save_snapshot(ctx.account, snap, list(ctx.portfolio_mgr.positions.values()))

        return BrokerResponse(
            success=True,
            message=f"Processed {len(quotes)} quotes | fills={len(fills_out)}",
            fills=fills_out,
            events=events_out,
        )

    def apply_corporate_action(
        self,
        account_id: str,
        event: CorporateActionEvent,
        adjustment_basis: str = "unadjusted_with_adj_close",
        as_of: Optional[datetime] = None,
    ) -> str:
        ctx = self._get_or_recover_context(account_id)
        before_len = len(ctx.portfolio_mgr.transactions)
        _, msg = ctx.portfolio_mgr.apply_corporate_action(event, adjustment_basis=adjustment_basis, as_of=as_of)
        self.storage.save_account(ctx.account)
        pos = ctx.portfolio_mgr.positions.get(event.symbol)
        if pos:
            self.storage.save_position(pos)
        for tx in ctx.portfolio_mgr.transactions[before_len:]:
            self.storage.save_transaction(tx)
        return msg

    def reconcile_account(self, account_id: str, as_of: Optional[datetime] = None) -> ReconciliationReport:
        ctx = self._get_or_recover_context(account_id)
        report = AccountReconciler.reconcile(
            account=ctx.account,
            orders=list(ctx.order_mgr.orders.values()),
            fills=ctx.fills,
            positions=list(ctx.portfolio_mgr.positions.values()),
            transactions=ctx.portfolio_mgr.transactions,
            reserved_cash_by_order=ctx.portfolio_mgr.reserved_cash_by_order,
            as_of=as_of,
        )
        self.storage.save_reconciliation(report)
        ctx.reconciliation_halted = (report.status == "CRITICAL_MISMATCH")
        if ctx.reconciliation_halted:
            now_ist = MarketSessionManager.ensure_ist(as_of)
            self.storage.save_broker_event(
                BrokerEvent(
                    event_id=self._next_event_id(account_id, now_ist),
                    account_id=account_id,
                    event_type=BrokerEventType.RECONCILIATION_ISSUE,
                    severity="CRITICAL",
                    timestamp=now_ist.isoformat(),
                    details={"reconciliation_id": report.reconciliation_id, "critical": report.critical_count},
                )
            )
        return report
