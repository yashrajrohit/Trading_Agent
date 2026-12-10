"""
Trend Indicators Module.
Calculates Simple Moving Averages (SMA 20, 50, 200), Exponential Moving Averages (EMA 20, 50),
relative trend alignments, and multi-tier trend classifications without lookahead bias.
"""

from typing import Optional, List
import pandas as pd
import numpy as np

from backend.indicators.indicator_config import IndicatorConfig, DEFAULT_INDICATOR_CONFIG


def calculate_sma(series: pd.Series, period: int) -> pd.Series:
    """
    Calculate Simple Moving Average over n completed sessions.
    Requires exactly 'period' observations before producing non-NaN values.
    """
    return series.rolling(window=period, min_periods=period).mean()


def calculate_ema(series: pd.Series, period: int) -> pd.Series:
    """
    Calculate Exponential Moving Average using Pandas EWM with adjust=False.
    Formula: alpha = 2 / (period + 1)
    Masks initial observations prior to 'period' as NaN to prevent premature un-warmed values.
    """
    raw_ema = series.ewm(span=period, adjust=False).mean().copy()
    if len(raw_ema) >= period:
        raw_ema.iloc[: period - 1] = np.nan
    else:
        raw_ema[:] = np.nan
    return raw_ema


def classify_trend_series(
    close: pd.Series,
    sma_20: pd.Series,
    sma_50: pd.Series,
    sma_200: pd.Series,
    ema_20: pd.Series,
    ema_50: pd.Series,
) -> pd.Series:
    """
    Vectorized classification of trend state:
    - STRONG_BULLISH : close > sma_20 > sma_50 > sma_200 and ema_20 > ema_50
    - BULLISH        : close > sma_50 and sma_50 > sma_200
    - STRONG_BEARISH : close < sma_20 < sma_50 < sma_200 and ema_20 < ema_50
    - BEARISH        : close < sma_50 and sma_50 < sma_200
    - NEUTRAL        : Defined moving averages but mixed alignment
    - INSUFFICIENT_DATA : Any core moving average is NaN
    """
    n = len(close)
    result = pd.Series(["INSUFFICIENT_DATA"] * n, index=close.index, dtype=object)

    valid_mask = ~(close.isna() | sma_20.isna() | sma_50.isna() | sma_200.isna() | ema_20.isna() | ema_50.isna())

    # Strong Bullish
    cond_strong_bull = (
        valid_mask
        & (close > sma_20)
        & (sma_20 > sma_50)
        & (sma_50 > sma_200)
        & (ema_20 > ema_50)
    )

    # Strong Bearish
    cond_strong_bear = (
        valid_mask
        & (close < sma_20)
        & (sma_20 < sma_50)
        & (sma_50 < sma_200)
        & (ema_20 < ema_50)
    )

    # Bullish (above 50 and 50 > 200, but not strong bullish)
    cond_bull = valid_mask & ~cond_strong_bull & (close > sma_50) & (sma_50 > sma_200)

    # Bearish (below 50 and 50 < 200, but not strong bearish)
    cond_bear = valid_mask & ~cond_strong_bear & (close < sma_50) & (sma_50 < sma_200)

    # Neutral
    cond_neutral = valid_mask & ~cond_strong_bull & ~cond_strong_bear & ~cond_bull & ~cond_bear

    result[cond_neutral] = "NEUTRAL"
    result[cond_bull] = "BULLISH"
    result[cond_bear] = "BEARISH"
    result[cond_strong_bull] = "STRONG_BULLISH"
    result[cond_strong_bear] = "STRONG_BEARISH"

    return result


def calculate_trend_indicators(
    df: pd.DataFrame,
    price_col: str = "close",
    config: Optional[IndicatorConfig] = None,
) -> pd.DataFrame:
    """
    Calculate all trend indicators and alignment flags on a standardized price DataFrame.
    Returns DataFrame containing original index and calculated trend columns.
    """
    cfg = config or DEFAULT_INDICATOR_CONFIG
    prices = df[price_col].astype(float)
    out = pd.DataFrame(index=df.index)

    # SMAs
    for p in cfg.sma_periods:
        out[f"sma_{p}"] = calculate_sma(prices, p)

    # EMAs
    for p in cfg.ema_periods:
        out[f"ema_{p}"] = calculate_ema(prices, p)

    # Relationship booleans (safe against NaN)
    if "sma_20" in out.columns:
        out["close_above_sma20"] = np.where(out["sma_20"].isna(), np.nan, prices > out["sma_20"])
    if "sma_50" in out.columns:
        out["close_above_sma50"] = np.where(out["sma_50"].isna(), np.nan, prices > out["sma_50"])
    if "sma_200" in out.columns:
        out["close_above_sma200"] = np.where(out["sma_200"].isna(), np.nan, prices > out["sma_200"])

    if "sma_20" in out.columns and "sma_50" in out.columns:
        out["sma20_above_sma50"] = np.where(
            out["sma_20"].isna() | out["sma_50"].isna(), np.nan, out["sma_20"] > out["sma_50"]
        )

    if "sma_50" in out.columns and "sma_200" in out.columns:
        out["sma50_above_sma200"] = np.where(
            out["sma_50"].isna() | out["sma_200"].isna(), np.nan, out["sma_50"] > out["sma_200"]
        )

    if "ema_20" in out.columns and "ema_50" in out.columns:
        out["ema20_above_ema50"] = np.where(
            out["ema_20"].isna() | out["ema_50"].isna(), np.nan, out["ema_20"] > out["ema_50"]
        )

    # Classification
    if all(k in out.columns for k in ["sma_20", "sma_50", "sma_200", "ema_20", "ema_50"]):
        out["trend_classification"] = classify_trend_series(
            close=prices,
            sma_20=out["sma_20"],
            sma_50=out["sma_50"],
            sma_200=out["sma_200"],
            ema_20=out["ema_20"],
            ema_50=out["ema_50"],
        )
    else:
        out["trend_classification"] = "INSUFFICIENT_DATA"

    return out
