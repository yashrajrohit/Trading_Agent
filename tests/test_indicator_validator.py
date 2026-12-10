"""
Unit tests for Technical Indicator Validation Engine.
"""

import pytest
import pandas as pd
import numpy as np

from backend.indicators.indicator_validator import IndicatorValidator


def test_validator_detects_rsi_out_of_bounds():
    """Detect RSI outside [0, 100]."""
    df = pd.DataFrame({
        "date": ["2026-01-01", "2026-01-02"],
        "rsi_14": [50.0, 105.0],  # Out of bounds!
    })
    report = IndicatorValidator.validate_indicator_dataframe(df, symbol="TEST.NS")
    assert report.indicator_status == "INVALID"
    assert "rsi_14" in report.invalid_indicators
    assert any("outside [0, 100]" in i for i in report.issues)


def test_validator_detects_inverted_bollinger_bands():
    """Detect Upper Band < Lower Band."""
    df = pd.DataFrame({
        "date": ["2026-01-01"],
        "bollinger_upper": [90.0],
        "bollinger_lower": [100.0],  # Upper is lower than lower!
    })
    report = IndicatorValidator.validate_indicator_dataframe(df, symbol="TEST.NS")
    assert report.indicator_status == "INVALID"
    assert any("Bollinger Upper < Lower" in i for i in report.issues)


def test_validator_detects_negative_atr():
    """Detect negative ATR."""
    df = pd.DataFrame({
        "date": ["2026-01-01"],
        "atr_14": [-2.5],
    })
    report = IndicatorValidator.validate_indicator_dataframe(df, symbol="TEST.NS")
    assert report.indicator_status == "INVALID"
    assert any("negative values" in i for i in report.issues)


def test_validator_detects_infinite_values():
    """Detect infinite values."""
    df = pd.DataFrame({
        "date": ["2026-01-01"],
        "relative_volume": [np.inf],
    })
    report = IndicatorValidator.validate_indicator_dataframe(df, symbol="TEST.NS")
    assert report.indicator_status == "INVALID"
    assert any("infinite values" in i for i in report.issues)


def test_validator_macd_identity_mismatch():
    """Detect when MACD Histogram != MACD - Signal."""
    df = pd.DataFrame({
        "date": ["2026-01-01"],
        "macd": [5.0],
        "macd_signal": [3.0],
        "macd_histogram": [1.0],  # Should be 5.0 - 3.0 = 2.0!
    })
    report = IndicatorValidator.validate_indicator_dataframe(df, symbol="TEST.NS")
    assert report.indicator_status == "INVALID"
    assert "macd_histogram" in report.invalid_indicators

