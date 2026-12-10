"""
Daily Loss Limit & Independent Kill Switch Monitor for PS-02 Risk Management Engine.
Monitors daily P&L drawdown and maintains an independent HALTED kill switch state
that cannot be overridden by any strategy or AI agent.
"""

from datetime import datetime, date
from typing import Tuple, Optional
from backend.database.connection import get_db_session
from backend.database.models import RiskKillSwitchState
from backend.utils.helpers import get_current_ist_time
from backend.utils.logger import get_logger
from backend.risk.risk_config import RiskConfig
from backend.risk.schemas.risk_schema import PortfolioState, RiskStateStatus

logger = get_logger("drawdown_monitor")


class DrawdownMonitor:
    """Enforces daily loss limits and manages persistent kill switch state."""

    def __init__(self, config: Optional[RiskConfig] = None, persist_state: bool = True, scope: str = "GLOBAL_PAPER"):
        self.config = config or RiskConfig()
        self.persist_state = persist_state
        self.scope = scope
        self._in_memory_state: RiskStateStatus = RiskStateStatus.ACTIVE
        self._in_memory_reason: Optional[str] = None
        self._in_memory_date: Optional[str] = None

    def get_kill_switch_status(self, trading_date: str) -> Tuple[RiskStateStatus, Optional[str]]:
        """Retrieve current kill switch status for `trading_date`, checking session rollover rules."""
        if not self.persist_state:
            if (
                self._in_memory_state == RiskStateStatus.HALTED
                and self.config.kill_switch_auto_reset_new_date
                and self._in_memory_date is not None
                and trading_date > self._in_memory_date
            ):
                self._in_memory_state = RiskStateStatus.ACTIVE
                self._in_memory_reason = None
            return self._in_memory_state, self._in_memory_reason

        t_date = datetime.strptime(trading_date, "%Y-%m-%d").date()
        with get_db_session() as session:
            row = session.query(RiskKillSwitchState).filter_by(scope=self.scope).first()
            if not row:
                return RiskStateStatus.ACTIVE, None

            if row.risk_state == RiskStateStatus.HALTED.value:
                # Auto-reset ONLY if configured and a strictly new trading date has started
                if self.config.kill_switch_auto_reset_new_date and row.trading_date and t_date > row.trading_date:
                    row.risk_state = RiskStateStatus.ACTIVE.value
                    row.halt_reason = None
                    row.reset_at = get_current_ist_time().isoformat()
                    row.trading_date = t_date
                    session.commit()
                    return RiskStateStatus.ACTIVE, None
                return RiskStateStatus.HALTED, row.halt_reason

            return RiskStateStatus.ACTIVE, None

    def trip_kill_switch(self, trading_date: str, reason: str) -> None:
        """Persistently halt trading approvals for the active session."""
        now_str = get_current_ist_time().isoformat()
        self._in_memory_state = RiskStateStatus.HALTED
        self._in_memory_reason = reason
        self._in_memory_date = trading_date

        logger.warning(f"[RISK KILL SWITCH TRIPPED] Date={trading_date} | Reason={reason}")

        if self.persist_state:
            t_date = datetime.strptime(trading_date, "%Y-%m-%d").date()
            with get_db_session() as session:
                row = session.query(RiskKillSwitchState).filter_by(scope=self.scope).first()
                if not row:
                    row = RiskKillSwitchState(scope=self.scope)
                    session.add(row)
                row.risk_state = RiskStateStatus.HALTED.value
                row.trading_date = t_date
                row.halt_reason = reason
                row.halted_at = now_str
                session.commit()

    def reset_kill_switch(self) -> None:
        """Explicit operator reset of the Risk Kill Switch."""
        now_str = get_current_ist_time().isoformat()
        self._in_memory_state = RiskStateStatus.ACTIVE
        self._in_memory_reason = None

        if self.persist_state:
            with get_db_session() as session:
                row = session.query(RiskKillSwitchState).filter_by(scope=self.scope).first()
                if row:
                    row.risk_state = RiskStateStatus.ACTIVE.value
                    row.halt_reason = None
                    row.reset_at = now_str
                    session.commit()
        logger.info(f"[Risk Kill Switch] Explicitly reset to ACTIVE (scope={self.scope}).")

    def evaluate_daily_loss(self, portfolio: PortfolioState) -> Tuple[bool, Optional[str]]:
        """
        Verify portfolio is not HALTED and daily drawdown has not breached max_daily_loss_pct.
        If breached, trips kill switch immediately and returns (False, reason).
        """
        # 1. Explicit portfolio HALTED check
        if portfolio.risk_state == RiskStateStatus.HALTED:
            reason = portfolio.halt_reason or "PORTFOLIO_STATE_HALTED"
            self.trip_kill_switch(portfolio.trading_date, reason)
            return False, f"RISK_HALTED: {reason}"

        # 2. Persistent kill switch check
        ks_status, ks_reason = self.get_kill_switch_status(portfolio.trading_date)
        if ks_status == RiskStateStatus.HALTED:
            return False, f"KILL_SWITCH_HALTED: {ks_reason}"

        # 3. Daily P&L limit check
        max_loss_amt = portfolio.account_equity * (self.config.max_daily_loss_pct / 100.0)
        total_pnl = portfolio.total_daily_pnl
        if total_pnl <= -max_loss_amt:
            halt_msg = (
                f"DAILY_LOSS_LIMIT_BREACHED: Daily P&L ₹{total_pnl:,.2f} "
                f"reached loss limit -₹{max_loss_amt:,.2f} ({self.config.max_daily_loss_pct}%)"
            )
            self.trip_kill_switch(portfolio.trading_date, halt_msg)
            return False, halt_msg

        return True, None

