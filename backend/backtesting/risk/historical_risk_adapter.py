"""
Historical Risk Adapter for PS-02 Event-Driven Backtesting Engine.
Bridges backtest PortfolioManager / PositionManager state to the real RiskService
while guaranteeing strict isolation from live/paper kill-switch state.
"""

from typing import Dict, List, Optional, Tuple
import pandas as pd

from backend.strategy.schemas.trade_plan_schema import TradePlan
from backend.risk.risk_config import RiskConfig
from backend.risk.risk_service import RiskService
from backend.risk.schemas.risk_schema import (
    PortfolioState,
    OpenPosition,
    RiskDecision,
    RiskDecisionType,
    RiskStateStatus,
)
from backend.backtesting.portfolio.portfolio_manager import PortfolioManager
from backend.backtesting.portfolio.position_manager import PositionManager


class HistoricalRiskAdapter:
    """Connects simulated historical portfolio state to the real RiskService."""

    def __init__(self, backtest_id: str, risk_config: Optional[RiskConfig] = None):
        self.backtest_id = backtest_id
        self.risk_config = risk_config or RiskConfig()
        # Isolated in-memory DrawdownMonitor keyed by backtest_id (never touches GLOBAL_PAPER SQLite state)
        self.risk_service = RiskService(
            config=self.risk_config,
            persist_kill_switch=False,
            scope=f"BACKTEST_{backtest_id}",
        )
        self.total_approvals = 0
        self.total_rejections = 0
        self.kill_switch_trips = 0
        self.daily_loss_breaches = 0
        self._halted_dates: set = set()

    def build_historical_portfolio_state(
        self,
        trading_date: str,
        portfolio_mgr: PortfolioManager,
        position_mgr: PositionManager,
        daily_realized_pnl: float,
    ) -> PortfolioState:
        """Construct authoritative PortfolioState at `trading_date`."""
        open_pos_schemas: List[OpenPosition] = []
        market_val_sum = 0.0

        for pos in position_mgr.get_open_positions():
            mark_px = pos.last_mark_price if pos.last_mark_price > 0 else pos.entry_price
            market_val_sum += mark_px * pos.remaining_quantity
            open_pos_schemas.append(
                OpenPosition(
                    symbol=pos.symbol,
                    quantity=pos.remaining_quantity,
                    entry_price=pos.entry_price,
                    stop_loss=pos.stop_loss,
                    current_price=mark_px,
                    sector=pos.sector,
                    sector_is_missing=pos.sector_is_missing,
                )
            )

        # Include pending buy orders as reserved/invested capacity so concurrent pending entries don't breach exposure
        total_equity = round(portfolio_mgr.cash + market_val_sum, 2)
        avail_cap = portfolio_mgr.available_cash
        invested = round(market_val_sum + portfolio_mgr.total_reserved_cash, 2)
        daily_unrl = round(sum(p.unrealized_pnl for p in position_mgr.get_open_positions()), 2)

        ks_status, ks_reason = self.risk_service.drawdown_monitor.get_kill_switch_status(trading_date)

        return PortfolioState(
            account_equity=max(1.0, total_equity),
            available_capital=avail_cap,
            invested_capital=invested,
            daily_realized_pnl=round(daily_realized_pnl, 2),
            daily_unrealized_pnl=daily_unrl,
            open_positions=open_pos_schemas,
            trading_date=trading_date,
            risk_state=ks_status,
            halt_reason=ks_reason,
        )

    def evaluate_plans(
        self,
        plans: List[TradePlan],
        trading_date: str,
        portfolio_mgr: PortfolioManager,
        position_mgr: PositionManager,
        daily_realized_pnl: float = 0.0,
        price_history_map: Optional[Dict[str, pd.DataFrame]] = None,
    ) -> List[Tuple[TradePlan, RiskDecision]]:
        """Evaluate TradePlans via real RiskService against updated historical PortfolioState."""
        if not plans:
            return []

        hist_state = self.build_historical_portfolio_state(
            trading_date=trading_date,
            portfolio_mgr=portfolio_mgr,
            position_mgr=position_mgr,
            daily_realized_pnl=daily_realized_pnl,
        )

        decisions, _ = self.risk_service.evaluate_batch(
            plans=plans,
            initial_portfolio=hist_state,
            price_history_map=price_history_map,
        )

        # Track metrics & kill switch trips
        ks_status, _ = self.risk_service.drawdown_monitor.get_kill_switch_status(trading_date)
        if ks_status == RiskStateStatus.HALTED and trading_date not in self._halted_dates:
            self._halted_dates.add(trading_date)
            self.kill_switch_trips += 1
            self.daily_loss_breaches += 1

        results: List[Tuple[TradePlan, RiskDecision]] = []
        for plan, dec in zip(plans, decisions):
            if dec.decision in {RiskDecisionType.APPROVED, RiskDecisionType.APPROVED_WITH_RESTRICTIONS}:
                self.total_approvals += 1
            else:
                self.total_rejections += 1
            results.append((plan, dec))

        return results

