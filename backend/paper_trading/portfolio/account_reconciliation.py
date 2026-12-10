"""
Account, Order, Fill, Position, and Cash Ledger Reconciliation for PS-03.
Detects discrepancies across MockBroker/OMS/Portfolio/Ledger and enables
deterministic state reconstruction from persisted financial records.
"""

from datetime import datetime
from typing import Dict, List, Optional
import uuid

from backend.paper_trading.market.market_session_manager import MarketSessionManager
from backend.paper_trading.schemas.account_schema import PaperAccount, PaperTransaction
from backend.paper_trading.schemas.fill_schema import (
    PaperFill,
    PaperPosition,
    ReconciliationDiscrepancy,
    ReconciliationReport,
    ReconciliationSeverity,
)
from backend.paper_trading.schemas.order_schema import (
    PaperOrder,
    PaperOrderSide,
    PaperOrderStatus,
    ACTIVE_OPEN_ORDER_STATUSES,
)


class AccountReconciler:
    """First-class reconciliation subsystem verifying financial & OMS integrity."""

    @staticmethod
    def reconcile(
        account: PaperAccount,
        orders: List[PaperOrder],
        fills: List[PaperFill],
        positions: List[PaperPosition],
        transactions: List[PaperTransaction],
        reserved_cash_by_order: Optional[Dict[str, float]] = None,
        as_of: Optional[datetime] = None,
    ) -> ReconciliationReport:
        now_ist = MarketSessionManager.ensure_ist(as_of)
        discrepancies: List[ReconciliationDiscrepancy] = []

        order_map: Dict[str, PaperOrder] = {o.order_id: o for o in orders}
        seen_exec_events: set = set()
        fills_by_order: Dict[str, List[PaperFill]] = {}
        reconstructed_pos: Dict[str, int] = {}

        # 1. Inspect every fill against order book and position ledger
        for f in fills:
            if f.execution_event_id in seen_exec_events:
                discrepancies.append(
                    ReconciliationDiscrepancy(
                        code="DUPLICATE_EXECUTION_EVENT",
                        severity=ReconciliationSeverity.CRITICAL,
                        order_id=f.order_id,
                        symbol=f.symbol,
                        expected_value="unique",
                        actual_value=f.execution_event_id,
                        details=f"Duplicate fill execution_event_id '{f.execution_event_id}' detected.",
                    )
                )
            seen_exec_events.add(f.execution_event_id)

            if f.order_id not in order_map:
                discrepancies.append(
                    ReconciliationDiscrepancy(
                        code="ORPHAN_FILL_NO_ORDER",
                        severity=ReconciliationSeverity.CRITICAL,
                        order_id=f.order_id,
                        symbol=f.symbol,
                        details=f"Fill {f.fill_id} references missing order {f.order_id}.",
                    )
                )
            fills_by_order.setdefault(f.order_id, []).append(f)

            delta = f.quantity if f.side == PaperOrderSide.BUY else -f.quantity
            reconstructed_pos[f.symbol] = reconstructed_pos.get(f.symbol, 0) + delta

        # 2. Verify order filled_quantity & average_fill_price vs fills
        for o in orders:
            ord_fills = fills_by_order.get(o.order_id, [])
            sum_qty = sum(f.quantity for f in ord_fills)
            if o.order_status in {PaperOrderStatus.FILLED, PaperOrderStatus.PARTIALLY_FILLED} and sum_qty == 0:
                discrepancies.append(
                    ReconciliationDiscrepancy(
                        code="FILLED_ORDER_WITHOUT_FILL_RECORD",
                        severity=ReconciliationSeverity.CRITICAL,
                        order_id=o.order_id,
                        symbol=o.symbol,
                        expected_value=o.filled_quantity,
                        actual_value=0,
                        details=f"Order {o.order_id} is {o.order_status.value} but has zero fills.",
                    )
                )
            elif sum_qty != o.filled_quantity:
                discrepancies.append(
                    ReconciliationDiscrepancy(
                        code="ORDER_FILL_QTY_MISMATCH",
                        severity=ReconciliationSeverity.CRITICAL,
                        order_id=o.order_id,
                        symbol=o.symbol,
                        expected_value=sum_qty,
                        actual_value=o.filled_quantity,
                        details=f"Order {o.order_id} filled_quantity={o.filled_quantity} != sum(fills)={sum_qty}.",
                    )
                )
            if sum_qty > 0 and o.average_fill_price is not None:
                calc_avg = round(sum(f.fill_price * f.quantity for f in ord_fills) / sum_qty, 4)
                if abs(calc_avg - o.average_fill_price) > 0.05:
                    discrepancies.append(
                        ReconciliationDiscrepancy(
                            code="ORDER_AVG_FILL_PRICE_MISMATCH",
                            severity=ReconciliationSeverity.WARNING,
                            order_id=o.order_id,
                            symbol=o.symbol,
                            expected_value=calc_avg,
                            actual_value=o.average_fill_price,
                            details=f"Order {o.order_id} avg price {o.average_fill_price} vs calc {calc_avg}.",
                        )
                    )

        # 3. Verify positions vs reconstructed fill ledger
        recorded_pos = {p.symbol: p.net_quantity for p in positions if p.net_quantity != 0}
        all_syms = sorted(set(reconstructed_pos.keys()) | set(recorded_pos.keys()))
        for sym in all_syms:
            rec_q = reconstructed_pos.get(sym, 0)
            act_q = recorded_pos.get(sym, 0)
            if rec_q < 0:
                discrepancies.append(
                    ReconciliationDiscrepancy(
                        code="NEGATIVE_RECONSTRUCTED_POSITION",
                        severity=ReconciliationSeverity.CRITICAL,
                        symbol=sym,
                        expected_value=">=0",
                        actual_value=rec_q,
                        details=f"Fill ledger shows net negative position ({rec_q}) in long-only account.",
                    )
                )
            if rec_q != act_q:
                discrepancies.append(
                    ReconciliationDiscrepancy(
                        code="POSITION_QUANTITY_MISMATCH",
                        severity=ReconciliationSeverity.CRITICAL,
                        symbol=sym,
                        expected_value=rec_q,
                        actual_value=act_q,
                        details=f"Recorded position qty ({act_q}) != fill ledger ({rec_q}) for {sym}.",
                    )
                )

        # 4. Verify cash balance vs immutable transaction ledger
        reconstructed_cash = round(sum(t.cash_delta for t in transactions), 2) if transactions else account.initial_capital
        if abs(reconstructed_cash - account.current_cash) > 0.05:
            discrepancies.append(
                ReconciliationDiscrepancy(
                    code="CASH_LEDGER_MISMATCH",
                    severity=ReconciliationSeverity.CRITICAL,
                    expected_value=reconstructed_cash,
                    actual_value=account.current_cash,
                    details=f"Account cash ₹{account.current_cash:,.2f} != transaction ledger sum ₹{reconstructed_cash:,.2f}.",
                )
            )

        # 5. Reserved cash stale-order check
        if reserved_cash_by_order:
            for oid, res_amt in reserved_cash_by_order.items():
                o = order_map.get(oid)
                if o is None or o.order_status not in ACTIVE_OPEN_ORDER_STATUSES:
                    discrepancies.append(
                        ReconciliationDiscrepancy(
                            code="STALE_ORDER_CASH_RESERVATION",
                            severity=ReconciliationSeverity.CRITICAL,
                            order_id=oid,
                            expected_value=0.0,
                            actual_value=res_amt,
                            details=f"Completed/unknown order {oid} still holds ₹{res_amt:,.2f} reserved cash.",
                        )
                    )

        crit_cnt = sum(1 for d in discrepancies if d.severity == ReconciliationSeverity.CRITICAL)
        warn_cnt = sum(1 for d in discrepancies if d.severity == ReconciliationSeverity.WARNING)
        status = "CRITICAL_MISMATCH" if crit_cnt > 0 else ("WARNING" if warn_cnt > 0 else "CLEAN")

        return ReconciliationReport(
            reconciliation_id=f"PRECON_{account.account_id}_{now_ist.strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:6].upper()}",
            account_id=account.account_id,
            status=status,
            checked_at=now_ist.isoformat(),
            critical_count=crit_cnt,
            warning_count=warn_cnt,
            discrepancies=discrepancies,
            reconstructed_cash=reconstructed_cash,
            recorded_cash=account.current_cash,
            reconstructed_positions={k: v for k, v in reconstructed_pos.items() if v != 0},
            recorded_positions=recorded_pos,
        )
