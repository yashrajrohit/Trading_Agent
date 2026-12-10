"""
Unit tests for Volatility Indicators (ATR, Bollinger Bands, and Historical Volatility).
"""

import pytest
import pandas as pd
import numpy as np

from backend.indicators.volatility import (
    calculate_true_range,
    calculate_atr,
    calculate_bollinger_bands,
    calculate_historical_volatility,
    calculate_volatility_indicators,
)


def test_true_range_calculation():
    """Verify True Range formula against known step-by-step numbers."""
    high = pd.Series([110.0, 115.0, 108.0])
    low = pd.Series([100.0, 105.0, 102.0])
    close = pd.Series([105.0, 107.0, 106.0])

    tr = calculate_true_range(high, low, close)
    # Bar 0: High - Low = 10.0
    assert pytest.approx(tr.iloc[0]) == 10.0
    # Bar 1: max(115-105=10, |115-105|=10, |105-105|=0) = 10.0
    assert pytest.approx(tr.iloc[1]) == 10.0
    # Bar 2: PrevClose = 107. max(108-102=6, |108-107|=1, |102-107|=5) = 6.0
    assert pytest.approx(tr.iloc[2]) == 6.0


def test_atr_wilder_smoothing():
    """Verify ATR 14 calculation and non-negativity."""
    n = 30
    high = pd.Series([105.0] * n)
    low = pd.Series([95.0] * n)  # TR is constantly 10.0
    close = pd.Series([100.0] * n)

    atr = calculate_atr(high, low, close, period=14)
    # First 13 values are NaN
    assert pd.isna(atr.iloc[12])
    # 14th value is average of first 14 TRs (all 10.0) -> 10.0
    assert pytest.approx(atr.iloc[13]) == 10.0
    # Subsequent values remain 10.0
    assert pytest.approx(atr.iloc[20]) == 10.0
    assert (atr.dropna() >= 0.0).all()


def test_bollinger_bands_properties():
    """Verify Bollinger Bands bounds, Bandwidth, and %B relationships."""
    close = pd.Series(np.linspace(100, 120, 25))
    bb = calculate_bollinger_bands(close, period=20, num_std=2.0)

    valid = bb.dropna()
    assert (valid["bollinger_upper"] >= valid["bollinger_middle"]).all()
    assert (valid["bollinger_middle"] >= valid["bollinger_lower"]).all()
    # Middle is 20-period SMA
    expected_sma = close.rolling(20).mean().dropna()
    diff = (valid["bollinger_middle"] - expected_sma).abs()
    assert (diff < 1e-6).all()

    # Bandwidth > 0
    assert (valid["bollinger_bandwidth"] > 0).all()
    # Check %B between 0 and 1 for linear price trend inside bands
    assert ((valid["bollinger_percent_b"] >= 0) & (valid["bollinger_percent_b"] <= 1.0)).all()


def test_historical_volatility():
    """Verify Annualized Historical Volatility with sqrt(252)."""
    # Constant price -> 0.0 volatility
    close_const = pd.Series([100.0] * 25)
    vol_const = calculate_historical_volatility(close_const, period=20)
    assert pytest.approx(vol_const.iloc[-1]) == 0.0

    # Variable price -> positive annualized volatility
    np.random.seed(42)
    daily_returns = np.random.normal(0.001, 0.015, 30)
    prices = pd.Series(100.0 * np.cumprod(1.0 + daily_returns))
    vol = calculate_historical_volatility(prices, period=20)
    assert not pd.isna(vol.iloc[-1])
    assert vol.iloc[-1] > 0.0

