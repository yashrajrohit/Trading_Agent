"""
Account, Cash Ledger Transaction, Snapshot, and Isolated Kill-Switch Schemas for PS-03.
"""

from enum import Enum
from typing import Dict, Any, Optional, List
from pydantic import BaseModel, Field

from backend.paper_trading.config.paper_config import PaperAccountConfig


class AccountType(str, Enum):
    DEFAULT = "DEFAULT"
    STRATEGY_ISOLATED = "STRATEGY_ISOLATED"
    EXPERIMENTAL = "EXPERIMENTAL"


class AccountStatus(str, Enum):
    ACTIVE = "ACTIVE"
    PAUSED = "PAUSED"
    SUSPENDED = "SUSPENDED"
    CLOSED = "CLOSED"


class PaperKillSwitchStatus(str, Enum):
    """Independent per-account kill switch status (never auto-reactivated on restart)."""
    ACTIVE = "ACTIVE"
    WARNING = "WARNING"
    HALTED = "HALTED"


class PaperRiskState(BaseModel):
    """Isolated risk state per paper trading account."""
    account_id: str
    status: PaperKillSwitchStatus = PaperKillSwitchStatus.ACTIVE
    reason: Optional[str] = None
    updated_at: Optional[str] = None
    daily_loss_utilization_pct: float = 0.0
    exposure_utilization_pct: float = 0.0
    reconciliation_halted: bool = False


class PaperAccount(BaseModel):
    """Full state contract of an isolated paper trading account."""
    account_id: str
    account_name: str
    account_type: AccountType = AccountType.DEFAULT
    account_status: AccountStatus = AccountStatus.ACTIVE
    initial_capital: float = Field(default=1_000_000.0, gt=0.0)
    current_cash: float = Field(default=1_000_000.0, ge=0.0)
    available_cash: float = Field(default=1_000_000.0, ge=0.0)
    reserved_cash: float = Field(default=0.0, ge=0.0)
    deployed_capital: float = Field(default=0.0, ge=0.0)
    realized_pnl: float = 0.0
    unrealized_pnl: float = 0.0
    total_equity: float = Field(default=1_000_000.0, ge=0.0)
    buying_power: float = Field(default=1_000_000.0, ge=0.0)
    kill_switch_state: PaperKillSwitchStatus = PaperKillSwitchStatus.ACTIVE
    kill_switch_reason: Optional[str] = None
    kill_switch_updated_at: Optional[str] = None
    config: PaperAccountConfig = Field(default_factory=PaperAccountConfig)
    config_hash: str = ""
    created_at: str
    updated_at: str


class TransactionType(str, Enum):
    INITIAL_DEPOSIT = "INITIAL_DEPOSIT"
    CASH_RESERVATION = "CASH_RESERVATION"
    RESERVATION_RELEASE = "RESERVATION_RELEASE"
    BUY_FILL = "BUY_FILL"
    SELL_FILL = "SELL_FILL"
    DIVIDEND_CREDIT = "DIVIDEND_CREDIT"
    CORPORATE_ACTION_ADJUSTMENT = "CORPORATE_ACTION_ADJUSTMENT"


class PaperTransaction(BaseModel):
    """Immutable financial ledger entry strictly linked to a specific account_id."""
    transaction_id: str
    account_id: str
    transaction_type: TransactionType
    symbol: Optional[str] = None
    order_id: Optional[str] = None
    fill_id: Optional[str] = None
    cash_delta: float
    cash_balance_after: float
    fees: float = 0.0
    realized_pnl_delta: float = 0.0
    timestamp: str
    description: str
    metadata: Dict[str, Any] = Field(default_factory=dict)


class PaperAccountSnapshot(BaseModel):
    """Point-in-time paper account valuation snapshot."""
    snapshot_id: str
    account_id: str
    session_date: str
    timestamp: str
    current_cash: float
    available_cash: float
    reserved_cash: float
    deployed_capital: float
    realized_pnl: float
    unrealized_pnl: float
    total_equity: float
    daily_return_pct: float = 0.0
    cumulative_return_pct: float = 0.0
    drawdown_pct: float = 0.0
    open_positions_count: int = 0
    stale_position_symbols: List[str] = Field(default_factory=list)
    market_regime: str = "UNKNOWN"

