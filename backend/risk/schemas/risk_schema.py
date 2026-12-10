"""
Risk Management Schemas for PS-02.
Standardizes PortfolioState, OpenPosition, and RiskDecision contracts
shared by RiskEngine, TradingOrchestrator, Backtesting Engine, and MockBroker.
"""

from enum import Enum
from typing import List, Dict, Any, Optional
from pydantic import BaseModel, Field


class RiskDecisionType(str, Enum):
    """Final deterministic verdict from the Risk Management Engine."""
    APPROVED = "APPROVED"
    APPROVED_WITH_RESTRICTIONS = "APPROVED_WITH_RESTRICTIONS"
    REJECTED = "REJECTED"


class RiskStateStatus(str, Enum):
    """Session-level kill switch status."""
    ACTIVE = "ACTIVE"
    HALTED = "HALTED"


class OpenPosition(BaseModel):
    """Represents an existing open position in the simulated portfolio."""
    symbol: str
    quantity: int = Field(..., gt=0)
    entry_price: float = Field(..., gt=0.0)
    stop_loss: float = Field(..., gt=0.0)
    current_price: Optional[float] = None
    sector: Optional[str] = None
    sector_is_missing: bool = False

    @property
    def market_value(self) -> float:
        px = self.current_price if (self.current_price and self.current_price > 0) else self.entry_price
        return round(self.quantity * px, 2)

    @property
    def open_risk_amount(self) -> float:
        rps = max(0.0, self.entry_price - self.stop_loss)
        return round(self.quantity * rps, 2)


class PortfolioState(BaseModel):
    """Snapshot of paper-trading portfolio state evaluated by the Risk Engine."""
    account_equity: float = Field(..., gt=0.0)
    available_capital: float = Field(..., ge=0.0)
    invested_capital: float = Field(default=0.0, ge=0.0)
    daily_realized_pnl: float = 0.0
    daily_unrealized_pnl: float = 0.0
    open_positions: List[OpenPosition] = Field(default_factory=list)
    trading_date: str
    risk_state: RiskStateStatus = RiskStateStatus.ACTIVE
    halt_reason: Optional[str] = None

    @property
    def total_daily_pnl(self) -> float:
        return round(self.daily_realized_pnl + self.daily_unrealized_pnl, 2)

    @property
    def current_exposure_pct(self) -> float:
        total_inv = sum(p.market_value for p in self.open_positions) if self.open_positions else self.invested_capital
        return round((total_inv / self.account_equity) * 100.0, 2) if self.account_equity > 0 else 0.0

    @property
    def total_open_risk_amount(self) -> float:
        return round(sum(p.open_risk_amount for p in self.open_positions), 2)


class RiskDecision(BaseModel):
    """Auditable Risk Management Engine decision for a single TradePlan."""
    risk_decision_id: str
    trade_plan_id: str
    symbol: str
    decision: RiskDecisionType
    approved_quantity: int = Field(default=0, ge=0)
    approved_capital: float = Field(default=0.0, ge=0.0)
    risk_amount: float = Field(default=0.0, ge=0.0)
    risk_percentage: float = Field(default=0.0, ge=0.0)
    portfolio_exposure: float = Field(default=0.0, ge=0.0, description="Projected total portfolio exposure %")
    sector_exposure: float = Field(default=0.0, ge=0.0, description="Projected sector exposure %")
    rejection_reasons: List[str] = Field(default_factory=list)
    warnings: List[str] = Field(default_factory=list)
    risk_checks: Dict[str, str] = Field(default_factory=dict, description="Check name -> PASS / FAIL / WARN / SKIPPED")
    sizing_details: Dict[str, Any] = Field(default_factory=dict)
    evaluated_at: str
    risk_config_version: str
    risk_config_hash: str
    explanation: str = ""

