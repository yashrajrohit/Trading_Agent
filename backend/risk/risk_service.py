"""
Public Risk Service for PS-02.
Callable independently by TradingOrchestrator, Backtesting Engine, MockBroker, or CLI.
"""

from typing import List, Dict, Optional, Tuple
import pandas as pd

from backend.strategy.schemas.trade_plan_schema import TradePlan
from backend.risk.risk_config import RiskConfig
from backend.risk.risk_engine import RiskEngine
from backend.risk.drawdown_monitor import DrawdownMonitor
from backend.risk.schemas.risk_schema import (
    PortfolioState,
    OpenPosition,
    RiskDecision,
    RiskDecisionType,
    RiskStateStatus,
)
from backend.utils.logger import get_logger

logger = get_logger("risk_service")


class RiskService:
    """High-level interface for trade-level & portfolio-level risk evaluation."""

    def __init__(
        self,
        config: Optional[RiskConfig] = None,
        persist_kill_switch: bool = True,
        scope: str = "GLOBAL_PAPER",
    ):
        self.config = config or RiskConfig()
        self.drawdown_monitor = DrawdownMonitor(self.config, persist_state=persist_kill_switch, scope=scope)
        self.engine = RiskEngine(self.config, drawdown_monitor=self.drawdown_monitor, persist_kill_switch=persist_kill_switch)

    def create_default_portfolio_state(self, trading_date: str) -> PortfolioState:
        """Initialize paper portfolio state from config and persisted kill-switch state."""
        ks_status, ks_reason = self.drawdown_monitor.get_kill_switch_status(trading_date)
        return PortfolioState(
            account_equity=self.config.starting_paper_capital,
            available_capital=self.config.starting_paper_capital,
            invested_capital=0.0,
            daily_realized_pnl=0.0,
            daily_unrealized_pnl=0.0,
            open_positions=[],
            trading_date=trading_date,
            risk_state=ks_status,
            halt_reason=ks_reason,
        )

    def evaluate_single_plan(
        self,
        plan: TradePlan,
        portfolio: Optional[PortfolioState] = None,
        price_history_map: Optional[Dict[str, pd.DataFrame]] = None,
    ) -> RiskDecision:
        """Evaluate a single TradePlan against current or default PortfolioState."""
        port = portfolio or self.create_default_portfolio_state(plan.trading_date)
        return self.engine.evaluate_trade_plan(plan, port, price_history_map=price_history_map)

    def evaluate_batch(
        self,
        plans: List[TradePlan],
        initial_portfolio: Optional[PortfolioState] = None,
        price_history_map: Optional[Dict[str, pd.DataFrame]] = None,
    ) -> Tuple[List[RiskDecision], PortfolioState]:
        """
        Evaluate a batch of TradePlans sequentially while maintaining a projected
        portfolio state so cumulative capital, open position count, and sector
        limits are never breached across concurrent pre-market approvals.
        Does NOT mutate `initial_portfolio`.
        """
        if not plans:
            ref_port = initial_portfolio.model_copy(deep=True) if initial_portfolio else self.create_default_portfolio_state("1970-01-01")
            return [], ref_port

        base_port = initial_portfolio or self.create_default_portfolio_state(plans[0].trading_date)
        sim_port = base_port.model_copy(deep=True)

        decisions: List[RiskDecision] = []
        for plan in plans:
            dec = self.engine.evaluate_trade_plan(plan, sim_port, price_history_map=price_history_map)
            decisions.append(dec)

            if dec.decision in {RiskDecisionType.APPROVED, RiskDecisionType.APPROVED_WITH_RESTRICTIONS} and dec.approved_quantity > 0:
                sim_port.available_capital = round(max(0.0, sim_port.available_capital - dec.approved_capital), 2)
                sim_port.invested_capital = round(sim_port.invested_capital + dec.approved_capital, 2)
                sim_port.open_positions.append(
                    OpenPosition(
                        symbol=plan.symbol,
                        quantity=dec.approved_quantity,
                        entry_price=plan.entry_price,
                        stop_loss=plan.stop_loss,
                        current_price=plan.entry_price,
                        sector=plan.sector,
                        sector_is_missing=plan.sector_is_missing,
                    )
                )

            # Sync halted state if daily loss kill switch tripped during evaluation
            ks_status, ks_reason = self.drawdown_monitor.get_kill_switch_status(sim_port.trading_date)
            if ks_status == RiskStateStatus.HALTED:
                sim_port.risk_state = RiskStateStatus.HALTED
                sim_port.halt_reason = ks_reason

        approved_cnt = sum(1 for d in decisions if d.decision != RiskDecisionType.REJECTED)
        logger.info(
            f"[RiskService] Batch evaluated {len(plans)} plans | approved={approved_cnt} | "
            f"rejected={len(plans) - approved_cnt} | projected_exposure={sim_port.current_exposure_pct:.1f}%"
        )
        return decisions, sim_port

