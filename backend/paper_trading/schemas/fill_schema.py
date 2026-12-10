"""
Fill, Position, MarketFeed, Broker Event, Signal, and Reconciliation Schemas for PS-03.
Reuses PS-02 Backtesting CostBreakdown where appropriate.
"""

from enum import Enum
from typing import Dict, List, Optional, Any
from pydantic import BaseModel, Field

from backend.backtesting.schemas.execution_schema import CostBreakdown
from backend.paper_trading.schemas.order_schema import PaperOrderSide


class MarketQuote(BaseModel):
    """Normalized market update delivered by MarketFeedAdapter."""
    symbol: str
    exchange: str = "NSE"
    last_price: float = Field(..., gt=0.0)
    open_price: Optional[float] = None
    high_price: Optional[float] = None
    low_price: Optional[float] = None
    prev_close: Optional[float] = None
    bid_price: Optional[float] = None
    ask_price: Optional[float] = None
    traded_volume: Optional[float] = None
    cumulative_volume: Optional[float] = None
    atr_pct: Optional[float] = None
    timestamp: str
    source: str
    data_quality: str = "VALID"  # VALID, DELAYED, STALE, INVALID
    is_stale: bool = False
    is_volume_reliable: bool = True
    metadata: Dict[str, Any] = Field(default_factory=dict)


class FeedHealthStatus(BaseModel):
    connected: bool = False
    last_update_at: Optional[str] = None
    source: str = "NONE"
    subscribed_count: int = 0
    fresh_symbols: int = 0
    stale_symbols: List[str] = Field(default_factory=list)
    missing_symbols: List[str] = Field(default_factory=list)
    invalid_updates_count: int = 0
    error_message: Optional[str] = None


class PaperFill(BaseModel):
    """Confirmed simulated execution fill with itemized NSE costs & slippage audit."""
    fill_id: str
    execution_event_id: str
    order_id: str
    broker_order_id: Optional[str] = None
    account_id: str
    symbol: str
    side: PaperOrderSide
    quantity: int = Field(..., gt=0)
    reference_price: float
    fill_price: float
    slippage_bps: float = 0.0
    slippage_amount: float = 0.0
    slippage_model: str = "FIXED_BPS"
    is_gap_through: bool = False
    execution_reason: str = ""
    queue_priority_assumed: bool = False
    liquidity_note: str = ""
    cost_breakdown: CostBreakdown = Field(default_factory=CostBreakdown)
    cost_effective_date: str = "2024-10-01"
    realized_pnl: float = 0.0
    market_source: str = "UNKNOWN"
    market_timestamp: str
    fill_timestamp: str


class PaperPosition(BaseModel):
    """Current weighted-average cost position held by a paper account."""
    position_id: str
    account_id: str
    symbol: str
    net_quantity: int = Field(default=0, ge=0)
    reserved_sell_quantity: int = Field(default=0, ge=0)
    average_entry_price: float = 0.0
    total_acquisition_cost: float = 0.0
    current_price: float = 0.0
    market_value: float = 0.0
    unrealized_pnl: float = 0.0
    realized_pnl: float = 0.0
    entry_costs_paid: float = 0.0
    exit_costs_paid: float = 0.0
    slippage_paid: float = 0.0
    is_stale_valuation: bool = False
    valuation_source: Optional[str] = None
    valuation_timestamp: Optional[str] = None
    strategy_id: Optional[str] = None
    sector: Optional[str] = None
    entry_timestamp: str
    updated_at: str

    @property
    def unreserved_quantity(self) -> int:
        return max(0, self.net_quantity - self.reserved_sell_quantity)


class PaperClosedTrade(BaseModel):
    """Closed round-trip/partial leg trade summary derived from SELL fills for reporting."""
    trade_id: str
    account_id: str
    fill_id: str
    order_id: str
    symbol: str
    strategy_id: Optional[str] = None
    quantity: int
    entry_price: float
    exit_price: float
    gross_pnl: float
    transaction_cost: float
    slippage_cost: float
    net_pnl: float
    return_pct: float
    entry_timestamp: str
    exit_timestamp: str
    market_regime: str = "UNKNOWN"


class BrokerEventType(str, Enum):
    ACCOUNT_CREATED = "ACCOUNT_CREATED"
    ORDER_SUBMITTED = "ORDER_SUBMITTED"
    ORDER_ACCEPTED = "ORDER_ACCEPTED"
    ORDER_REJECTED = "ORDER_REJECTED"
    ORDER_MODIFIED = "ORDER_MODIFIED"
    ORDER_TRIGGERED = "ORDER_TRIGGERED"
    ORDER_PARTIAL_FILL = "ORDER_PARTIAL_FILL"
    ORDER_FILLED = "ORDER_FILLED"
    ORDER_CANCELLED = "ORDER_CANCELLED"
    ORDER_EXPIRED = "ORDER_EXPIRED"
    FEED_STALE_WARNING = "FEED_STALE_WARNING"
    KILL_SWITCH_TRIGGERED = "KILL_SWITCH_TRIGGERED"
    RECONCILIATION_ISSUE = "RECONCILIATION_ISSUE"
    SESSION_STATE_CHANGED = "SESSION_STATE_CHANGED"
    PROTECTIVE_STOP_CREATED = "PROTECTIVE_STOP_CREATED"
    PROTECTIVE_STOP_UPDATED = "PROTECTIVE_STOP_UPDATED"
    PROTECTIVE_STOP_CANCELLED = "PROTECTIVE_STOP_CANCELLED"
    PROTECTIVE_STOP_CRITICAL = "PROTECTIVE_STOP_CRITICAL"


class BrokerEvent(BaseModel):
    event_id: str
    account_id: str
    event_type: BrokerEventType
    order_id: Optional[str] = None
    symbol: Optional[str] = None
    severity: str = "INFO"  # INFO, WARNING, CRITICAL
    timestamp: str
    details: Dict[str, Any] = Field(default_factory=dict)


class BrokerResponse(BaseModel):
    success: bool
    message: str
    order: Optional[Any] = None
    fills: List[PaperFill] = Field(default_factory=list)
    events: List[BrokerEvent] = Field(default_factory=list)


class PaperSignalRecordSchema(BaseModel):
    """Stored SIGNAL_ONLY or AUTOMATED_PAPER signal + RiskDecision trace."""
    idempotency_key: str
    account_id: str
    trading_date: str
    symbol: str
    strategy_id: str
    signal_id: str
    trade_plan_id: str
    execution_mode: str
    risk_decision: str
    risk_decision_id: str
    approved_quantity: int = 0
    approved_capital: float = 0.0
    entry_price: float = 0.0
    stop_loss: float = 0.0
    target_price: float = 0.0
    order_submitted: bool = False
    order_id: Optional[str] = None
    market_regime: str = "UNKNOWN"
    rejection_reasons: List[str] = Field(default_factory=list)
    created_at: str


class ReconciliationSeverity(str, Enum):
    INFO = "INFO"
    WARNING = "WARNING"
    CRITICAL = "CRITICAL"


class ReconciliationDiscrepancy(BaseModel):
    code: str
    severity: ReconciliationSeverity
    symbol: Optional[str] = None
    order_id: Optional[str] = None
    expected_value: Any = None
    actual_value: Any = None
    details: str


class ReconciliationReport(BaseModel):
    reconciliation_id: str
    account_id: str
    status: str  # CLEAN, WARNING, CRITICAL_MISMATCH
    checked_at: str
    critical_count: int = 0
    warning_count: int = 0
    discrepancies: List[ReconciliationDiscrepancy] = Field(default_factory=list)
    reconstructed_cash: Optional[float] = None
    recorded_cash: Optional[float] = None
    reconstructed_positions: Dict[str, int] = Field(default_factory=dict)
    recorded_positions: Dict[str, int] = Field(default_factory=dict)

