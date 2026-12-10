"""
Volume Indicators Module.
Calculates Volume SMA, strictly baseline-shifted Relative Volume (excluding current session),
volume trend classifications, and descriptive volume-price confirmation signals.
"""

from typing import Optional
import pandas as pd
import numpy as np

from backend.indicators.indicator_config import IndicatorConfig, DEFAULT_INDICATOR_CONFIG


def calculate_volume_sma(volume: pd.Series, period: int = 20) -> pd.Series:
    """Calculate Simple Moving Average of Volume."""
    return volume.astype(float).rolling(window=period, min_periods=period).mean()


def calculate_relative_volume(volume: pd.Series, period: int = 20) -> pd.Series:
    """
    Calculate Relative Volume where current session is strictly excluded from historical baseline.
    Formula:
      prev_baseline = volume.shift(1).rolling(period).mean()
      relative_volume = volume / prev_baseline
    """
    v = volume.astype(float)
    prev_baseline = v.shift(1).rolling(window=period, min_periods=period).mean()
    rvol = np.where(prev_baseline > 0.0, v / prev_baseline, np.nan)
    return pd.Series(rvol, index=volume.index)


def classify_volume_series(
    rvol: pd.Series,
    high_threshold: float = 1.5,
    low_threshold: float = 0.7,
) -> pd.Series:
    """Classify relative volume into HIGH, NORMAL, LOW, or INSUFFICIENT_DATA."""
    result = pd.Series(["INSUFFICIENT_DATA"] * len(rvol), index=rvol.index, dtype=object)
    valid = ~rvol.isna()
    result[valid & (rvol >= high_threshold)] = "HIGH_VOLUME"
    result[valid & (rvol < low_threshold)] = "LOW_VOLUME"
    result[valid & (rvol >= low_threshold) & (rvol < high_threshold)] = "NORMAL_VOLUME"
    return result


def calculate_volume_price_confirmations(
    close: pd.Series,
    volume: pd.Series,
) -> pd.DataFrame:
    """
    Calculate descriptive volume-price confirmations:
    - price_up_volume_up
    - price_down_volume_up
    - price_up_volume_down
    - price_down_volume_down
    """
    delta_p = close.diff()
    delta_v = volume.astype(float).diff()

    valid = ~delta_p.isna() & ~delta_v.isna()

    up_up = valid & (delta_p > 0.0) & (delta_v > 0.0)
    down_up = valid & (delta_p < 0.0) & (delta_v > 0.0)
    up_down = valid & (delta_p > 0.0) & (delta_v < 0.0)
    down_down = valid & (delta_p < 0.0) & (delta_v < 0.0)

    return pd.DataFrame({
        "price_up_volume_up": up_up,
        "price_down_volume_up": down_up,
        "price_up_volume_down": up_down,
        "price_down_volume_down": down_down,
    }, index=close.index)


def calculate_volume_indicators(
    df: pd.DataFrame,
    price_col: str = "close",
    volume_col: str = "volume",
    config: Optional[IndicatorConfig] = None,
) -> pd.DataFrame:
    """Calculate all volume indicators on a price DataFrame."""
    cfg = config or DEFAULT_INDICATOR_CONFIG
    closes = df[price_col].astype(float)
    volumes = df[volume_col].astype(float)
    out = pd.DataFrame(index=df.index)

    # Volume SMA 20
    out[f"volume_sma_{cfg.volume_sma_period}"] = calculate_volume_sma(
        volumes, period=cfg.volume_sma_period
    )

    # Relative Volume (Baseline shifted)
    rvol = calculate_relative_volume(volumes, period=cfg.relative_volume_period)
    out["relative_volume"] = rvol
    out["volume_classification"] = classify_volume_series(
        rvol,
        high_threshold=cfg.relative_volume_high_threshold,
        low_threshold=cfg.relative_volume_low_threshold,
    )

    # Volume-Price Confirmations
    confirm_df = calculate_volume_price_confirmations(closes, volumes)
    for col in confirm_df.columns:
        out[col] = confirm_df[col]

    return out

