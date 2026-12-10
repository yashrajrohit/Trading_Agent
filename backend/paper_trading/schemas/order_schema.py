"""
Order Management System Schemas & State Machine Transitions for PS-03 MockBroker.
"""

from enum import Enum
from typing import Dict, Set, Optional, List, Any
from pydantic import BaseModel, Field


class PaperOrderType(str, Enum):
    MARKET = "MARKET"
    LIMIT = "LIMIT"
    STOP_MARKET = "STOP_MARKET"
    STOP_LIMIT = "STOP_LIMIT"


class PaperOrderSide(str, Enum):
    BUY = "BUY"
    SELL = "SELL"


class PaperTimeInForce(str, Enum):
    DAY = "DAY"
    GTC = "GTC"


class PaperOrderStatus(str, Enum):
    CREATED = "CREATED"
    PENDING_VALIDATION = "PENDING_VALIDATION"
    REJECTED = "REJECTED"
    PENDING_RISK_APPROVAL = "PENDING_RISK_APPROVAL"
    RISK_REJECTED = "RISK_REJECTED"
    SUBMITTED = "SUBMITTED"
    BROKER_REJECTED = "BROKER_REJECTED"
    ACCEPTED = "ACCEPTED"
    PARTIALLY_FILLED = "PARTIALLY_FILLED"
    FILLED = "FILLED"
    CANCELLED = "CANCELLED"
    EXPIRED = "EXPIRED"


TERMINAL_ORDER_STATUSES: Set[PaperOrderStatus] = {
    PaperOrderStatus.REJECTED,
    PaperOrderStatus.RISK_REJECTED,
    PaperOrderStatus.BROKER_REJECTED,
    PaperOrderStatus.FILLED,
    PaperOrderStatus.CANCELLED,
    PaperOrderStatus.EXPIRED,
}

ACTIVE_OPEN_ORDER_STATUSES: Set[PaperOrderStatus] = {
    PaperOrderStatus.SUBMITTED,
    PaperOrderStatus.ACCEPTED,
    PaperOrderStatus.PARTIALLY_FILLED,
}

VALID_ORDER_TRANSITIONS: Dict[PaperOrderStatus, Set[PaperOrderStatus]] = {
    PaperOrderStatus.CREATED: {PaperOrderStatus.PENDING_VALIDATION, PaperOrderStatus.REJECTED},
    PaperOrderStatus.PENDING_VALIDATION: {
        PaperOrderStatus.PENDING_RISK_APPROVAL,
        PaperOrderStatus.REJECTED,
    },
    PaperOrderStatus.PENDING_RISK_APPROVAL: {
        PaperOrderStatus.SUBMITTED,
        PaperOrderStatus.RISK_REJECTED,
    },
    PaperOrderStatus.SUBMITTED: {
        PaperOrderStatus.ACCEPTED,
        PaperOrderStatus.BROKER_REJECTED,
        PaperOrderStatus.CANCELLED,
    },
    PaperOrderStatus.ACCEPTED: {
        PaperOrderStatus.PARTIALLY_FILLED,
        PaperOrderStatus.FILLED,
        PaperOrderStatus.CANCELLED,
        PaperOrderStatus.EXPIRED,
    },
    PaperOrderStatus.PARTIALLY_FILLED: {
        PaperOrderStatus.PARTIALLY_FILLED,
        PaperOrderStatus.FILLED,
        PaperOrderStatus.CANCELLED,
        PaperOrderStatus.EXPIRED,
    },
    PaperOrderStatus.REJECTED: set(),
    PaperOrderStatus.RISK_REJECTED: set(),
    PaperOrderStatus.BROKER_REJECTED: set(),
    PaperOrderStatus.FILLED: set(),
    PaperOrderStatus.CANCELLED: set(),
    PaperOrderStatus.EXPIRED: set(),
}


class PaperOrder(BaseModel):
    """Complete timezone-aware order contract inside PS-03 OMS and MockBroker."""
    order_id: str
    broker_order_id: Optional[str] = None
    client_order_id: str
    account_id: str
    symbol: str
    exchange: str = "NSE"
    side: PaperOrderSide
    order_type: PaperOrderType
    quantity: int = Field(..., gt=0)
    filled_quantity: int = Field(default=0, ge=0)
    remaining_quantity: int = Field(default=0, ge=0)
    limit_price: Optional[float] = None
    trigger_price: Optional[float] = None
    average_fill_price: Optional[float] = None
    order_status: PaperOrderStatus = PaperOrderStatus.CREATED
    time_in_force: PaperTimeInForce = PaperTimeInForce.DAY
    stop_triggered: bool = False
    trigger_recorded_at: Optional[str] = None
    eligible_at: Optional[str] = None
    submitted_at: str
    accepted_at: Optional[str] = None
    first_fill_at: Optional[str] = None
    completed_at: Optional[str] = None
    expiry_at: Optional[str] = None
    strategy_id: Optional[str] = None
    trade_plan_id: Optional[str] = None
    risk_approval_id: Optional[str] = None
    planned_stop_loss: Optional[float] = None
    planned_target_price: Optional[float] = None
    sector: Optional[str] = None
    rejection_reason: Optional[str] = None
    cancellation_reason: Optional[str] = None
    execution_metadata: Dict[str, Any] = Field(default_factory=dict)


class OrderValidationResult(BaseModel):
    is_valid: bool
    errors: List[str] = Field(default_factory=list)
    warnings: List[str] = Field(default_factory=list)
    normalized_limit_price: Optional[float] = None
    normalized_trigger_price: Optional[float] = None


class OrderModificationRequest(BaseModel):
    """Atomic modification request for an open ACCEPTED / PARTIALLY_FILLED order."""
    new_quantity: Optional[int] = Field(default=None, gt=0)
    new_limit_price: Optional[float] = Field(default=None, gt=0.0)
    new_trigger_price: Optional[float] = Field(default=None, gt=0.0)
    reason: str = "USER_MODIFICATION"

