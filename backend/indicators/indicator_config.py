"""
Centralized Indicator Configuration and Versioning Module.
Defines technical indicator parameters, lookback periods, smoothing rules, and versioning hashes.
"""

import hashlib
import json
from typing import List, Dict, Any
from pydantic import BaseModel, Field

INDICATOR_ENGINE_VERSION = "1.0.0"


class IndicatorConfig(BaseModel):
    """Configuration model for technical indicator parameters."""

    engine_version: str = Field(default=INDICATOR_ENGINE_VERSION, description="Indicator engine version")
    config_version: str = Field(default="v1.0", description="Configuration version identifier")
    price_basis: str = Field(default="adjusted", description="Price basis used: 'adjusted' or 'unadjusted'")

    # Trend
    sma_periods: List[int] = Field(default=[20, 50, 200], description="SMA lookback periods")
    ema_periods: List[int] = Field(default=[20, 50], description="EMA lookback periods")

    # Momentum
    rsi_period: int = Field(default=14, description="RSI lookback period (Wilder's smoothing)")
    macd_fast: int = Field(default=12, description="MACD fast EMA period")
    macd_slow: int = Field(default=26, description="MACD slow EMA period")
    macd_signal: int = Field(default=9, description="MACD signal EMA period")
    roc_periods: List[int] = Field(default=[10, 20], description="Rate of Change periods")

    # Volatility
    atr_period: int = Field(default=14, description="Average True Range period (Wilder's smoothing)")
    bollinger_period: int = Field(default=20, description="Bollinger Bands SMA period")
    bollinger_std_dev: float = Field(default=2.0, description="Bollinger Bands standard deviation multiplier")
    historical_volatility_period: int = Field(default=20, description="Historical volatility session window")
    annualization_factor: float = Field(default=252.0, description="Trading days per year for annualizing volatility")

    # Volume
    volume_sma_period: int = Field(default=20, description="Volume SMA period")
    relative_volume_period: int = Field(default=20, description="Baseline lookback for relative volume")
    relative_volume_high_threshold: float = Field(default=1.5, description="Threshold for HIGH_VOLUME classification")
    relative_volume_low_threshold: float = Field(default=0.7, description="Threshold for LOW_VOLUME classification")

    # Performance
    return_periods: Dict[str, int] = Field(
        default={
            "1d": 1,
            "1w": 5,
            "1m": 21,
            "3m": 63,
            "6m": 126,
            "1y": 252,
        },
        description="Return lookback periods in completed trading sessions"
    )
    benchmark_relative_periods: List[int] = Field(
        default=[20, 60, 120],
        description="Relative strength comparison periods against benchmark index"
    )

    def compute_hash(self) -> str:
        """Compute deterministic SHA-256 hash of configuration parameters."""
        data = self.model_dump(exclude={"engine_version", "config_version"})
        serialized = json.dumps(data, sort_keys=True)
        return hashlib.sha256(serialized.encode("utf-8")).hexdigest()[:16]


DEFAULT_INDICATOR_CONFIG = IndicatorConfig()

