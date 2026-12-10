"""Technical Indicators package."""
from backend.indicators.indicator_config import IndicatorConfig, DEFAULT_INDICATOR_CONFIG, INDICATOR_ENGINE_VERSION
from backend.indicators.indicator_registry import INDICATOR_METADATA, get_minimum_required_observations
from backend.indicators.indicator_validator import IndicatorValidator
from backend.indicators.indicator_storage import IndicatorStorage
from backend.indicators.indicator_calculator import IndicatorCalculator
from backend.indicators.indicator_service import IndicatorService
from backend.indicators.trend import calculate_trend_indicators, calculate_sma, calculate_ema, classify_trend_series
from backend.indicators.momentum import calculate_momentum_indicators, calculate_rsi, calculate_macd, calculate_roc
from backend.indicators.volatility import calculate_volatility_indicators, calculate_atr, calculate_bollinger_bands, calculate_historical_volatility
from backend.indicators.volume import calculate_volume_indicators, calculate_volume_sma, calculate_relative_volume
from backend.indicators.performance import calculate_performance_indicators, calculate_session_returns, calculate_benchmark_relative_performance

__all__ = [
    "IndicatorConfig",
    "DEFAULT_INDICATOR_CONFIG",
    "INDICATOR_ENGINE_VERSION",
    "INDICATOR_METADATA",
    "get_minimum_required_observations",
    "IndicatorValidator",
    "IndicatorStorage",
    "IndicatorCalculator",
    "IndicatorService",
    "calculate_trend_indicators",
    "calculate_sma",
    "calculate_ema",
    "classify_trend_series",
    "calculate_momentum_indicators",
    "calculate_rsi",
    "calculate_macd",
    "calculate_roc",
    "calculate_volatility_indicators",
    "calculate_atr",
    "calculate_bollinger_bands",
    "calculate_historical_volatility",
    "calculate_volume_indicators",
    "calculate_volume_sma",
    "calculate_relative_volume",
    "calculate_performance_indicators",
    "calculate_session_returns",
    "calculate_benchmark_relative_performance",
]

