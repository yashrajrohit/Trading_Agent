"""
StrategySignal Schema for PS-02 Strategy Engine.
Defines versioned, deterministic, and traceable signal data contracts.
Reusable by Strategy Engine, Trade Planner, Backtesting Engine, and MockBroker.
"""

from enum import Enum
from typing import List, Dict, Any, Optional
from pydantic import BaseModel, Field


class SignalType(str, Enum):
    """Actionable signal classifications."""
    LONG_ENTRY = "LONG_ENTRY"
    EXIT = "EXIT"          # Represented for future position-exit / backtesting compatibility
    NO_TRADE = "NO_TRADE"


class TradeDirection(str, Enum):
    """Trade side."""
    LONG = "LONG"
    NONE = "NONE"


class StrategySignal(BaseModel):
    """
    Deterministic trading signal emitted by a strategy plugin.
    Note: `confidence` is a normalized deterministic rule-satisfaction index [0.0..1.0],
    NOT a statistically calibrated probability.
    """
    signal_id: str
    watchlist_id: str
    symbol: str
    strategy_id: str
    strategy_name: str
    strategy_version: str
    signal_type: SignalType
    direction: TradeDirection = TradeDirection.LONG
    signal_timestamp: str
    evaluation_date: str
    reference_price: Optional[float] = None
    signal_strength: float = Field(default=0.0, ge=0.0, le=100.0, description="Deterministic setup score 0-100")
    confidence: float = Field(
        default=0.0,
        ge=0.0,
        le=1.0,
        description="Deterministic rule-satisfaction confidence [0.0..1.0]; NOT a calibrated probability",
    )
    market_regime: str
    supporting_indicators: Dict[str, Any] = Field(default_factory=dict)
    supporting_conditions: List[str] = Field(default_factory=list)
    failed_conditions: List[str] = Field(default_factory=list)
    invalidation_conditions: List[str] = Field(default_factory=list)
    data_quality_status: str = "VALID"
    reason_codes: List[str] = Field(default_factory=list)
    is_valid: bool = True
    validation_errors: List[str] = Field(default_factory=list)

