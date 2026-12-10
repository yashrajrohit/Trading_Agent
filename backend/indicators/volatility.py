"""
Volatility Indicators Module.
Calculates Average True Range (ATR 14 with Wilder's smoothing), Bollinger Bands
(Upper, Middle, Lower, Bandwidth, %B), and Annualized Historical Volatility.
"""

from typing import Optional
import pandas as pd
import numpy as np

from backend.indicators.indicator_config import IndicatorConfig, DEFAULT_INDICATOR_CONFIG


def calculate_true_range(high: pd.Series, low: pd.Series, close: pd.Series) -> pd.Series:
    """
    Calculate True Range:
    TR = max(High - Low, abs(High - PrevClose), abs(Low - PrevClose))
    """
    prev_close = close.shift(1)
    hl = high - low
    hpc = (high - prev_close).abs()
    lpc = (low - prev_close).abs()

    tr = pd.concat([hl, hpc, lpc], axis=1).max(axis=1)
    # First row is simply High - Low
    if len(tr) > 0 and pd.isna(tr.iloc[0]):
        tr.iloc[0] = hl.iloc[0]
    return tr


def calculate_atr(
    high: pd.Series,
    low: pd.Series,
    close: pd.Series,
    period: int = 14,
) -> pd.Series:
    """
    Calculate Average True Range using Wilder's original exponential smoothing.
    Formula:
      ATR[t] = (ATR[t-1] * (period - 1) + TR[t]) / period
    Initial ATR at bar (period - 1) is simple average of first 'period' True Ranges.
    """
    tr_series = calculate_true_range(high, low, close)
    tr_vals = tr_series.values
    n = len(tr_vals)
    atr_vals = np.full(n, np.nan, dtype=np.float64)

    if n < period:
        return pd.Series(atr_vals, index=close.index)

    # Initial average
    initial_atr = np.mean(tr_vals[:period])
    atr_vals[period - 1] = initial_atr

    # Wilder's smoothing
    for i in range(period, n):
        atr_vals[i] = (atr_vals[i - 1] * (period - 1) + tr_vals[i]) / period

    return pd.Series(atr_vals, index=close.index)


def calculate_bollinger_bands(
    close: pd.Series,
    period: int = 20,
    num_std: float = 2.0,
    ddof: int = 0,
) -> pd.DataFrame:
    """
    Calculate Bollinger Bands, Bandwidth, and %B.
    Middle Band = SMA(period)
    Upper Band = Middle + num_std * std
    Lower Band = Middle - num_std * std
    Bandwidth = ((Upper - Lower) / Middle) * 100
    %B = (Close - Lower) / (Upper - Lower)
    """
    middle = close.rolling(window=period, min_periods=period).mean()
    std = close.rolling(window=period, min_periods=period).std(ddof=ddof)

    upper = middle + (num_std * std)
    lower = middle - (num_std * std)

    bandwidth = np.where(middle != 0.0, ((upper - lower) / middle) * 100.0, np.nan)
    band_range = upper - lower
    pct_b = np.where(
        band_range > 0.0,
        (close - lower) / band_range,
        np.where(band_range == 0.0, 0.5, np.nan),
    )

    return pd.DataFrame({
        "bollinger_upper": upper,
        "bollinger_middle": middle,
        "bollinger_lower": lower,
        "bollinger_bandwidth": pd.Series(bandwidth, index=close.index),
        "bollinger_percent_b": pd.Series(pct_b, index=close.index),
    }, index=close.index)


def calculate_historical_volatility(
    close: pd.Series,
    period: int = 20,
    annualization_factor: float = 252.0,
) -> pd.Series:
    """
    Calculate Annualized Historical Volatility using daily log returns.
    Formula:
      r_t = ln(Close_t / Close_{t-1})
      Vol = std(r, period) * sqrt(annualization_factor) * 100
    Uses sample standard deviation (ddof=1).
    """
    log_returns = np.log(close / close.shift(1))
    rolling_std = log_returns.rolling(window=period, min_periods=period).std(ddof=1)
    annualized_vol = rolling_std * np.sqrt(annualization_factor) * 100.0
    return annualized_vol


def calculate_volatility_indicators(
    df: pd.DataFrame,
    high_col: str = "high",
    low_col: str = "low",
    price_col: str = "close",
    config: Optional[IndicatorConfig] = None,
) -> pd.DataFrame:
    """Calculate all volatility indicators on a price DataFrame."""
    cfg = config or DEFAULT_INDICATOR_CONFIG
    highs = df[high_col].astype(float)
    lows = df[low_col].astype(float)
    closes = df[price_col].astype(float)
    out = pd.DataFrame(index=df.index)

    # ATR 14
    out[f"atr_{cfg.atr_period}"] = calculate_atr(highs, lows, closes, period=cfg.atr_period)

    # Bollinger Bands
    bb_df = calculate_bollinger_bands(
        closes, period=cfg.bollinger_period, num_std=cfg.bollinger_std_dev
    )
    for col in bb_df.columns:
        out[col] = bb_df[col]

    # Historical Volatility
    out["historical_volatility"] = calculate_historical_volatility(
        closes,
        period=cfg.historical_volatility_period,
        annualization_factor=cfg.annualization_factor,
    )

    return out

