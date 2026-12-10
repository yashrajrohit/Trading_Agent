"""
Execution Schemas for PS-02 Backtesting Engine & Future MockBroker.
Defines OrderType, OrderSide, OrderStatus, SimulatedOrder, SimulatedFill, and ExecutionReport.
"""

from enum import Enum
from typing import Optional, Dict, Any
from pydantic import BaseModel, Field


class OrderType(str, Enum):
    """Supported execution order types."""
    MARKET = "MARKET"
    LIMIT = "LIMIT"
    STOP_MARKET = "STOP_MARKET"
    STOP_LIMIT = "STOP_LIMIT"


class OrderSide(str, Enum):
    """Order side."""
    BUY = "BUY"
    SELL = "SELL"


class OrderStatus(str, Enum):
    """Lifecycle states of a simulated order."""
    PENDING = "PENDING"
    ACCEPTED = "ACCEPTED"
    PARTIALLY_FILLED = "PARTIALLY_FILLED"
    FILLED = "FILLED"
    REJECTED = "REJECTED"
    CANCELLED = "CANCELLED"
    EXPIRED = "EXPIRED"


class SimulatedOrder(BaseModel):
    """Reusable order contract shared between Backtesting Engine and MockBroker."""
    order_id: str
    backtest_id: str
    trade_plan_id: str
    signal_id: str
    symbol: str
    strategy_id: str
    order_type: OrderType = OrderType.MARKET
    side: OrderSide = OrderSide.BUY
    quantity: int = Field(..., gt=0)
    limit_price: Optional[float] = None
    stop_price: Optional[float] = None
    order_status: OrderStatus = OrderStatus.PENDING
    submitted_at: str
    eligible_execution_date: str
    expiry_date: Optional[str] = None
    filled_quantity: int = 0
    remaining_quantity: int = 0
    average_fill_price: Optional[float] = None
    stop_triggered: bool = False
    planned_stop_loss: float = 0.0
    planned_target_price: float = 0.0
    planned_risk_per_share: float = 0.0
    sector: Optional[str] = None
    sector_is_missing: bool = False
    rejection_reason: Optional[str] = None
    metadata: Dict[str, Any] = Field(default_factory=dict)


class CostBreakdown(BaseModel):
    """Detailed per-fill Indian equity transaction cost & slippage breakdown."""
    brokerage: float = 0.0
    stt: float = 0.0
    exchange_charges: float = 0.0
    sebi_charges: float = 0.0
    stamp_duty: float = 0.0
    gst: float = 0.0
    total_transaction_cost: float = 0.0
    slippage_cost: float = 0.0


class SimulatedFill(BaseModel):
    """Confirmed execution fill event with itemized costs."""
    fill_id: str
    order_id: str
    symbol: str
    side: OrderSide
    quantity: int = Field(..., gt=0)
    reference_price: float
    fill_price: float
    slippage: float = 0.0
    transaction_cost: float = 0.0
    cost_breakdown: CostBreakdown = Field(default_factory=CostBreakdown)
    fill_timestamp: str
    fill_date: str
    execution_reason: str = ""
    is_gap_through: bool = False
    is_partial_fill: bool = False


class ExecutionStatsSummary(BaseModel):
    """Aggregate execution statistics across a backtest."""
    total_orders: int = 0
    filled_orders: int = 0
    partially_filled_orders: int = 0
    rejected_orders: int = 0
    expired_orders: int = 0
    cancelled_orders: int = 0
    total_fills: int = 0
    total_slippage_cost: float = 0.0
    average_slippage_bps: float = 0.0
    gap_through_stop_events: int = 0
    ambiguous_same_candle_events: int = 0
    total_transaction_costs: float = 0.0
    total_brokerage: float = 0.0
    total_stt: float = 0.0
    total_exchange_charges: float = 0.0
    total_gst: float = 0.0
    total_stamp_duty: float = 0.0
    total_sebi_charges: float = 0.0

