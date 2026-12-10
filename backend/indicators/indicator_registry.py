"""
Indicator Registry Module.
Defines catalog of technical indicators, minimum warmup observations,
mathematical formulas, and output column mappings.
"""

from typing import Dict, Any, List

INDICATOR_METADATA: Dict[str, Dict[str, Any]] = {
    # Trend
    "sma_20": {"category": "trend", "min_observations": 20, "description": "20-period Simple Moving Average"},
    "sma_50": {"category": "trend", "min_observations": 50, "description": "50-period Simple Moving Average"},
    "sma_200": {"category": "trend", "min_observations": 200, "description": "200-period Simple Moving Average"},
    "ema_20": {"category": "trend", "min_observations": 20, "description": "20-period Exponential Moving Average"},
    "ema_50": {"category": "trend", "min_observations": 50, "description": "50-period Exponential Moving Average"},

    # Momentum
    "rsi_14": {"category": "momentum", "min_observations": 15, "description": "14-period RSI (Wilder's Smoothing)"},
    "macd": {"category": "momentum", "min_observations": 26, "description": "MACD Line (Fast 12 - Slow 26)"},
    "macd_signal": {"category": "momentum", "min_observations": 34, "description": "MACD Signal Line (9-period EMA of MACD)"},
    "macd_histogram": {"category": "momentum", "min_observations": 34, "description": "MACD Histogram (MACD - Signal)"},
    "roc_10": {"category": "momentum", "min_observations": 11, "description": "10-period Rate of Change (%)"},
    "roc_20": {"category": "momentum", "min_observations": 21, "description": "20-period Rate of Change (%)"},

    # Volatility
    "atr_14": {"category": "volatility", "min_observations": 15, "description": "14-period Average True Range (Wilder)"},
    "bollinger_upper": {"category": "volatility", "min_observations": 20, "description": "Bollinger Upper Band (+2 std)"},
    "bollinger_middle": {"category": "volatility", "min_observations": 20, "description": "Bollinger Middle Band (SMA 20)"},
    "bollinger_lower": {"category": "volatility", "min_observations": 20, "description": "Bollinger Lower Band (-2 std)"},
    "bollinger_bandwidth": {"category": "volatility", "min_observations": 20, "description": "Bollinger Bandwidth"},
    "bollinger_percent_b": {"category": "volatility", "min_observations": 20, "description": "Bollinger %B"},
    "historical_volatility": {"category": "volatility", "min_observations": 21, "description": "20-session Annualized Volatility (%)"},

    # Volume
    "volume_sma_20": {"category": "volume", "min_observations": 20, "description": "20-period Volume SMA"},
    "relative_volume": {"category": "volume", "min_observations": 21, "description": "Current Volume / Prior 20-day Average"},

    # Performance
    "return_1d": {"category": "performance", "min_observations": 2, "description": "1-session return (%)"},
    "return_1w": {"category": "performance", "min_observations": 6, "description": "5-session return (%)"},
    "return_1m": {"category": "performance", "min_observations": 22, "description": "21-session return (%)"},
    "return_3m": {"category": "performance", "min_observations": 64, "description": "63-session return (%)"},
    "return_6m": {"category": "performance", "min_observations": 127, "description": "126-session return (%)"},
    "return_1y": {"category": "performance", "min_observations": 253, "description": "252-session return (%)"},

    # Relative Performance
    "relative_strength_20d": {"category": "performance", "min_observations": 21, "description": "20-session return vs Benchmark"},
    "relative_strength_60d": {"category": "performance", "min_observations": 61, "description": "60-session return vs Benchmark"},
    "relative_strength_120d": {"category": "performance", "min_observations": 121, "description": "120-session return vs Benchmark"},
}


def get_minimum_required_observations() -> int:
    """Return maximum warm-up period across all indicators (e.g. 253 for 1-year return)."""
    return max(m["min_observations"] for m in INDICATOR_METADATA.values())

