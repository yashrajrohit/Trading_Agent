"""
Unit tests for Trend Indicators (SMA, EMA, and Trend Classifications).
"""

import pytest
import pandas as pd
import numpy as np

from backend.indicators.trend import (
    calculate_sma,
    calculate_ema,
    classify_trend_series,
    calculate_trend_indicators,
)


def test_sma_calculation_and_warmup():
    """Verify rolling SMA values and exact warmup NaN count."""
    data = pd.Series([10.0, 20.0, 30.0, 40.0, 50.0])
    sma3 = calculate_sma(data, period=3)

    # First 2 values must be NaN
    assert pd.isna(sma3.iloc[0])
    assert pd.isna(sma3.iloc[1])
    # 3rd value: (10 + 20 + 30)/3 = 20.0
    assert pytest.approx(sma3.iloc[2]) == 20.0
    # 4th value: (20 + 30 + 40)/3 = 30.0
    assert pytest.approx(sma3.iloc[3]) == 30.0
    # 5th value: (30 + 40 + 50)/3 = 40.0
    assert pytest.approx(sma3.iloc[4]) == 40.0


def test_ema_calculation_and_warmup():
    """Verify EMA formula (adjust=False) and warmup masking."""
    data = pd.Series([10.0, 11.0, 12.0, 13.0, 14.0])
    ema3 = calculate_ema(data, period=3)

    # First 2 values must be masked as NaN to avoid un-warmed values
    assert pd.isna(ema3.iloc[0])
    assert pd.isna(ema3.iloc[1])

    # alpha = 2 / (3 + 1) = 0.5
    # ema_0 = 10.0
    # ema_1 = 0.5 * 11.0 + 0.5 * 10.0 = 10.5
    # ema_2 = 0.5 * 12.0 + 0.5 * 10.5 = 11.25
    assert pytest.approx(ema3.iloc[2]) == 11.25

    # ema_3 = 0.5 * 13.0 + 0.5 * 11.25 = 12.125
    assert pytest.approx(ema3.iloc[3]) == 12.125


def test_trend_classifications():
    """Verify trend classifications under varied moving average regimes."""
    # 1. Insufficient data: SMA 200 is NaN
    close = pd.Series([150.0])
    sma20 = pd.Series([140.0])
    sma50 = pd.Series([130.0])
    sma200 = pd.Series([np.nan])
    ema20 = pd.Series([142.0])
    ema50 = pd.Series([135.0])
    res = classify_trend_series(close, sma20, sma50, sma200, ema20, ema50)
    assert res.iloc[0] == "INSUFFICIENT_DATA"

    # 2. Strong Bullish: close > 20 > 50 > 200 and ema20 > ema50
    sma200 = pd.Series([120.0])
    res = classify_trend_series(close, sma20, sma50, sma200, ema20, ema50)
    assert res.iloc[0] == "STRONG_BULLISH"

    # 3. Strong Bearish: close < 20 < 50 < 200 and ema20 < ema50
    close_b = pd.Series([100.0])
    sma20_b = pd.Series([110.0])
    sma50_b = pd.Series([120.0])
    sma200_b = pd.Series([130.0])
    ema20_b = pd.Series([108.0])
    ema50_b = pd.Series([118.0])
    res_b = classify_trend_series(close_b, sma20_b, sma50_b, sma200_b, ema20_b, ema50_b)
    assert res_b.iloc[0] == "STRONG_BEARISH"

    # 4. Neutral: Consolidating
    close_n = pd.Series([125.0])
    sma20_n = pd.Series([128.0])
    sma50_n = pd.Series([122.0])
    sma200_n = pd.Series([120.0])
    ema20_n = pd.Series([126.0])
    ema50_n = pd.Series([124.0])
    res_n = classify_trend_series(close_n, sma20_n, sma50_n, sma200_n, ema20_n, ema50_n)
    assert res_n.iloc[0] in ["NEUTRAL", "BULLISH"]


def test_trend_indicators_pipeline():
    """Verify calculate_trend_indicators outputs expected columns."""
    df = pd.DataFrame({
        "date": [f"2026-01-{i:02d}" for i in range(1, 250)],
        "close": np.linspace(100, 200, 249),
    })
    out = calculate_trend_indicators(df, price_col="close")
    assert "sma_20" in out.columns
    assert "sma_50" in out.columns
    assert "sma_200" in out.columns
    assert "ema_20" in out.columns
    assert "ema_50" in out.columns
    assert "trend_classification" in out.columns
    assert "close_above_sma20" in out.columns
    # Last bar (249 bars) should have non-NaN sma_200 and be classified as STRONG_BULLISH
    assert not pd.isna(out["sma_200"].iloc[-1])
    assert out["trend_classification"].iloc[-1] == "STRONG_BULLISH"

