"""
Transactional SQLite & Atomic File Persistence Layer for PS-03 Paper Trading Engine.
Supports full account state recovery across restarts, single-transaction fill+cash+position
persistence, rollback safety, idempotency, and JSON/Markdown/CSV exports.
"""

import json
from pathlib import Path
from typing import Dict, List, Optional, Any
from sqlalchemy import desc

from backend.config.settings import settings
from backend.database.connection import get_db_session
from backend.database.models import (
    PaperAccountRecord,
    PaperOrderRecord,
    PaperFillRecord,
    PaperPositionRecord,
    PaperTransactionRecord,
    PaperAccountSnapshotRecord,
    PaperBrokerEventRecord,
    PaperRiskDecisionRecord,
    PaperSignalRecord,
    PaperExecutionSessionRecord,
    PaperReconciliationRecord,
    PaperDailyPerformanceRecord,
)
from backend.paper_trading.config.paper_config import PaperAccountConfig
from backend.paper_trading.schemas.account_schema import (
    PaperAccount,
    PaperAccountSnapshot,
    PaperTransaction,
    AccountType,
    AccountStatus,
    PaperKillSwitchStatus,
)
from backend.paper_trading.schemas.order_schema import (
    PaperOrder,
    PaperOrderStatus,
    ACTIVE_OPEN_ORDER_STATUSES,
)
from backend.paper_trading.schemas.fill_schema import (
    BrokerEvent,
    PaperFill,
    PaperPosition,
    PaperSignalRecordSchema,
    ReconciliationReport,
)
from backend.risk.schemas.risk_schema import RiskDecision
from backend.utils.helpers import atomic_write
from backend.utils.logger import get_logger

logger = get_logger("paper_trading_storage")


class PaperTradingStorage:
    """Authoritative per-account persistence and restart recovery repository."""

    def __init__(self, paper_dir: Optional[Path] = None):
        self.paper_dir = paper_dir or settings.paper_trading_dir
        self.paper_dir.mkdir(parents=True, exist_ok=True)

    # ------------------------------------------------------------------
    # Accounts
    # ------------------------------------------------------------------
    def save_account(self, account: PaperAccount) -> None:
        with get_db_session() as session:
            self._upsert_account_in_session(session, account)

    @staticmethod
    def _upsert_account_in_session(session, account: PaperAccount) -> None:
        row = session.query(PaperAccountRecord).filter_by(account_id=account.account_id).first()
        if row is None:
            row = PaperAccountRecord(
                account_id=account.account_id,
                account_name=account.account_name,
                created_at=account.created_at,
                initial_capital=account.initial_capital,
                current_cash=account.current_cash,
                available_cash=account.available_cash,
                reserved_cash=account.reserved_cash,
                deployed_capital=account.deployed_capital,
                total_equity=account.total_equity,
                buying_power=account.buying_power,
                config_hash=account.config_hash,
                config_json=account.config.model_dump_json(),
                updated_at=account.updated_at,
            )
            session.add(row)

        row.account_name = account.account_name
        row.account_type = account.account_type.value
        row.account_status = account.account_status.value
        row.universe = account.config.universe
        row.risk_profile = account.config.risk_profile
        row.current_cash = account.current_cash
        row.available_cash = account.available_cash
        row.reserved_cash = account.reserved_cash
        row.deployed_capital = account.deployed_capital
        row.realized_pnl = account.realized_pnl
        row.unrealized_pnl = account.unrealized_pnl
        row.total_equity = account.total_equity
        row.buying_power = account.buying_power
        row.kill_switch_state = account.kill_switch_state.value
        row.kill_switch_reason = account.kill_switch_reason
        row.kill_switch_updated_at = account.kill_switch_updated_at
        row.config_hash = account.config_hash
        row.config_json = account.config.model_dump_json()
        row.updated_at = account.updated_at

    def load_account(self, account_id: str) -> Optional[PaperAccount]:
        with get_db_session() as session:
            row = session.query(PaperAccountRecord).filter_by(account_id=account_id).first()
            if not row:
                return None
            return self._account_from_row(row)

    def load_account_by_name(self, account_name: str) -> Optional[PaperAccount]:
        with get_db_session() as session:
            row = session.query(PaperAccountRecord).filter_by(account_name=account_name).first()
            if not row:
                return None
            return self._account_from_row(row)

    def list_accounts(self) -> List[PaperAccount]:
        with get_db_session() as session:
            rows = session.query(PaperAccountRecord).order_by(PaperAccountRecord.id).all()
            return [self._account_from_row(r) for r in rows]

    @staticmethod
    def _account_from_row(row: PaperAccountRecord) -> PaperAccount:
        cfg = PaperAccountConfig.model_validate_json(row.config_json)
        return PaperAccount(
            account_id=row.account_id,
            account_name=row.account_name,
            account_type=AccountType(row.account_type),
            account_status=AccountStatus(row.account_status),
            initial_capital=row.initial_capital,
            current_cash=row.current_cash,
            available_cash=row.available_cash,
            reserved_cash=row.reserved_cash,
            deployed_capital=row.deployed_capital,
            realized_pnl=row.realized_pnl,
            unrealized_pnl=row.unrealized_pnl,
            total_equity=row.total_equity,
            buying_power=row.buying_power,
            kill_switch_state=PaperKillSwitchStatus(row.kill_switch_state),
            kill_switch_reason=row.kill_switch_reason,
            kill_switch_updated_at=row.kill_switch_updated_at,
            config=cfg,
            config_hash=row.config_hash,
            created_at=row.created_at,
            updated_at=row.updated_at,
        )

    # ------------------------------------------------------------------
    # Orders, Fills, Positions & Cash Ledger Transactions (Atomic!)
    # ------------------------------------------------------------------
    def save_order(self, order: PaperOrder) -> None:
        with get_db_session() as session:
            self._upsert_order_in_session(session, order)

    def save_position(self, pos: PaperPosition) -> None:
        with get_db_session() as session:
            self._upsert_position_in_session(session, pos)

    @staticmethod
    def _upsert_order_in_session(session, order: PaperOrder) -> None:
        row = session.query(PaperOrderRecord).filter_by(order_id=order.order_id).first()
        ts_now = order.completed_at or order.first_fill_at or order.accepted_at or order.submitted_at
        if row is None:
            row = PaperOrderRecord(
                order_id=order.order_id,
                broker_order_id=order.broker_order_id,
                client_order_id=order.client_order_id,
                account_id=order.account_id,
                symbol=order.symbol,
                exchange=order.exchange,
                side=order.side.value,
                order_type=order.order_type.value,
                time_in_force=order.time_in_force.value,
                quantity=order.quantity,
                remaining_quantity=order.remaining_quantity,
                submitted_at=order.submitted_at,
                order_status=order.order_status.value,
                order_json=order.model_dump_json(),
                updated_at=ts_now,
            )
            session.add(row)

        row.broker_order_id = order.broker_order_id
        row.quantity = order.quantity
        row.filled_quantity = order.filled_quantity
        row.remaining_quantity = order.remaining_quantity
        row.limit_price = order.limit_price
        row.trigger_price = order.trigger_price
        row.average_fill_price = order.average_fill_price
        row.order_status = order.order_status.value
        row.stop_triggered = order.stop_triggered
        row.strategy_id = order.strategy_id
        row.trade_plan_id = order.trade_plan_id
        row.risk_approval_id = order.risk_approval_id
        row.accepted_at = order.accepted_at
        row.first_fill_at = order.first_fill_at
        row.completed_at = order.completed_at
        row.expiry_at = order.expiry_at
        row.rejection_reason = order.rejection_reason
        row.cancellation_reason = order.cancellation_reason
        row.order_json = order.model_dump_json()
        row.updated_at = ts_now

    @staticmethod
    def _upsert_position_in_session(session, pos: PaperPosition) -> None:
        row = session.query(PaperPositionRecord).filter_by(position_id=pos.position_id).first()
        if row is None:
            row = PaperPositionRecord(
                position_id=pos.position_id,
                account_id=pos.account_id,
                symbol=pos.symbol,
                entry_timestamp=pos.entry_timestamp,
                position_json=pos.model_dump_json(),
                updated_at=pos.updated_at,
            )
            session.add(row)
        row.net_quantity = pos.net_quantity
        row.reserved_sell_quantity = pos.reserved_sell_quantity
        row.average_entry_price = pos.average_entry_price
        row.total_acquisition_cost = pos.total_acquisition_cost
        row.current_price = pos.current_price
        row.market_value = pos.market_value
        row.unrealized_pnl = pos.unrealized_pnl
        row.realized_pnl = pos.realized_pnl
        row.is_stale_valuation = pos.is_stale_valuation
        row.strategy_id = pos.strategy_id
        row.sector = pos.sector
        row.valuation_timestamp = pos.valuation_timestamp
        row.position_json = pos.model_dump_json()
        row.updated_at = pos.updated_at

    def save_execution_atomically(
        self,
        account: PaperAccount,
        order: PaperOrder,
        fill: PaperFill,
        position: Optional[PaperPosition],
        transaction: PaperTransaction,
        events: Optional[List[BrokerEvent]] = None,
    ) -> None:
        """
        Atomically persist Fill, Order, Position, Cash Ledger Transaction, Account,
        and Broker Events inside a single DB transaction (rolls back completely on error).
        """
        with get_db_session() as session:
            dup = session.query(PaperFillRecord).filter_by(execution_event_id=fill.execution_event_id).first()
            if dup is not None:
                raise ValueError(f"Idempotent fill guard: duplicate execution_event_id '{fill.execution_event_id}'")

            self._upsert_account_in_session(session, account)
            self._upsert_order_in_session(session, order)

            session.add(
                PaperFillRecord(
                    fill_id=fill.fill_id,
                    execution_event_id=fill.execution_event_id,
                    order_id=fill.order_id,
                    broker_order_id=fill.broker_order_id,
                    account_id=fill.account_id,
                    symbol=fill.symbol,
                    side=fill.side.value,
                    quantity=fill.quantity,
                    reference_price=fill.reference_price,
                    fill_price=fill.fill_price,
                    slippage_bps=fill.slippage_bps,
                    slippage_amount=fill.slippage_amount,
                    slippage_model=fill.slippage_model,
                    total_transaction_cost=fill.cost_breakdown.total_transaction_cost,
                    realized_pnl=fill.realized_pnl,
                    market_source=fill.market_source,
                    market_timestamp=fill.market_timestamp,
                    fill_timestamp=fill.fill_timestamp,
                    fill_json=fill.model_dump_json(),
                )
            )

            if position is not None:
                self._upsert_position_in_session(session, position)

            session.add(
                PaperTransactionRecord(
                    transaction_id=transaction.transaction_id,
                    account_id=transaction.account_id,
                    transaction_type=transaction.transaction_type.value,
                    symbol=transaction.symbol,
                    order_id=transaction.order_id,
                    fill_id=transaction.fill_id,
                    cash_delta=transaction.cash_delta,
                    cash_balance_after=transaction.cash_balance_after,
                    fees=transaction.fees,
                    realized_pnl_delta=transaction.realized_pnl_delta,
                    timestamp=transaction.timestamp,
                    description=transaction.description,
                    metadata_json=json.dumps(transaction.metadata, default=str),
                )
            )

            for ev in (events or []):
                self._add_event_in_session(session, ev)

    def save_transaction(self, tx: PaperTransaction) -> None:
        with get_db_session() as session:
            exists = session.query(PaperTransactionRecord).filter_by(transaction_id=tx.transaction_id).first()
            if exists:
                return
            session.add(
                PaperTransactionRecord(
                    transaction_id=tx.transaction_id,
                    account_id=tx.account_id,
                    transaction_type=tx.transaction_type.value,
                    symbol=tx.symbol,
                    order_id=tx.order_id,
                    fill_id=tx.fill_id,
                    cash_delta=tx.cash_delta,
                    cash_balance_after=tx.cash_balance_after,
                    fees=tx.fees,
                    realized_pnl_delta=tx.realized_pnl_delta,
                    timestamp=tx.timestamp,
                    description=tx.description,
                    metadata_json=json.dumps(tx.metadata, default=str),
                )
            )

    def save_broker_event(self, event: BrokerEvent) -> None:
        with get_db_session() as session:
            self._add_event_in_session(session, event)

    @staticmethod
    def _add_event_in_session(session, event: BrokerEvent) -> None:
        exists = session.query(PaperBrokerEventRecord).filter_by(event_id=event.event_id).first()
        if exists:
            return
        session.add(
            PaperBrokerEventRecord(
                event_id=event.event_id,
                account_id=event.account_id,
                event_type=event.event_type.value,
                order_id=event.order_id,
                symbol=event.symbol,
                severity=event.severity,
                timestamp=event.timestamp,
                details_json=json.dumps(event.details, default=str),
            )
        )

    def save_snapshot(self, account: PaperAccount, snap: PaperAccountSnapshot, positions: List[PaperPosition]) -> None:
        with get_db_session() as session:
            self._upsert_account_in_session(session, account)
            for p in positions:
                self._upsert_position_in_session(session, p)
            session.add(
                PaperAccountSnapshotRecord(
                    snapshot_id=snap.snapshot_id,
                    account_id=snap.account_id,
                    session_date=snap.session_date,
                    timestamp=snap.timestamp,
                    current_cash=snap.current_cash,
                    available_cash=snap.available_cash,
                    reserved_cash=snap.reserved_cash,
                    deployed_capital=snap.deployed_capital,
                    realized_pnl=snap.realized_pnl,
                    unrealized_pnl=snap.unrealized_pnl,
                    total_equity=snap.total_equity,
                    daily_return_pct=snap.daily_return_pct,
                    cumulative_return_pct=snap.cumulative_return_pct,
                    drawdown_pct=snap.drawdown_pct,
                    open_positions_count=snap.open_positions_count,
                    market_regime=snap.market_regime,
                    snapshot_json=snap.model_dump_json(),
                )
            )

    def save_signal_and_risk(
        self,
        sig_rec: PaperSignalRecordSchema,
        risk_decision: Optional[RiskDecision] = None,
        signal_payload: Optional[Dict[str, Any]] = None,
    ) -> bool:
        """Persist idempotent signal record & risk decision; returns False if duplicate idempotency_key."""
        with get_db_session() as session:
            existing = session.query(PaperSignalRecord).filter_by(idempotency_key=sig_rec.idempotency_key).first()
            if existing is not None:
                return False

            session.add(
                PaperSignalRecord(
                    idempotency_key=sig_rec.idempotency_key,
                    account_id=sig_rec.account_id,
                    trading_date=sig_rec.trading_date,
                    symbol=sig_rec.symbol,
                    strategy_id=sig_rec.strategy_id,
                    signal_id=sig_rec.signal_id,
                    trade_plan_id=sig_rec.trade_plan_id,
                    execution_mode=sig_rec.execution_mode,
                    risk_decision=sig_rec.risk_decision,
                    order_submitted=sig_rec.order_submitted,
                    order_id=sig_rec.order_id,
                    market_regime=sig_rec.market_regime,
                    signal_json=json.dumps(signal_payload or sig_rec.model_dump(), default=str),
                    created_at=sig_rec.created_at,
                )
            )
            if risk_decision is not None:
                session.add(
                    PaperRiskDecisionRecord(
                        decision_record_id=f"PRDEC_{sig_rec.account_id}_{risk_decision.risk_decision_id}",
                        account_id=sig_rec.account_id,
                        risk_decision_id=risk_decision.risk_decision_id,
                        trade_plan_id=risk_decision.trade_plan_id,
                        signal_id=sig_rec.signal_id,
                        trading_date=sig_rec.trading_date,
                        symbol=risk_decision.symbol,
                        decision=risk_decision.decision.value,
                        approved_quantity=risk_decision.approved_quantity,
                        approved_capital=risk_decision.approved_capital,
                        risk_config_hash=risk_decision.risk_config_hash,
                        decision_json=risk_decision.model_dump_json(),
                        created_at=sig_rec.created_at,
                    )
                )
            return True

    def has_signal_idempotency_key(self, idempotency_key: str) -> bool:
        with get_db_session() as session:
            return session.query(PaperSignalRecord).filter_by(idempotency_key=idempotency_key).first() is not None

    def save_session_record(self, sess_dict: Dict[str, Any]) -> None:
        with get_db_session() as session:
            row = session.query(PaperExecutionSessionRecord).filter_by(session_id=sess_dict["session_id"]).first()
            if row is None:
                row = PaperExecutionSessionRecord(
                    session_id=sess_dict["session_id"],
                    account_id=sess_dict["account_id"],
                    execution_mode=sess_dict["execution_mode"],
                    session_status=sess_dict["session_status"],
                    session_date=sess_dict["session_date"],
                    market_phase=sess_dict["market_phase"],
                    started_at=sess_dict["started_at"],
                    last_heartbeat_at=sess_dict["last_heartbeat_at"],
                    config_fingerprint_json=json.dumps(sess_dict.get("config_fingerprint", {}), default=str),
                )
                session.add(row)
            row.session_status = sess_dict["session_status"]
            row.market_phase = sess_dict["market_phase"]
            row.ended_at = sess_dict.get("ended_at")
            row.last_heartbeat_at = sess_dict["last_heartbeat_at"]
            row.signals_generated = int(sess_dict.get("signals_generated", 0))
            row.orders_submitted = int(sess_dict.get("orders_submitted", 0))
            row.fills_executed = int(sess_dict.get("fills_executed", 0))
            row.notes = sess_dict.get("notes")

    def save_reconciliation(self, report: ReconciliationReport) -> None:
        with get_db_session() as session:
            session.add(
                PaperReconciliationRecord(
                    reconciliation_id=report.reconciliation_id,
                    account_id=report.account_id,
                    status=report.status,
                    critical_count=report.critical_count,
                    warning_count=report.warning_count,
                    checked_at=report.checked_at,
                    report_json=report.model_dump_json(),
                )
            )

    def save_daily_performance(self, perf_summary: Dict[str, Any]) -> None:
        with get_db_session() as session:
            acc_id = perf_summary["account_id"]
            s_date = perf_summary["session_date"]
            row = (
                session.query(PaperDailyPerformanceRecord)
                .filter_by(account_id=acc_id, session_date=s_date)
                .first()
            )
            if row is None:
                row = PaperDailyPerformanceRecord(
                    perf_id=f"PPERF_{acc_id}_{s_date.replace('-', '')}",
                    account_id=acc_id,
                    session_date=s_date,
                    starting_equity=perf_summary["starting_equity"],
                    ending_equity=perf_summary["ending_equity"],
                    daily_return_pct=perf_summary["daily_return_pct"],
                    cumulative_return_pct=perf_summary["cumulative_return_pct"],
                    realized_pnl=perf_summary["realized_pnl"],
                    unrealized_pnl=perf_summary["unrealized_pnl"],
                    report_json=json.dumps(perf_summary, default=str),
                )
                session.add(row)
            row.starting_equity = perf_summary["starting_equity"]
            row.ending_equity = perf_summary["ending_equity"]
            row.daily_return_pct = perf_summary["daily_return_pct"]
            row.cumulative_return_pct = perf_summary["cumulative_return_pct"]
            row.realized_pnl = perf_summary["realized_pnl"]
            row.unrealized_pnl = perf_summary["unrealized_pnl"]
            row.orders_submitted = int(perf_summary.get("orders_submitted", 0))
            row.orders_filled = int(perf_summary.get("orders_filled", 0))
            row.total_costs = float(perf_summary.get("total_costs", 0.0))
            row.total_slippage = float(perf_summary.get("total_slippage", 0.0))
            row.market_regime = str(perf_summary.get("market_regime", "UNKNOWN"))
            row.report_json = json.dumps(perf_summary, default=str)

    # ------------------------------------------------------------------
    # State Recovery & Historical Queries
    # ------------------------------------------------------------------
    def load_orders(self, account_id: str) -> List[PaperOrder]:
        with get_db_session() as session:
            rows = (
                session.query(PaperOrderRecord)
                .filter_by(account_id=account_id)
                .order_by(PaperOrderRecord.id)
                .all()
            )
            return [PaperOrder.model_validate_json(r.order_json) for r in rows]

    def load_order_by_id(self, order_id: str) -> Optional[PaperOrder]:
        with get_db_session() as session:
            row = session.query(PaperOrderRecord).filter_by(order_id=order_id).first()
            return PaperOrder.model_validate_json(row.order_json) if row else None

    def load_fills(self, account_id: str) -> List[PaperFill]:
        with get_db_session() as session:
            rows = (
                session.query(PaperFillRecord)
                .filter_by(account_id=account_id)
                .order_by(PaperFillRecord.id)
                .all()
            )
            return [PaperFill.model_validate_json(r.fill_json) for r in rows]

    def load_positions(self, account_id: str) -> List[PaperPosition]:
        with get_db_session() as session:
            rows = (
                session.query(PaperPositionRecord)
                .filter_by(account_id=account_id)
                .order_by(PaperPositionRecord.symbol)
                .all()
            )
            return [PaperPosition.model_validate_json(r.position_json) for r in rows]

    def load_transactions(self, account_id: str) -> List[PaperTransaction]:
        from backend.paper_trading.schemas.account_schema import TransactionType
        with get_db_session() as session:
            rows = (
                session.query(PaperTransactionRecord)
                .filter_by(account_id=account_id)
                .order_by(PaperTransactionRecord.id)
                .all()
            )
            return [
                PaperTransaction(
                    transaction_id=r.transaction_id,
                    account_id=r.account_id,
                    transaction_type=TransactionType(r.transaction_type),
                    symbol=r.symbol,
                    order_id=r.order_id,
                    fill_id=r.fill_id,
                    cash_delta=r.cash_delta,
                    cash_balance_after=r.cash_balance_after,
                    fees=r.fees,
                    realized_pnl_delta=r.realized_pnl_delta,
                    timestamp=r.timestamp,
                    description=r.description,
                    metadata=json.loads(r.metadata_json) if r.metadata_json else {},
                )
                for r in rows
            ]

    def load_snapshots(self, account_id: str) -> List[PaperAccountSnapshot]:
        with get_db_session() as session:
            rows = (
                session.query(PaperAccountSnapshotRecord)
                .filter_by(account_id=account_id)
                .order_by(PaperAccountSnapshotRecord.id)
                .all()
            )
            return [PaperAccountSnapshot.model_validate_json(r.snapshot_json) for r in rows]

    def load_signals(self, account_id: str, limit: int = 100) -> List[Dict[str, Any]]:
        with get_db_session() as session:
            rows = (
                session.query(PaperSignalRecord)
                .filter_by(account_id=account_id)
                .order_by(desc(PaperSignalRecord.id))
                .limit(limit)
                .all()
            )
            return [json.loads(r.signal_json) for r in rows]

    def load_sessions(self, account_id: str, limit: int = 20) -> List[Dict[str, Any]]:
        with get_db_session() as session:
            rows = (
                session.query(PaperExecutionSessionRecord)
                .filter_by(account_id=account_id)
                .order_by(desc(PaperExecutionSessionRecord.id))
                .limit(limit)
                .all()
            )
            return [
                {
                    "session_id": r.session_id,
                    "account_id": r.account_id,
                    "execution_mode": r.execution_mode,
                    "session_status": r.session_status,
                    "session_date": r.session_date,
                    "market_phase": r.market_phase,
                    "started_at": r.started_at,
                    "ended_at": r.ended_at,
                    "last_heartbeat_at": r.last_heartbeat_at,
                    "signals_generated": r.signals_generated,
                    "orders_submitted": r.orders_submitted,
                    "fills_executed": r.fills_executed,
                    "config_fingerprint": json.loads(r.config_fingerprint_json),
                    "notes": r.notes,
                }
                for r in rows
            ]

    def load_latest_reconciliation(self, account_id: str) -> Optional[ReconciliationReport]:
        with get_db_session() as session:
            row = (
                session.query(PaperReconciliationRecord)
                .filter_by(account_id=account_id)
                .order_by(desc(PaperReconciliationRecord.id))
                .first()
            )
            return ReconciliationReport.model_validate_json(row.report_json) if row else None

    def load_broker_events(self, account_id: str, limit: int = 100) -> List[Dict[str, Any]]:
        with get_db_session() as session:
            rows = (
                session.query(PaperBrokerEventRecord)
                .filter_by(account_id=account_id)
                .order_by(desc(PaperBrokerEventRecord.id))
                .limit(limit)
                .all()
            )
            return [
                {
                    "event_id": r.event_id,
                    "account_id": r.account_id,
                    "event_type": r.event_type,
                    "order_id": r.order_id,
                    "symbol": r.symbol,
                    "severity": r.severity,
                    "timestamp": r.timestamp,
                    "details": json.loads(r.details_json),
                }
                for r in rows
            ]

    def compute_active_reservations_from_orders(self, account_id: str, orders: List[PaperOrder], cfg: PaperAccountConfig) -> Dict[str, Any]:
        """Deterministically rebuild active cash and sell-quantity reservations from recovered orders."""
        reserved_cash: Dict[str, float] = {}
        reserved_sell: Dict[str, tuple[str, int]] = {}
        for o in orders:
            if o.order_status not in ACTIVE_OPEN_ORDER_STATUSES or o.remaining_quantity <= 0:
                continue
            if o.side.value == "BUY":
                est_px = o.limit_price or float(o.execution_metadata.get("reference_price") or 0.0)
                if est_px > 0:
                    reserved_cash[o.order_id] = round(
                        o.remaining_quantity * est_px * (1.0 + cfg.buy_reservation_buffer_pct / 100.0), 2
                    )
            else:
                reserved_sell[o.order_id] = (o.symbol, o.remaining_quantity)
        return {"reserved_cash": reserved_cash, "reserved_sell": reserved_sell}

    def export_text_artifact(self, filename: str, content: str) -> Path:
        path = self.paper_dir / filename
        atomic_write(path, lambda tmp: tmp.write_text(content, encoding="utf-8"))
        return path
