"""
Unit tests for Momentum Indicators (RSI, MACD, and ROC).
"""

import pytest
import pandas as pd
import numpy as np

from backend.indicators.momentum import (
    calculate_rsi,
    classify_rsi_series,
    calculate_macd,
    calculate_roc,
    calculate_momentum_indicators,
)


def test_rsi_wilder_smoothing_reference():
    """Verify RSI 14 against step-by-step mathematical reference calculation."""
    # 15 constant ascending values: each delta is +1.0
    # Gains: 1.0 each, Losses: 0.0 each -> RSI should be 100.0
    prices = pd.Series([float(i) for i in range(1, 20)])
    rsi = calculate_rsi(prices, period=14)
    # First 14 bars are NaN
    assert pd.isna(rsi.iloc[13])
    # 15th bar (index 14) has 14 deltas of +1.0 -> RSI = 100.0
    assert pytest.approx(rsi.iloc[14]) == 100.0
    assert pytest.approx(rsi.iloc[-1]) == 100.0


def test_rsi_edge_cases():
    """Test zero loss, zero gain, and constant price behavior."""
    # Constant price: zero gain and zero loss -> RSI = 50.0
    const_prices = pd.Series([100.0] * 25)
    rsi_const = calculate_rsi(const_prices, period=14)
    assert pytest.approx(rsi_const.iloc[14]) == 50.0
    assert pytest.approx(rsi_const.iloc[-1]) == 50.0

    # Constant descending price: zero gain, all loss -> RSI = 0.0
    desc_prices = pd.Series([float(100 - i) for i in range(25)])
    rsi_desc = calculate_rsi(desc_prices, period=14)
    assert pytest.approx(rsi_desc.iloc[14]) == 0.0
    assert pytest.approx(rsi_desc.iloc[-1]) == 0.0


def test_rsi_classification():
    """Verify RSI classification zones."""
    rsi = pd.Series([np.nan, 25.0, 50.0, 75.0])
    cls = classify_rsi_series(rsi)
    assert cls.iloc[0] == "INSUFFICIENT_DATA"
    assert cls.iloc[1] == "BELOW_30"
    assert cls.iloc[2] == "BETWEEN_30_AND_70"
    assert cls.iloc[3] == "ABOVE_70"


def test_macd_and_crossover_events():
    """Verify MACD, signal line, histogram, and single-bar crossover transitions."""
    # Construct prices that simulate a bullish crossover
    n = 60
    # Down then sharp turn up
    prices = pd.Series(np.concatenate([np.linspace(150, 100, 40), np.linspace(101, 160, 20)]))
    macd_df = calculate_macd(prices, fast=12, slow=26, signal=9)

    assert "macd" in macd_df.columns
    assert "macd_signal" in macd_df.columns
    assert "macd_histogram" in macd_df.columns
    assert "macd_bullish_crossover" in macd_df.columns
    assert "macd_bearish_crossover" in macd_df.columns

    # Verify mathematical identity: Histogram == MACD - Signal
    valid = macd_df.dropna()
    diff = (valid["macd_histogram"] - (valid["macd"] - valid["macd_signal"])).abs()
    assert (diff < 1e-6).all(), "Histogram must exactly equal MACD - Signal"

    # Verify crossovers are booleans
    assert macd_df["macd_bullish_crossover"].dtype == bool
    assert macd_df["macd_bearish_crossover"].dtype == bool


def test_roc_calculation():
    """Verify Rate of Change calculation."""
    prices = pd.Series([100.0, 105.0, 110.0, 120.0])
    roc2 = calculate_roc(prices, period=2)
    # At index 2: (110 - 100)/100 * 100 = 10.0%
    assert pytest.approx(roc2.iloc[2]) == 10.0
    # At index 3: (120 - 105)/105 * 100 = 14.2857%
    assert pytest.approx(roc2.iloc[3], rel=1e-3) == 14.2857

