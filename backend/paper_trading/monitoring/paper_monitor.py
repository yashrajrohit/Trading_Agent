"""
Monitoring & Health Alerting Subsystem for PS-03 Paper Trading Engine.
Checks database health, market feed health, broker orders, portfolio exposure,
reconciliation status, and kill switch utilization.
"""

from datetime import datetime
from typing import Dict, Any, List, Optional
from sqlalchemy import text

from backend.database.connection import get_db_session
from backend.paper_trading.broker.mock_broker import MockBroker
from backend.paper_trading.market.market_session_manager import MarketSessionManager
from backend.paper_trading.schemas.account_schema import PaperKillSwitchStatus
from backend.paper_trading.schemas.order_schema import PaperOrderStatus


class PaperHealthMonitor:
    """Monitors operational health of feed, broker, risk, reconciliation, and DB."""

    def __init__(self, broker: MockBroker):
        self.broker = broker

    @staticmethod
    def check_database_health() -> tuple[bool, Optional[str]]:
        try:
            with get_db_session() as session:
                session.execute(text("SELECT 1"))
            return True, None
        except Exception as exc:
            return False, str(exc)

    def build_health_report(
        self,
        account_id: Optional[str] = None,
        as_of: Optional[datetime] = None,
    ) -> Dict[str, Any]:
        now_ist = MarketSessionManager.ensure_ist(as_of)
        db_ok, db_err = self.check_database_health()
        feed_health = self.broker.market_feed.check_health(as_of=now_ist)
        session_phase = self.broker.session_manager.get_session_phase(now_ist).value

        alerts: List[str] = []
        if not db_ok:
            alerts.append(f"CRITICAL: Database health check failed: {db_err}")
        if not feed_health.connected:
            alerts.append("WARNING: Market feed disconnected or uninitialized.")
        if feed_health.stale_symbols:
            alerts.append(f"WARNING: {len(feed_health.stale_symbols)} symbols have stale quotes.")

        report: Dict[str, Any] = {
            "checked_at": now_ist.isoformat(),
            "database_healthy": db_ok,
            "database_error": db_err,
            "market_session_phase": session_phase,
            "feed_health": feed_health.model_dump(),
            "alerts": alerts,
        }

        if account_id:
            acc = self.broker.get_account(account_id)
            if acc is None:
                alerts.append(f"CRITICAL: Paper account '{account_id}' not found.")
                report["account_found"] = False
            else:
                orders = self.broker.get_order_history(account_id)
                open_orders = self.broker.get_open_orders(account_id)
                positions = self.broker.get_positions(account_id)
                rejected_cnt = sum(
                    1
                    for o in orders
                    if o.order_status in {PaperOrderStatus.REJECTED, PaperOrderStatus.RISK_REJECTED, PaperOrderStatus.BROKER_REJECTED}
                )
                last_rec = self.broker.storage.load_latest_reconciliation(account_id)
                snaps = self.broker.storage.load_snapshots(account_id)
                sessions = self.broker.storage.load_sessions(account_id, limit=1)

                if acc.kill_switch_state != PaperKillSwitchStatus.ACTIVE:
                    alerts.append(f"RISK ALERT: Account {account_id} kill switch is {acc.kill_switch_state.value} ({acc.kill_switch_reason}).")
                if last_rec and last_rec.status == "CRITICAL_MISMATCH":
                    alerts.append(f"CRITICAL RECONCILIATION: {last_rec.critical_count} discrepancies in {last_rec.reconciliation_id}.")

                stale_pos = [p.symbol for p in positions if p.is_stale_valuation]
                if stale_pos:
                    alerts.append(f"VALUATION WARNING: Stale marks for open positions: {stale_pos}")

                report["account"] = {
                    "account_id": acc.account_id,
                    "account_name": acc.account_name,
                    "status": acc.account_status.value,
                    "kill_switch": acc.kill_switch_state.value,
                    "kill_switch_reason": acc.kill_switch_reason,
                    "total_equity": acc.total_equity,
                    "available_cash": acc.available_cash,
                    "deployed_capital": acc.deployed_capital,
                    "realized_pnl": acc.realized_pnl,
                    "unrealized_pnl": acc.unrealized_pnl,
                    "open_positions_count": len(positions),
                    "open_orders_count": len(open_orders),
                    "rejected_orders_count": rejected_cnt,
                    "last_snapshot_at": snaps[-1].timestamp if snaps else None,
                    "last_reconciliation_status": last_rec.status if last_rec else "NOT_RUN",
                    "last_session": sessions[0] if sessions else None,
                }
        return report

