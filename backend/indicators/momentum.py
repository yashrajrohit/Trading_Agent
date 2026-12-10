"""
Momentum Indicators Module.
Implements Relative Strength Index (RSI 14 with Wilder's smoothing),
MACD (12, 26, 9) with single-bar transition crossover detection, and Rate of Change (ROC 10, 20).
"""

from typing import Optional
import pandas as pd
import numpy as np

from backend.indicators.indicator_config import IndicatorConfig, DEFAULT_INDICATOR_CONFIG


def calculate_rsi(series: pd.Series, period: int = 14) -> pd.Series:
    """
    Calculate Relative Strength Index using Wilder's original exponential smoothing.

    Formula:
      delta = price[t] - price[t-1]
      gain = max(delta, 0), loss = max(-delta, 0)
      avg_gain[t] = (avg_gain[t-1] * (period - 1) + gain[t]) / period
      avg_loss[t] = (avg_loss[t-1] * (period - 1) + loss[t]) / period
      RS = avg_gain / avg_loss
      RSI = 100 - (100 / (1 + RS))

    Handles edge cases:
      - zero average loss: RSI = 100.0 (or 50.0 if zero average gain as well)
      - zero average gain: RSI = 0.0
      - constant prices: RSI = 50.0
    """
    values = series.astype(float).values
    n = len(values)
    rsi_vals = np.full(n, np.nan, dtype=np.float64)

    if n <= period:
        return pd.Series(rsi_vals, index=series.index)

    deltas = np.diff(values)
    gains = np.where(deltas > 0, deltas, 0.0)
    losses = np.where(deltas < 0, -deltas, 0.0)

    # First simple average over first 'period' deltas
    avg_gain = np.mean(gains[:period])
    avg_loss = np.mean(losses[:period])

    # Bar at index 'period' (e.g. 14th delta, 15th price observation)
    if avg_loss == 0.0:
        rsi_vals[period] = 100.0 if avg_gain > 0 else 50.0
    elif avg_gain == 0.0:
        rsi_vals[period] = 0.0
    else:
        rs = avg_gain / avg_loss
        rsi_vals[period] = 100.0 - (100.0 / (1.0 + rs))

    # Wilder's smoothing for subsequent bars
    for i in range(period, len(deltas)):
        avg_gain = (avg_gain * (period - 1) + gains[i]) / period
        avg_loss = (avg_loss * (period - 1) + losses[i]) / period

        bar_idx = i + 1
        if avg_loss == 0.0:
            rsi_vals[bar_idx] = 100.0 if avg_gain > 0 else 50.0
        elif avg_gain == 0.0:
            rsi_vals[bar_idx] = 0.0
        else:
            rs = avg_gain / avg_loss
            rsi_vals[bar_idx] = 100.0 - (100.0 / (1.0 + rs))

    return pd.Series(rsi_vals, index=series.index)


def classify_rsi_series(rsi: pd.Series) -> pd.Series:
    """Classify RSI into descriptive non-predictive zones."""
    result = pd.Series(["INSUFFICIENT_DATA"] * len(rsi), index=rsi.index, dtype=object)
    valid = ~rsi.isna()
    result[valid & (rsi > 70.0)] = "ABOVE_70"
    result[valid & (rsi < 30.0)] = "BELOW_30"
    result[valid & (rsi >= 30.0) & (rsi <= 70.0)] = "BETWEEN_30_AND_70"
    return result


def calculate_macd(
    series: pd.Series,
    fast: int = 12,
    slow: int = 26,
    signal: int = 9,
) -> pd.DataFrame:
    """
    Calculate MACD, Signal line, Histogram, and single-bar Crossover events.
    Fast EMA (12), Slow EMA (26), Signal EMA (9).
    """
    fast_ema = series.ewm(span=fast, adjust=False).mean()
    slow_ema = series.ewm(span=slow, adjust=False).mean()
    macd_line = (fast_ema - slow_ema).copy()

    # Mask warmup for slow EMA
    if len(macd_line) >= slow:
        macd_line.iloc[: slow - 1] = np.nan
    else:
        macd_line[:] = np.nan

    # Signal Line: 9-period EMA of MACD
    signal_line = macd_line.ewm(span=signal, adjust=False).mean().copy()
    min_obs = slow + signal - 1
    if len(signal_line) >= min_obs:
        signal_line.iloc[: min_obs - 1] = np.nan
    else:
        signal_line[:] = np.nan

    histogram = macd_line - signal_line

    # Single-bar Crossover Detection
    prev_macd = macd_line.shift(1)
    prev_signal = signal_line.shift(1)

    bullish_crossover = (
        (prev_macd <= prev_signal)
        & (macd_line > signal_line)
        & ~prev_macd.isna()
        & ~macd_line.isna()
    )

    bearish_crossover = (
        (prev_macd >= prev_signal)
        & (macd_line < signal_line)
        & ~prev_macd.isna()
        & ~macd_line.isna()
    )

    return pd.DataFrame({
        "macd": macd_line,
        "macd_signal": signal_line,
        "macd_histogram": histogram,
        "macd_bullish_crossover": bullish_crossover,
        "macd_bearish_crossover": bearish_crossover,
    }, index=series.index)


def calculate_roc(series: pd.Series, period: int) -> pd.Series:
    """
    Calculate Rate of Change: ((Price[t] - Price[t-n]) / Price[t-n]) * 100
    """
    shifted = series.shift(period).astype(float)
    diff = series.astype(float) - shifted
    roc = np.where(shifted != 0.0, (diff / shifted) * 100.0, np.nan)
    return pd.Series(roc, index=series.index)


def calculate_momentum_indicators(
    df: pd.DataFrame,
    price_col: str = "close",
    config: Optional[IndicatorConfig] = None,
) -> pd.DataFrame:
    """Calculate all momentum indicators on a price DataFrame."""
    cfg = config or DEFAULT_INDICATOR_CONFIG
    prices = df[price_col].astype(float)
    out = pd.DataFrame(index=df.index)

    # RSI
    rsi_s = calculate_rsi(prices, period=cfg.rsi_period)
    out[f"rsi_{cfg.rsi_period}"] = rsi_s
    out["rsi_classification"] = classify_rsi_series(rsi_s)

    # MACD
    macd_df = calculate_macd(
        prices, fast=cfg.macd_fast, slow=cfg.macd_slow, signal=cfg.macd_signal
    )
    for col in macd_df.columns:
        out[col] = macd_df[col]

    # ROC
    for p in cfg.roc_periods:
        out[f"roc_{p}"] = calculate_roc(prices, period=p)

    return out
