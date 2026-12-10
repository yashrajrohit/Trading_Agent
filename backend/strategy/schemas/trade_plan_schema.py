"""
TradePlan Schema for PS-02 Trade Planning Engine.
Represents a validated hypothetical trade proposal ready for Risk Engine evaluation.
A TradePlan is NOT an order and is NOT approved for execution until RiskDecision=APPROVED.
"""

from enum import Enum
from typing import List, Dict, Any, Optional
from pydantic import BaseModel, Field

from backend.strategy.schemas.signal_schema import TradeDirection


class PlanStatus(str, Enum):
    """Lifecycle status of a trade plan prior to execution."""
    DRAFT = "DRAFT"
    VALID = "VALID"
    INVALID = "INVALID"
    REJECTED = "REJECTED"


class TradePlan(BaseModel):
    """Structured hypothetical trade proposal traceable to watchlist and strategy signal."""
    trade_plan_id: str
    signal_id: str
    watchlist_id: str
    symbol: str
    company_name: Optional[str] = None
    sector: Optional[str] = None
    sector_is_missing: bool = Field(
        default=False,
        description="True when real Stock.sector is missing/fallback rather than authoritative sector metadata",
    )
    strategy_id: str
    strategy_name: str
    strategy_version: str
    direction: TradeDirection = TradeDirection.LONG

    reference_price: float
    entry_price: float
    stop_loss: float
    target_price: float
    entry_method: str = ""
    stop_loss_method: str = ""
    target_method: str = ""
    execution_assumption: str = "NEXT_SESSION_OPEN_OR_TRIGGER"

    quantity: int = Field(default=0, ge=0, description="Proposed/preliminary whole-share quantity (Risk Engine assigns authoritative approved_quantity)")
    risk_per_share: float = 0.0
    potential_reward_per_share: float = 0.0
    reward_risk_ratio: float = 0.0
    capital_required: float = 0.0
    maximum_loss: float = 0.0
    expected_gain: float = 0.0
    estimated_cost_pct: float = 0.0
    holding_period_estimate: str = "3-15 trading sessions"

    market_regime: str
    watchlist_rank: Optional[int] = None
    watchlist_score: Optional[float] = None
    signal_strength: float = 0.0
    confidence: float = 0.0

    trade_rationale: str = ""
    invalidation_conditions: List[str] = Field(default_factory=list)
    validation_errors: List[str] = Field(default_factory=list)
    created_at: str
    trading_date: str
    strategy_config_hash: str
    plan_status: PlanStatus = PlanStatus.DRAFT

