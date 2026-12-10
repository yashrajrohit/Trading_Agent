"""
Read-Only Journal Reconciliation Service for PS-06 Trade Journal Engine.
Cross-verifies journal projections against authoritative PS-03 source records
(fills, quantities, orders, open/closed positions, realized P&L + expensed buy costs).
Never modifies PS-03 ledgers; preserves evidence cleanly on mismatch.
"""

import uuid
from typing import Any, Dict, List, Optional

from backend.paper_trading.schemas.account_schema import TransactionType
from backend.trade_journal.config import TradeJournalConfig
from backend.trade_journal.enums import JournalReconciliationStatus, TradeLifecycleStatus
from backend.trade_journal.schemas import JournalReconciliationReport, TradeJournalEntry
from backend.trade_journal.services.source_loader import AccountSourceBundle
from backend.utils.helpers import get_current_ist_time


class JournalReconciliationService:
    """Strictly read-only verifier matching PS-06 journal projections to PS-03 truth."""

    def __init__(self, config: Optional[TradeJournalConfig] = None):
        self.config = config or TradeJournalConfig()

    def reconcile(
        self,
        bundle: AccountSourceBundle,
        entries: List[TradeJournalEntry],
        checked_at: Optional[str] = None,
    ) -> JournalReconciliationReport:
        now_iso = checked_at or get_current_ist_time().isoformat()
        check_id = f"JRECON_{uuid.uuid4().hex[:10].upper()}"
        discrepancies: List[Dict[str, Any]] = []
        critical_cnt = 0
        warning_cnt = 0

        # 1. Verify order & fill coverage without missing or duplicate source IDs
        src_order_ids = {o.order_id for o in bundle.orders}
        src_fill_ids = {f.fill_id for f in bundle.fills}

        seen_order_ids: List[str] = []
        seen_fill_ids: List[str] = []
        for e in entries:
            seen_order_ids.extend(e.source_order_ids)
            seen_fill_ids.extend(e.source_fill_ids)

        if len(seen_fill_ids) != len(set(seen_fill_ids)):
            critical_cnt += 1
            discrepancies.append(
                {
                    "code": "DUPLICATE_FILL_IN_JOURNAL",
                    "severity": "CRITICAL",
                    "message": "One or more fills appeared in multiple trade journal episodes.",
                }
            )

        missing_fills = sorted(src_fill_ids - set(seen_fill_ids))
        if missing_fills:
            critical_cnt += 1
            discrepancies.append(
                {
                    "code": "MISSING_SOURCE_FILLS",
                    "severity": "CRITICAL",
                    "missing_fill_ids": missing_fills,
                    "message": f"{len(missing_fills)} PS-03 fill(s) not represented in trade journal.",
                }
            )

        missing_orders = sorted(src_order_ids - set(seen_order_ids))
        if missing_orders:
            warning_cnt += 1
            discrepancies.append(
                {
                    "code": "UNLINKED_SOURCE_ORDERS",
                    "severity": "WARNING",
                    "missing_order_ids": missing_orders,
                    "message": f"{len(missing_orders)} PS-03 order(s) not linked in trade journal.",
                }
            )

        # 2. Aggregate filled quantities vs source fills
        src_filled_qty = sum(int(f.quantity) for f in bundle.fills)
        jrn_filled_qty = sum(int(e.total_entered_quantity) + int(e.closed_quantity) for e in entries)
        if src_filled_qty != jrn_filled_qty:
            critical_cnt += 1
            discrepancies.append(
                {
                    "code": "FILLED_QUANTITY_MISMATCH",
                    "severity": "CRITICAL",
                    "source_filled_qty": src_filled_qty,
                    "journal_filled_qty": jrn_filled_qty,
                    "message": f"Filled qty mismatch: PS-03={src_filled_qty} vs PS-06={jrn_filled_qty}.",
                }
            )

        # 3. Verify remaining quantity vs PS-03 PaperPosition
        jrn_open_qty_by_sym: Dict[str, int] = {}
        for e in entries:
            if e.remaining_quantity > 0:
                jrn_open_qty_by_sym[e.symbol] = jrn_open_qty_by_sym.get(e.symbol, 0) + e.remaining_quantity

        ps03_open_qty_by_sym = {p.symbol: int(p.net_quantity) for p in bundle.positions if int(p.net_quantity) > 0}
        if jrn_open_qty_by_sym != ps03_open_qty_by_sym:
            critical_cnt += 1
            discrepancies.append(
                {
                    "code": "OPEN_POSITION_QTY_MISMATCH",
                    "severity": "CRITICAL",
                    "ps03_positions": ps03_open_qty_by_sym,
                    "journal_open_quantities": jrn_open_qty_by_sym,
                    "message": "Open position quantities differ between PS-03 and PS-06 journal.",
                }
            )

        # 4. Exact PS-03 Realized P&L conservation parity:
        # In PS-03 account ledger, unclosed BUY entry fees are already deducted from account.realized_pnl,
        # while corporate dividend credits add to account.realized_pnl.
        jrn_net_realized = round(sum(e.pnl.net_realized_pnl for e in entries), 2)
        unclosed_entry_costs = round(sum(float(p.entry_costs_paid or 0.0) for p in bundle.positions if int(p.net_quantity) > 0), 2)
        dividend_credits = round(
            sum(
                float(t.realized_pnl_delta or 0.0)
                for t in bundle.transactions
                if t.transaction_type == TransactionType.DIVIDEND_CREDIT
            ),
            2,
        )
        expected_ps03_realized = round(jrn_net_realized - unclosed_entry_costs + dividend_credits, 2)
        actual_ps03_realized = round(float(bundle.account.realized_pnl), 2)
        pnl_diff = round(abs(expected_ps03_realized - actual_ps03_realized), 2)

        if pnl_diff > self.config.reconciliation.pnl_tolerance_inr:
            critical_cnt += 1
            discrepancies.append(
                {
                    "code": "REALIZED_PNL_MISMATCH",
                    "severity": "CRITICAL",
                    "journal_net_realized_pnl": jrn_net_realized,
                    "unclosed_position_entry_costs": unclosed_entry_costs,
                    "dividend_credits": dividend_credits,
                    "expected_ps03_account_realized": expected_ps03_realized,
                    "actual_ps03_account_realized": actual_ps03_realized,
                    "diff_inr": pnl_diff,
                    "message": f"Realized P&L reconciliation diff ₹{pnl_diff:,.2f} exceeds tolerance ₹{self.config.reconciliation.pnl_tolerance_inr:.2f}.",
                }
            )

        # 5. Flag any anomalous REQUIRES_REVIEW episodes
        review_eps = [e.trade_id for e in entries if e.trade_status == TradeLifecycleStatus.REQUIRES_REVIEW]
        if review_eps:
            warning_cnt += 1
            discrepancies.append(
                {
                    "code": "EPISODES_REQUIRE_REVIEW",
                    "severity": "WARNING",
                    "trade_ids": review_eps,
                    "message": f"{len(review_eps)} trade episode(s) flagged REQUIRES_REVIEW.",
                }
            )

        if critical_cnt > 0:
            status = JournalReconciliationStatus.MISMATCH
            summary = f"MISMATCH: {critical_cnt} critical discrepancy(ies), {warning_cnt} warning(s)."
        elif warning_cnt > 0:
            status = JournalReconciliationStatus.WARNING
            summary = f"WARNING: {warning_cnt} non-critical reconciliation warning(s)."
        else:
            status = JournalReconciliationStatus.CLEAN
            summary = "CLEAN: Journal orders, fills, quantities, open positions, and realized P&L match PS-03 identically."

        return JournalReconciliationReport(
            check_id=check_id,
            account_id=bundle.account.account_id,
            checked_at=now_iso,
            status=status,
            journal_entries_count=len(entries),
            source_orders_count=len(bundle.orders),
            source_fills_count=len(bundle.fills),
            journal_filled_qty_total=jrn_filled_qty,
            source_filled_qty_total=src_filled_qty,
            journal_net_realized_pnl_total=jrn_net_realized,
            ps03_account_realized_pnl=actual_ps03_realized,
            pnl_diff_inr=pnl_diff,
            discrepancies=discrepancies,
            read_only_confirmed=True,
            summary=summary,
        )

