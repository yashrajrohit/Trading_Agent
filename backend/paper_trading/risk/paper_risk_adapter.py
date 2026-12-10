"""
Paper Risk Adapter for PS-03.
Bridges isolated PaperAccount + PaperPositions cleanly into the authoritative PS-02
RiskService while maintaining an independent persisted kill switch per account_id
that NEVER mutates Backtesting state, GLOBAL_PAPER, or other paper accounts.
"""

from datetime import datetime
from typing import Dict, List, Optional, Tuple
import pandas as pd

from backend.paper_trading.market.market_session_manager import MarketSessionManager
from backend.paper_trading.schemas.account_schema import (
    PaperAccount,
    PaperKillSwitchStatus,
    PaperRiskState,
)
from backend.paper_trading.schemas.fill_schema import PaperPosition
from backend.risk.risk_service import RiskService
from backend.risk.schemas.risk_schema import (
    OpenPosition,
    PortfolioState,
    RiskDecision,
    RiskDecisionType,
    RiskStateStatus,
)
from backend.strategy.schemas.trade_plan_schema import TradePlan
from backend.utils.logger import get_logger

logger = get_logger("paper_risk_adapter")


class PaperRiskAdapter:
    """Connects a single isolated PaperAccount to the real PS-02 RiskService."""

    def __init__(self, account: PaperAccount):
        self.account = account
        # Never persist to GLOBAL_PAPER DrawdownMonitor table; per-account kill-switch state
        # lives strictly inside PaperAccountRecord (never auto-reset on app restart).
        self.risk_service = RiskService(
            config=account.config.risk_config,
            persist_kill_switch=False,
            scope=f"PAPER_{account.account_id}",
        )
        # Ensure RiskService uses the paper account's starting capital for baseline checks
        self.risk_service.config = account.config.risk_config.model_copy(
            update={"starting_paper_capital": account.initial_capital}
        )
        self.risk_service.engine.config = self.risk_service.config

    def build_portfolio_state(
        self,
        trading_date: str,
        positions: List[PaperPosition],
        daily_realized_pnl: float = 0.0,
    ) -> PortfolioState:
        """Translate PaperAccount + open positions into RiskService PortfolioState."""
        open_pos_list: List[OpenPosition] = []
        for p in positions:
            if p.net_quantity <= 0:
                continue
            stop_est = round(p.average_entry_price * 0.95, 2) if p.average_entry_price > 0 else 0.01
            open_pos_list.append(
                OpenPosition(
                    symbol=p.symbol,
                    quantity=p.net_quantity,
                    entry_price=max(0.01, p.average_entry_price),
                    stop_loss=max(0.01, stop_est),
                    current_price=p.current_price if p.current_price > 0 else p.average_entry_price,
                    sector=p.sector,
                    sector_is_missing=(p.sector is None),
                )
            )

        ks_enum = (
            RiskStateStatus.HALTED
            if self.account.kill_switch_state == PaperKillSwitchStatus.HALTED
            else RiskStateStatus.ACTIVE
        )

        return PortfolioState(
            account_equity=max(1.0, self.account.total_equity),
            available_capital=max(0.0, self.account.available_cash),
            invested_capital=max(0.0, self.account.deployed_capital),
            daily_realized_pnl=round(daily_realized_pnl, 2),
            daily_unrealized_pnl=round(self.account.unrealized_pnl, 2),
            open_positions=open_pos_list,
            trading_date=trading_date,
            risk_state=ks_enum,
            halt_reason=self.account.kill_switch_reason,
        )

    def evaluate_trade_plans(
        self,
        plans: List[TradePlan],
        trading_date: str,
        positions: List[PaperPosition],
        price_history_map: Optional[Dict[str, pd.DataFrame]] = None,
        daily_realized_pnl: float = 0.0,
        as_of: Optional[datetime] = None,
    ) -> Tuple[List[RiskDecision], PortfolioState]:
        """Validate batch of TradePlans through authoritative RiskService."""
        port_state = self.build_portfolio_state(
            trading_date=trading_date,
            positions=positions,
            daily_realized_pnl=daily_realized_pnl,
        )
        decisions, proj_port = self.risk_service.evaluate_batch(
            plans=plans,
            initial_portfolio=port_state,
            price_history_map=price_history_map,
        )

        # Sync independent per-account kill switch if daily loss limit breached
        ks_status, ks_reason = self.risk_service.drawdown_monitor.get_kill_switch_status(trading_date)
        if ks_status == RiskStateStatus.HALTED:
            self.trip_kill_switch(ks_reason or "DAILY_LOSS_LIMIT_BREACHED", as_of=as_of)

        return decisions, proj_port

    def evaluate_single_plan(
        self,
        plan: TradePlan,
        positions: List[PaperPosition],
        price_history_map: Optional[Dict[str, pd.DataFrame]] = None,
        daily_realized_pnl: float = 0.0,
        as_of: Optional[datetime] = None,
    ) -> RiskDecision:
        decisions, _ = self.evaluate_trade_plans(
            plans=[plan],
            trading_date=plan.trading_date,
            positions=positions,
            price_history_map=price_history_map,
            daily_realized_pnl=daily_realized_pnl,
            as_of=as_of,
        )
        return decisions[0]

    def evaluate_daily_loss_and_warning(
        self,
        daily_total_pnl: float,
        as_of: Optional[datetime] = None,
    ) -> PaperRiskState:
        """Update WARNING / HALTED kill switch states based on daily P&L vs risk config limit."""
        now_iso = MarketSessionManager.ensure_ist(as_of).isoformat()
        equity = max(1.0, self.account.total_equity)
        max_loss_pct = self.risk_service.config.max_daily_loss_pct
        max_loss_amt = equity * (max_loss_pct / 100.0)
        util_pct = round(max(0.0, (-daily_total_pnl / max_loss_amt) * 100.0), 2) if max_loss_amt > 0 else 0.0
        exp_pct = round((self.account.deployed_capital / equity) * 100.0, 2)

        if self.account.kill_switch_state == PaperKillSwitchStatus.HALTED:
            pass  # Remain HALTED until explicit operator recovery!
        elif util_pct >= 100.0:
            self.trip_kill_switch(
                f"DAILY_LOSS_LIMIT_BREACHED ({util_pct:.1f}% of {max_loss_pct}% limit)",
                as_of=as_of,
            )
        elif util_pct >= 75.0:
            self.account.kill_switch_state = PaperKillSwitchStatus.WARNING
            self.account.kill_switch_reason = f"APPROACHING_DAILY_LOSS_LIMIT ({util_pct:.1f}%)"
            self.account.kill_switch_updated_at = now_iso

        return PaperRiskState(
            account_id=self.account.account_id,
            status=self.account.kill_switch_state,
            reason=self.account.kill_switch_reason,
            updated_at=self.account.kill_switch_updated_at,
            daily_loss_utilization_pct=util_pct,
            exposure_utilization_pct=exp_pct,
        )

    def trip_kill_switch(self, reason: str, as_of: Optional[datetime] = None) -> None:
        now_iso = MarketSessionManager.ensure_ist(as_of).isoformat()
        self.account.kill_switch_state = PaperKillSwitchStatus.HALTED
        self.account.kill_switch_reason = reason
        self.account.kill_switch_updated_at = now_iso
        logger.warning(f"[PaperRisk:{self.account.account_id}] Kill Switch HALTED: {reason}")

    def recover_kill_switch(self, operator_note: str = "EXPLICIT_OPERATOR_RESET", as_of: Optional[datetime] = None) -> None:
        """Explicit recovery procedure required to reactivate a HALTED paper account."""
        now_iso = MarketSessionManager.ensure_ist(as_of).isoformat()
        self.account.kill_switch_state = PaperKillSwitchStatus.ACTIVE
        self.account.kill_switch_reason = None
        self.account.kill_switch_updated_at = now_iso
        self.risk_service.drawdown_monitor.reset_kill_switch()
        logger.info(f"[PaperRisk:{self.account.account_id}] Kill switch recovered -> ACTIVE ({operator_note})")

