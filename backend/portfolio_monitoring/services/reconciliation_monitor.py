"""
Read-Only Reconciliation Monitor for PS-05 Portfolio Monitoring Engine.
Runs PS-03 AccountReconciler directly on observed storage state in memory
(NEVER mutating MockBroker state or PaperAccount/Position/Order/Transaction rows),
plus verifies PS-03 balance-sheet invariants and valuation integrity.
Discrepancies are reported and alerted with preserved evidence—never auto-repaired.
"""

import uuid
from typing import Any, Dict, List, Optional

from backend.paper_trading.portfolio.account_reconciliation import AccountReconciler
from backend.portfolio_monitoring.config import PortfolioMonitoringConfig
from backend.portfolio_monitoring.schemas import (
    MonitoredPosition,
    PnLSummary,
    PortfolioValuationSummary,
    ReconciliationCheckResult,
    ReconciliationStatus,
)
from backend.portfolio_monitoring.services.portfolio_state_service import ObservedAccountBundle
from backend.utils.helpers import get_current_ist_time
from backend.utils.logger import get_logger

logger = get_logger("portfolio_reconciliation_monitor")


class ReconciliationMonitor:
    """Strictly read-only reconciliation and accounting invariant verifier."""

    def __init__(
        self,
        config: Optional[PortfolioMonitoringConfig] = None,
        account_reconciler: Optional[AccountReconciler] = None,
    ):
        self.config = config or PortfolioMonitoringConfig()
        self.account_reconciler = account_reconciler or AccountReconciler()

    def check(
        self,
        bundle: ObservedAccountBundle,
        positions: List[MonitoredPosition],
        valuation: PortfolioValuationSummary,
        pnl: PnLSummary,
        checked_at: Optional[str] = None,
    ) -> ReconciliationCheckResult:
        now_iso = checked_at or get_current_ist_time().isoformat()
        check_id = f"RECON_MON_{uuid.uuid4().hex[:10].upper()}"
        discrepancies: List[Dict[str, Any]] = []

        # 1. Pure in-memory read-only PS-03 cash & ledger reconciliation
        try:
            ps03_report = self.account_reconciler.reconcile(
                account=bundle.account,
                orders=bundle.all_orders,
                fills=bundle.fills,
                positions=bundle.positions,
                transactions=bundle.transactions,
                reserved_cash_by_order=bundle.reserved_cash_by_order,
            )
            ps03_status = ps03_report.status
            ps03_crit = int(ps03_report.critical_count)
            ps03_warn = int(ps03_report.warning_count)
            for d in ps03_report.discrepancies:
                discrepancies.append(
                    d.model_dump(mode="json") if hasattr(d, "model_dump") else dict(d)
                )
        except Exception as exc:
            logger.error(f"Read-only reconciliation failed cleanly: {exc}")
            return ReconciliationCheckResult(
                check_id=check_id,
                account_id=bundle.state.account_id,
                checked_at=now_iso,
                status=ReconciliationStatus.FAILED,
                ps03_reconciliation_status="FAILED",
                accounting_invariant_ok=pnl.accounting_invariant_ok,
                accounting_invariant_diff_inr=pnl.accounting_invariant_diff_inr,
                discrepancies=[{"source": "PS03_RECONCILER", "severity": "CRITICAL", "error": str(exc)}],
                read_only_confirmed=True,
                summary=f"Read-only reconciliation threw an exception: {exc}",
            )

        # 2. Check balance-sheet invariant & cash sanity
        if bundle.state.current_cash < -self.config.accounting_tolerance_inr:
            discrepancies.append(
                {
                    "source": "PS05_CASH_INVARIANT",
                    "severity": "CRITICAL",
                    "message": f"Negative cash balance detected: ₹{bundle.state.current_cash:,.2f}",
                }
            )
            ps03_crit += 1

        if not pnl.accounting_invariant_ok:
            discrepancies.append(
                {
                    "source": "PS05_ACCOUNTING_INVARIANT",
                    "severity": "CRITICAL",
                    "diff_inr": pnl.accounting_invariant_diff_inr,
                    "message": pnl.invariant_note or "PS-03 accounting identity mismatch.",
                }
            )
            ps03_crit += 1

        # 3. Position quantity & cost basis sanity checks
        pos_cost_ok = True
        for p in bundle.positions:
            expected_cost = round(float(p.average_entry_price) * int(p.net_quantity), 2)
            actual_cost = round(float(p.total_acquisition_cost), 2)
            if abs(expected_cost - actual_cost) > self.config.accounting_tolerance_inr:
                pos_cost_ok = False
                ps03_crit += 1
                discrepancies.append(
                    {
                        "source": "PS05_POSITION_COST_INVARIANT",
                        "severity": "CRITICAL",
                        "symbol": p.symbol,
                        "expected_cost_basis": expected_cost,
                        "recorded_cost_basis": actual_cost,
                        "message": f"{p.symbol} cost basis mismatch (avg_entry*qty={expected_cost:.2f} != {actual_cost:.2f}).",
                    }
                )
            if p.reserved_sell_quantity < 0 or p.reserved_sell_quantity > p.net_quantity:
                pos_cost_ok = False
                ps03_crit += 1
                discrepancies.append(
                    {
                        "source": "PS05_POSITION_RESERVED_QTY",
                        "severity": "CRITICAL",
                        "symbol": p.symbol,
                        "net_quantity": p.net_quantity,
                        "reserved_sell_quantity": p.reserved_sell_quantity,
                        "message": f"{p.symbol} reserved sell quantity invalid ({p.reserved_sell_quantity} vs net {p.net_quantity}).",
                    }
                )

        # 4. Valuation completeness vs PS-03 stored valuation check
        val_ok = valuation.valuation_complete
        if not val_ok:
            ps03_warn += 1
            discrepancies.append(
                {
                    "source": "PS05_VALUATION_COMPLETENESS",
                    "severity": "WARNING",
                    "unpriced_positions": valuation.unpriced_positions_count,
                    "message": "One or more open positions lack valid PS-04 market observations.",
                }
            )

        if ps03_crit > 0 or ps03_status == "CRITICAL_MISMATCH":
            overall = ReconciliationStatus.MISMATCH
            summary = f"CRITICAL MISMATCH: {ps03_crit} critical discrepancy(ies), {ps03_warn} warning(s). Read-only check preserved account unchanged."
        elif ps03_warn > 0 or ps03_status == "WARNING":
            overall = ReconciliationStatus.WARNING
            summary = f"WARNING: {ps03_warn} non-critical reconciliation/valuation warning(s) observed."
        else:
            overall = ReconciliationStatus.CLEAN
            summary = "CLEAN: PS-03 cash, ledger, position cost basis, and balance-sheet invariants verified cleanly."

        return ReconciliationCheckResult(
            check_id=check_id,
            account_id=bundle.state.account_id,
            checked_at=now_iso,
            status=overall,
            ps03_reconciliation_status=ps03_status,
            ps03_critical_count=ps03_crit,
            ps03_warning_count=ps03_warn,
            accounting_invariant_ok=pnl.accounting_invariant_ok,
            accounting_invariant_diff_inr=pnl.accounting_invariant_diff_inr,
            position_cost_invariant_ok=pos_cost_ok,
            valuation_invariant_ok=val_ok,
            discrepancies=discrepancies,
            read_only_confirmed=True,
            summary=summary,
        )
