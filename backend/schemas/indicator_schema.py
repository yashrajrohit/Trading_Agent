"""
Pydantic Schemas for Technical Indicators.
Standardizes data exchange across Technical Analysis, Market Regime, and Strategy agents.
"""

from typing import Optional, List, Dict, Any
from pydantic import BaseModel, Field, ConfigDict


class TrendIndicators(BaseModel):
    """Trend indicators and classification."""
    model_config = ConfigDict(from_attributes=True)

    sma_20: Optional[float] = None
    sma_50: Optional[float] = None
    sma_200: Optional[float] = None
    ema_20: Optional[float] = None
    ema_50: Optional[float] = None

    close_above_sma20: Optional[bool] = None
    close_above_sma50: Optional[bool] = None
    close_above_sma200: Optional[bool] = None
    sma20_above_sma50: Optional[bool] = None
    sma50_above_sma200: Optional[bool] = None
    ema20_above_ema50: Optional[bool] = None

    trend_classification: str = "INSUFFICIENT_DATA"


class MomentumIndicators(BaseModel):
    """Momentum indicators and classifications."""
    model_config = ConfigDict(from_attributes=True)

    rsi_14: Optional[float] = None
    rsi_classification: str = "INSUFFICIENT_DATA"
    macd: Optional[float] = None
    macd_signal: Optional[float] = None
    macd_histogram: Optional[float] = None
    macd_bullish_crossover: bool = False
    macd_bearish_crossover: bool = False
    roc_10: Optional[float] = None
    roc_20: Optional[float] = None


class VolatilityIndicators(BaseModel):
    """Volatility indicators and band boundaries."""
    model_config = ConfigDict(from_attributes=True)

    atr_14: Optional[float] = None
    bollinger_upper: Optional[float] = None
    bollinger_middle: Optional[float] = None
    bollinger_lower: Optional[float] = None
    bollinger_bandwidth: Optional[float] = None
    bollinger_percent_b: Optional[float] = None
    historical_volatility: Optional[float] = None  # Annualized %


class VolumeIndicators(BaseModel):
    """Volume dynamics and baseline-excluded relative activity."""
    model_config = ConfigDict(from_attributes=True)

    volume_sma_20: Optional[float] = None
    relative_volume: Optional[float] = None
    volume_classification: str = "INSUFFICIENT_DATA"
    price_up_volume_up: bool = False
    price_down_volume_up: bool = False
    price_up_volume_down: bool = False
    price_down_volume_down: bool = False


class PerformanceIndicators(BaseModel):
    """Session-based returns and benchmark-relative performance."""
    model_config = ConfigDict(from_attributes=True)

    return_1d: Optional[float] = None
    return_1w: Optional[float] = None
    return_1m: Optional[float] = None
    return_3m: Optional[float] = None
    return_6m: Optional[float] = None
    return_1y: Optional[float] = None

    relative_strength_20d: Optional[float] = None
    relative_strength_60d: Optional[float] = None
    relative_strength_120d: Optional[float] = None

    benchmark_start_date_20d: Optional[str] = None
    benchmark_end_date_20d: Optional[str] = None


class IndicatorMetadata(BaseModel):
    """Metadata detailing calculation version, configuration, and price basis."""
    price_basis: str
    engine_version: str
    configuration_version: str
    configuration_hash: str
    calculated_at: str


class StockLatestIndicatorSummary(BaseModel):
    """Consolidated stock-level latest indicator output for downstream AI agents."""
    model_config = ConfigDict(from_attributes=True)

    symbol: str
    date: str
    metadata: IndicatorMetadata
    trend: TrendIndicators
    momentum: MomentumIndicators
    volatility: VolatilityIndicators
    volume: VolumeIndicators
    performance: PerformanceIndicators
    data_quality: str = "VALID"


class IndicatorValidationReport(BaseModel):
    """Indicator dataset mathematical and structural validation audit."""
    symbol: str
    indicator_status: str  # VALID, PARTIAL, INVALID, FAILED
    total_calculated_bars: int
    calculated_indicators: int
    missing_indicators: List[str] = Field(default_factory=list)
    invalid_indicators: List[str] = Field(default_factory=list)
    issues: List[str] = Field(default_factory=list)
    last_calculated_date: Optional[str] = None


class IndicatorExecutionSummary(BaseModel):
    """Audit summary of batch indicator calculation run."""
    task_name: str
    universe: str
    total_symbols: int
    successful: int
    partial: int
    failed: int
    total_indicator_records: int
    benchmark_processed: str
    duration_seconds: float
    errors: List[str] = Field(default_factory=list)

