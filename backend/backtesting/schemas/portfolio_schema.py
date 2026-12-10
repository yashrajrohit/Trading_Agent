"""
Portfolio & Trade Accounting Schemas for PS-02 Backtesting Engine.
"""

from enum import Enum
from typing import List, Optional, Dict, Any
from pydantic import BaseModel, Field


class PositionStatus(str, Enum):
    OPEN = "OPEN"
    PARTIALLY_CLOSED = "PARTIALLY_CLOSED"
    CLOSED = "CLOSED"


class SimulatedPosition(BaseModel):
    """Lifecycle state of an active or closed simulated equity position."""
    position_id: str
    symbol: str
    strategy_id: str
    entry_order_id: str
    entry_timestamp: str
    entry_date: str
    entry_price: float
    quantity: int = Field(..., gt=0)
    remaining_quantity: int = Field(..., ge=0)
    stop_loss: float
    target_price: float
    risk_per_share: float = 0.0
    sector: Optional[str] = None
    sector_is_missing: bool = False
    entry_regime: str = "UNKNOWN"
    entry_cost: float = 0.0
    exit_cost: float = 0.0
    slippage_cost: float = 0.0
    realized_pnl: float = 0.0
    unrealized_pnl: float = 0.0
    last_mark_price: float = 0.0
    is_stale_valuation: bool = False
    holding_sessions: int = 0
    position_status: PositionStatus = PositionStatus.OPEN
    exit_timestamp: Optional[str] = None
    exit_date: Optional[str] = None
    exit_price: Optional[float] = None
    exit_reason: Optional[str] = None


class BacktestTrade(BaseModel):
    """Completed round-trip (or closed leg) trade record."""
    trade_id: str
    backtest_id: str
    position_id: str
    symbol: str
    strategy_id: str
    entry_date: str
    exit_date: str
    entry_price: float
    exit_price: float
    quantity: int = Field(..., gt=0)
    gross_pnl: float
    transaction_cost: float
    slippage_cost: float = 0.0
    net_pnl: float
    return_pct: float
    risk_amount: float
    realized_r_multiple: Optional[float] = None
    holding_period: int
    exit_reason: str
    entry_regime: str = "UNKNOWN"
    sector: Optional[str] = None


class PortfolioSnapshot(BaseModel):
    """Daily end-of-session mark-to-market snapshot for equity curve & drawdown."""
    snapshot_id: str
    backtest_id: str
    timestamp: str
    cash: float
    reserved_cash: float = 0.0
    invested_capital: float
    market_value: float
    realized_pnl: float
    unrealized_pnl: float
    total_equity: float
    daily_pnl: float = 0.0
    daily_return: float = 0.0
    drawdown: float = 0.0
    open_positions: int = 0
    portfolio_exposure: float = 0.0
    market_regime: str = "UNKNOWN"
    stale_valuation_symbols: List[str] = Field(default_factory=list)


class CorporateActionEvent(BaseModel):
    """Explicit corporate action record (split, bonus, dividend, delisting)."""
    symbol: str
    ex_date: str
    action_type: str  # SPLIT, BONUS, DIVIDEND, DELISTING
    ratio: float = 1.0  # e.g., 2.0 for 2-for-1 split or 1:1 bonus
    cash_dividend_per_share: float = 0.0
    notes: Optional[str] = None

