"""
Paper Trading Orchestration Engine for PS-03.
Coordinates session lifecycle, Watchlist + Strategy + Risk evaluation (via TradingOrchestrator),
execution mode governance (SIGNAL_ONLY default, MANUAL, explicitly confirmed AUTOMATED_PAPER),
duplicate signal idempotency, market update processing, reconciliation, and graceful shutdown/recovery.
"""

import hashlib
import uuid
from datetime import datetime
from typing import Dict, List, Optional, Any

from backend.paper_trading.broker.mock_broker import MockBroker
from backend.paper_trading.config.paper_config import PaperExecutionMode, PaperTradingConfig
from backend.paper_trading.market.market_session_manager import MarketSessionManager
from backend.paper_trading.orders.protective_stop_coordinator import ProtectiveStopCoordinator
from backend.paper_trading.risk.paper_risk_adapter import PaperRiskAdapter
from backend.paper_trading.schemas.account_schema import AccountStatus, PaperKillSwitchStatus
from backend.paper_trading.schemas.fill_schema import (
    BrokerEvent,
    BrokerEventType,
    BrokerResponse,
    MarketQuote,
    PaperSignalRecordSchema,
)
from backend.paper_trading.schemas.order_schema import (
    PaperOrder,
    PaperOrderSide,
    PaperOrderType,
    PaperTimeInForce,
)
from backend.paper_trading.analytics.paper_analytics import PaperAnalytics
from backend.trading.trading_orchestrator import TradingOrchestrator
from backend.utils.logger import get_logger

logger = get_logger("paper_trading_engine")


class PaperTradingEngine:
    """Controlled forward paper-trading session engine."""

    def __init__(
        self,
        broker: Optional[MockBroker] = None,
        trading_orchestrator: Optional[TradingOrchestrator] = None,
        trading_config: Optional[PaperTradingConfig] = None,
    ):
        self.broker = broker or MockBroker()
        self.orchestrator = trading_orchestrator or TradingOrchestrator()
        self.config = trading_config or PaperTradingConfig()
        self._active_sessions: Dict[str, Dict[str, Any]] = {}  # account_id -> session metadata

    @staticmethod
    def build_signal_idempotency_key(
        account_id: str,
        trading_date: str,
        symbol: str,
        strategy_id: str,
        trade_plan_id: str,
    ) -> str:
        raw = f"{account_id}|{trading_date}|{symbol}|{strategy_id}|{trade_plan_id}"
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:32]

    def start_session(
        self,
        account_id: str,
        mode: PaperExecutionMode = PaperExecutionMode.SIGNAL_ONLY,
        confirm_automated: bool = False,
        refresh_feed: bool = True,
        as_of: Optional[datetime] = None,
    ) -> Dict[str, Any]:
        """Start or resume a controlled paper trading session with safety preflight checks."""
        now_ist = MarketSessionManager.ensure_ist(as_of)
        now_iso = now_ist.isoformat()
        acc = self.broker.get_account(account_id)
        if acc is None:
            raise KeyError(f"Paper account '{account_id}' not found.")

        if acc.account_status != AccountStatus.ACTIVE:
            raise RuntimeError(f"Cannot start session: account '{account_id}' status is {acc.account_status.value}.")

        if mode == PaperExecutionMode.AUTOMATED_PAPER:
            if self.config.require_explicit_confirm_for_automated and not confirm_automated:
                raise PermissionError(
                    "AUTOMATED_PAPER execution requires explicit confirmation (--confirm / confirm_automated=True)."
                )
            if acc.kill_switch_state == PaperKillSwitchStatus.HALTED:
                raise RuntimeError(
                    f"Cannot start AUTOMATED_PAPER: account '{account_id}' kill switch is HALTED ({acc.kill_switch_reason})."
                )
            rec = self.broker.reconcile_account(account_id, as_of=now_ist)
            if rec.status == "CRITICAL_MISMATCH":
                raise RuntimeError(
                    f"Cannot start AUTOMATED_PAPER: critical reconciliation discrepancies found ({rec.reconciliation_id})."
                )

        if refresh_feed:
            self.broker.market_feed.subscribe_universe()
            self.broker.market_feed.refresh_from_stored_market_data(as_of=now_ist)

        feed_health = self.broker.market_feed.check_health(as_of=now_ist)
        if mode == PaperExecutionMode.AUTOMATED_PAPER and not feed_health.connected:
            raise RuntimeError("Cannot start AUTOMATED_PAPER without a connected market feed.")

        phase = self.broker.session_manager.get_session_phase(now_ist).value
        sess_id = f"PSESS_{account_id}_{now_ist.strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:4].upper()}"
        fp = self.config.build_config_fingerprint(acc.config, data_source=feed_health.source)

        sess_dict: Dict[str, Any] = {
            "session_id": sess_id,
            "account_id": account_id,
            "execution_mode": mode.value,
            "session_status": "RUNNING",
            "session_date": now_ist.strftime("%Y-%m-%d"),
            "market_phase": phase,
            "started_at": now_iso,
            "ended_at": None,
            "last_heartbeat_at": now_iso,
            "signals_generated": 0,
            "orders_submitted": 0,
            "fills_executed": 0,
            "config_fingerprint": fp,
            "notes": f"Started in {mode.value} mode",
        }
        self._active_sessions[account_id] = sess_dict
        self.broker.storage.save_session_record(sess_dict)
        self.broker.storage.save_broker_event(
            BrokerEvent(
                event_id=self.broker._next_event_id(account_id, now_ist),
                account_id=account_id,
                event_type=BrokerEventType.SESSION_STATE_CHANGED,
                timestamp=now_iso,
                details={"session_id": sess_id, "status": "RUNNING", "mode": mode.value},
            )
        )
        return sess_dict

    def _update_session_status(
        self, account_id: str, new_status: str, note: str, as_of: Optional[datetime] = None
    ) -> Dict[str, Any]:
        now_ist = MarketSessionManager.ensure_ist(as_of)
        now_iso = now_ist.isoformat()
        sess = self._active_sessions.get(account_id)
        if not sess:
            persisted = self.broker.storage.load_sessions(account_id, limit=1)
            if not persisted:
                raise RuntimeError(f"No session found for paper account '{account_id}'.")
            sess = dict(persisted[0])

        sess["session_status"] = new_status
        sess["last_heartbeat_at"] = now_iso
        sess["market_phase"] = self.broker.session_manager.get_session_phase(now_ist).value
        if new_status == "STOPPED":
            sess["ended_at"] = now_iso
        sess["notes"] = note
        self._active_sessions[account_id] = sess
        self.broker.storage.save_session_record(sess)
        self.broker.storage.save_broker_event(
            BrokerEvent(
                event_id=self.broker._next_event_id(account_id, now_ist),
                account_id=account_id,
                event_type=BrokerEventType.SESSION_STATE_CHANGED,
                timestamp=now_iso,
                details={"session_id": sess["session_id"], "status": new_status, "note": note},
            )
        )
        return sess

    def pause_session(self, account_id: str, as_of: Optional[datetime] = None) -> Dict[str, Any]:
        return self._update_session_status(account_id, "PAUSED", "Paused by operator", as_of=as_of)

    def resume_session(self, account_id: str, as_of: Optional[datetime] = None) -> Dict[str, Any]:
        return self._update_session_status(account_id, "RUNNING", "Resumed by operator", as_of=as_of)

    def stop_session(self, account_id: str, as_of: Optional[datetime] = None) -> Dict[str, Any]:
        if self.config.enable_eod_day_order_expiry:
            self.broker.expire_due_orders(account_id, as_of=as_of)
        return self._update_session_status(account_id, "STOPPED", "Gracefully stopped", as_of=as_of)

    def run_strategy_cycle(
        self,
        account_id: str,
        trading_date: Optional[str] = None,
        watchlist_id: Optional[str] = None,
        mode: Optional[PaperExecutionMode] = None,
        confirm_automated: bool = False,
        as_of: Optional[datetime] = None,
        watchlist: Optional[Any] = None,
    ) -> Dict[str, Any]:
        """
        Execute Watchlist -> Strategy -> RiskService (via PaperRiskAdapter) for `account_id`.
        - SIGNAL_ONLY: records signals & RiskDecisions without placing orders.
        - AUTOMATED_PAPER: requires explicit confirmation & submits Risk-approved BUY plans to MockBroker.
        """
        now_ist = MarketSessionManager.ensure_ist(as_of)
        now_iso = now_ist.isoformat()
        acc = self.broker.get_account(account_id)
        if acc is None:
            raise KeyError(f"Paper account '{account_id}' not found.")

        sess = self._active_sessions.get(account_id)
        if mode is None:
            mode = PaperExecutionMode(sess["execution_mode"]) if sess else self.config.default_execution_mode

        if mode == PaperExecutionMode.MANUAL:
            return {"status": "SKIPPED_MANUAL_MODE", "signals_saved": 0, "orders_submitted": 0}

        if mode == PaperExecutionMode.AUTOMATED_PAPER:
            if self.config.require_explicit_confirm_for_automated and not confirm_automated:
                raise PermissionError("AUTOMATED_PAPER cycle blocked without explicit confirmation.")
            if not sess or sess.get("session_status") != "RUNNING":
                raise RuntimeError("AUTOMATED_PAPER cycle requires an active RUNNING session.")
            rec = self.broker.reconcile_account(account_id, as_of=now_ist)
            if rec.status == "CRITICAL_MISMATCH":
                raise RuntimeError("AUTOMATED_PAPER cycle halted due to CRITICAL reconciliation mismatch.")

        # Build isolated RiskService for TradingOrchestrator
        risk_adapter = PaperRiskAdapter(acc)
        positions = self.broker.get_positions(account_id)
        t_date = trading_date or now_ist.strftime("%Y-%m-%d")
        init_port = risk_adapter.build_portfolio_state(trading_date=t_date, positions=positions)

        iso_orch = TradingOrchestrator(
            watchlist_builder=self.orchestrator.watchlist_builder,
            strategy_service=self.orchestrator.strategy_service,
            risk_service=risk_adapter.risk_service,
            storage=self.orchestrator.storage,
            market_data_service=self.orchestrator.market_data_service,
            indicator_service=self.orchestrator.indicator_service,
        )
        pipe_res = iso_orch.run_pipeline(
            watchlist=watchlist,
            watchlist_id=watchlist_id,
            trading_date=t_date,
            universe=acc.config.universe,
            strategy_config=acc.config.strategy_config,
            risk_config=risk_adapter.risk_service.config,
            initial_portfolio=init_port,
            save=False,  # Do NOT pollute GLOBAL_PAPER StrategyRun/RiskDecisionRecord tables!
            generate_report=False,
        )

        # Persist isolated PaperSignalRecord & PaperRiskDecisionRecord with strict idempotency
        signals_saved = 0
        duplicates_skipped = 0
        orders_submitted = 0
        submitted_order_ids: List[str] = []
        rejected_order_msgs: List[str] = []

        for prop in pipe_res.final_proposals:
            plan = prop.trade_plan
            dec = prop.risk_decision
            idem_key = self.build_signal_idempotency_key(
                account_id=account_id,
                trading_date=pipe_res.trading_date,
                symbol=plan.symbol,
                strategy_id=plan.strategy_id,
                trade_plan_id=plan.trade_plan_id,
            )

            if self.broker.storage.has_signal_idempotency_key(idem_key):
                duplicates_skipped += 1
                continue

            submitted_oid: Optional[str] = None
            order_was_submitted = False

            if mode == PaperExecutionMode.AUTOMATED_PAPER and prop.is_risk_approved and dec.approved_quantity > 0:
                prot_status = ProtectiveStopCoordinator.get_protection_status(self.broker, account_id)
                if acc.config.block_new_buys_when_unprotected and not prot_status["is_fully_protected"]:
                    unp_syms = [u["symbol"] for u in prot_status["unprotected_positions"]]
                    rejected_order_msgs.append(
                        f"{plan.symbol}: UNPROTECTED_OPEN_POSITION (blocking new BUY while {unp_syms} lack protective stop)"
                    )
                    p_order = None
                else:
                    p_order = PaperOrder(
                        order_id="",
                        client_order_id=f"IDEM_{idem_key}",
                        account_id=account_id,
                        symbol=plan.symbol,
                        exchange="NSE",
                        side=PaperOrderSide.BUY,
                        order_type=PaperOrderType.MARKET,
                        quantity=dec.approved_quantity,
                        time_in_force=PaperTimeInForce.DAY,
                        submitted_at=now_iso,
                        strategy_id=plan.strategy_id,
                        trade_plan_id=plan.trade_plan_id,
                        risk_approval_id=dec.risk_decision_id,
                        planned_stop_loss=plan.stop_loss,
                        planned_target_price=plan.target_price,
                        sector=plan.sector,
                    )
                if p_order is not None:
                    resp = self.broker.submit_order(p_order, as_of=now_ist)
                    if resp.success and resp.order is not None:
                        order_was_submitted = True
                        submitted_oid = resp.order.order_id
                        orders_submitted += 1
                        submitted_order_ids.append(submitted_oid)
                    else:
                        rejected_order_msgs.append(f"{plan.symbol}: {resp.message}")

            sig_schema = PaperSignalRecordSchema(
                idempotency_key=idem_key,
                account_id=account_id,
                trading_date=pipe_res.trading_date,
                symbol=plan.symbol,
                strategy_id=plan.strategy_id,
                signal_id=plan.signal_id,
                trade_plan_id=plan.trade_plan_id,
                execution_mode=mode.value,
                risk_decision=dec.decision.value,
                risk_decision_id=dec.risk_decision_id,
                approved_quantity=dec.approved_quantity,
                approved_capital=dec.approved_capital,
                entry_price=plan.entry_price,
                stop_loss=plan.stop_loss,
                target_price=plan.target_price,
                order_submitted=order_was_submitted,
                order_id=submitted_oid,
                market_regime=pipe_res.market_regime.value,
                rejection_reasons=list(dec.rejection_reasons),
                created_at=now_iso,
            )
            if self.broker.storage.save_signal_and_risk(sig_schema, risk_decision=dec):
                signals_saved += 1

        if sess:
            sess["signals_generated"] = int(sess.get("signals_generated", 0)) + signals_saved
            sess["orders_submitted"] = int(sess.get("orders_submitted", 0)) + orders_submitted
            sess["last_heartbeat_at"] = now_iso
            self.broker.storage.save_session_record(sess)

        return {
            "account_id": account_id,
            "mode": mode.value,
            "trading_date": pipe_res.trading_date,
            "market_regime": pipe_res.market_regime.value,
            "candidates_evaluated": pipe_res.candidates_evaluated,
            "signals_saved": signals_saved,
            "duplicates_skipped": duplicates_skipped,
            "orders_submitted": orders_submitted,
            "submitted_order_ids": submitted_order_ids,
            "rejected_order_msgs": rejected_order_msgs,
        }

    def reconcile_protection(self, account_id: str, as_of: Optional[datetime] = None) -> Dict[str, Any]:
        """Synchronize protective STOP_MARKET orders cleanly (safe across restart recovery)."""
        return ProtectiveStopCoordinator.sync_protective_stops(self.broker, account_id, as_of=as_of)

    def process_market_tick(
        self,
        account_id: str,
        quotes: Dict[str, MarketQuote],
        as_of: Optional[datetime] = None,
        market_regime: str = "UNKNOWN",
    ) -> BrokerResponse:
        now_ist = MarketSessionManager.ensure_ist(as_of)
        resp = self.broker.process_market_update(account_id, quotes, as_of=now_ist, market_regime=market_regime)

        # Sync protective STOP_MARKET orders immediately when fills arrive or positions change
        ProtectiveStopCoordinator.sync_protective_stops(self.broker, account_id, as_of=now_ist)

        # Evaluate isolated kill-switch & persist daily performance snapshot
        acc = self.broker.get_account(account_id)
        if acc:
            snaps = self.broker.storage.load_snapshots(account_id)
            orders = self.broker.get_order_history(account_id)
            fills = self.broker.get_trade_history(account_id)
            positions = self.broker.get_positions(account_id)
            sigs = self.broker.storage.load_signals(account_id)
            s_date = now_ist.strftime("%Y-%m-%d")
            summary = PaperAnalytics.build_comprehensive_summary(
                acc, orders, fills, positions, snaps, signals=sigs, session_date=s_date
            )
            risk_adapter = PaperRiskAdapter(acc)
            daily_pnl = round(summary["ending_equity"] - summary["starting_equity"], 2)
            risk_adapter.evaluate_daily_loss_and_warning(daily_pnl, as_of=now_ist)
            self.broker.storage.save_account(acc)
            self.broker.storage.save_daily_performance(summary)

        sess = self._active_sessions.get(account_id)
        if sess and resp.fills:
            sess["fills_executed"] = int(sess.get("fills_executed", 0)) + len(resp.fills)
            sess["last_heartbeat_at"] = now_ist.isoformat()
            self.broker.storage.save_session_record(sess)

        return resp

    def submit_manual_order(
        self,
        account_id: str,
        symbol: str,
        side: PaperOrderSide,
        quantity: int,
        order_type: PaperOrderType = PaperOrderType.MARKET,
        limit_price: Optional[float] = None,
        trigger_price: Optional[float] = None,
        time_in_force: PaperTimeInForce = PaperTimeInForce.DAY,
        stop_loss: Optional[float] = None,
        target_price: Optional[float] = None,
        client_order_id: Optional[str] = None,
        as_of: Optional[datetime] = None,
    ) -> BrokerResponse:
        """
        Manual order submission path: mandatory RiskService validation for BUY orders
        followed by MockBroker submission.
        """
        now_ist = MarketSessionManager.ensure_ist(as_of)
        now_iso = now_ist.isoformat()
        acc = self.broker.get_account(account_id)
        if acc is None:
            return BrokerResponse(success=False, message=f"Paper account '{account_id}' not found.")

        cid = client_order_id or f"MANUAL_{account_id}_{now_ist.strftime('%Y%m%d_%H%M%S_%f')}_{uuid.uuid4().hex[:4]}"
        risk_app_id: Optional[str] = None

        if side == PaperOrderSide.BUY:
            prot_status = ProtectiveStopCoordinator.get_protection_status(self.broker, account_id)
            if acc.config.block_new_buys_when_unprotected and not prot_status["is_fully_protected"]:
                unp_syms = [u["symbol"] for u in prot_status["unprotected_positions"]]
                return BrokerResponse(
                    success=False,
                    message=f"UNPROTECTED_OPEN_POSITION: Blocking new BUY while {unp_syms} lack protective stop coverage.",
                )
            quote = self.broker.market_feed.get_quote(symbol, as_of=now_ist)
            ref_px = limit_price or (quote.last_price if quote else 0.0)
            if ref_px <= 0:
                return BrokerResponse(success=False, message=f"Cannot run Risk check: no fresh quote/price for {symbol}.")

            from backend.strategy.schemas.signal_schema import TradeDirection
            from backend.strategy.schemas.trade_plan_schema import TradePlan, PlanStatus
            from backend.risk.schemas.risk_schema import RiskDecisionType

            sl = stop_loss if (stop_loss and stop_loss > 0) else round(ref_px * 0.96, 2)
            tgt = target_price if (target_price and target_price > ref_px) else round(ref_px + 2.0 * (ref_px - sl), 2)
            rps = round(max(0.01, ref_px - sl), 4)
            rr = round((tgt - ref_px) / rps, 2)
            t_date = now_ist.strftime("%Y-%m-%d")

            plan = TradePlan(
                trade_plan_id=f"MPLAN_{uuid.uuid4().hex[:10].upper()}",
                signal_id=f"MSIG_{uuid.uuid4().hex[:8].upper()}",
                watchlist_id="MANUAL_ENTRY",
                symbol=symbol,
                strategy_id="MANUAL",
                strategy_name="Manual Operator Order",
                strategy_version="1.0",
                direction=TradeDirection.LONG,
                reference_price=ref_px,
                entry_price=ref_px,
                stop_loss=sl,
                target_price=tgt,
                quantity=quantity,
                risk_per_share=rps,
                potential_reward_per_share=round(tgt - ref_px, 4),
                reward_risk_ratio=rr,
                capital_required=round(quantity * ref_px, 2),
                market_regime="MANUAL",
                created_at=now_iso,
                trading_date=t_date,
                strategy_config_hash="MANUAL",
                plan_status=PlanStatus.VALID,
            )
            risk_adapter = PaperRiskAdapter(acc)
            dec = risk_adapter.evaluate_single_plan(
                plan=plan,
                positions=self.broker.get_positions(account_id),
                as_of=now_ist,
            )
            if dec.decision == RiskDecisionType.REJECTED or dec.approved_quantity <= 0:
                reasons = "; ".join(dec.rejection_reasons) or dec.explanation
                return BrokerResponse(success=False, message=f"RISK_REJECTED: {reasons}")
            # Cap manual buy qty to RiskService approved quantity
            quantity = min(quantity, dec.approved_quantity)
            risk_app_id = dec.risk_decision_id
        else:
            # Release any auto-attached protective stop reservation on explicit SELL exit
            ProtectiveStopCoordinator.release_for_manual_exit(self.broker, account_id, symbol, as_of=now_ist)

        ord_obj = PaperOrder(
            order_id="",
            client_order_id=cid,
            account_id=account_id,
            symbol=symbol,
            exchange="NSE",
            side=side,
            order_type=order_type,
            quantity=quantity,
            limit_price=limit_price,
            trigger_price=trigger_price,
            time_in_force=time_in_force,
            submitted_at=now_iso,
            strategy_id="MANUAL",
            risk_approval_id=risk_app_id,
            planned_stop_loss=stop_loss,
            planned_target_price=target_price,
        )
        return self.broker.submit_order(ord_obj, as_of=now_ist)

