"""
Unit tests for Data Validation Engine.
"""

import pytest
import pandas as pd
from backend.data_engine.data_validator import DataValidator
from backend.schemas.fundamental_schema import CompanyFundamentalSchema


def test_validator_detects_high_lower_than_low():
    """Detect High < Low price anomaly."""
    df = pd.DataFrame({
        "date": ["2026-01-01"],
        "open": [100.0],
        "high": [90.0],  # High is lower than low!
        "low": [95.0],
        "close": [92.0],
        "volume": [1000]
    })
    status, issues = DataValidator.validate_price_data(df, symbol="TEST.NS", record_to_db=False)
    assert status == "INVALID"
    assert any("High < Low" in i for i in issues)


def test_validator_detects_negative_prices():
    """Detect negative prices."""
    df = pd.DataFrame({
        "date": ["2026-01-01"],
        "open": [100.0],
        "high": [105.0],
        "low": [-10.0],  # Negative low price!
        "close": [102.0],
        "volume": [1000]
    })
    status, issues = DataValidator.validate_price_data(df, symbol="TEST.NS", record_to_db=False)
    assert status == "INVALID"
    assert any("non-positive" in i for i in issues)


def test_validator_detects_open_outside_high_low():
    """Detect Open outside High/Low range."""
    df = pd.DataFrame({
        "date": ["2026-01-01"],
        "open": [150.0],  # Open above High
        "high": [110.0],
        "low": [90.0],
        "close": [100.0],
        "volume": [1000]
    })
    status, issues = DataValidator.validate_price_data(df, symbol="TEST.NS", record_to_db=False)
    assert any("outside [Low, High]" in i for i in issues)


def test_validator_detects_duplicate_dates():
    """Detect duplicate dates."""
    df = pd.DataFrame({
        "date": ["2026-01-01", "2026-01-01"],
        "open": [100.0, 101.0],
        "high": [105.0, 106.0],
        "low": [95.0, 96.0],
        "close": [102.0, 103.0],
        "volume": [1000, 1200]
    })
    status, issues = DataValidator.validate_price_data(df, symbol="TEST.NS", record_to_db=False)
    assert any("duplicate trading date" in i for i in issues)


def test_validator_fundamental_sanity():
    """Verify fundamental metric validation detects implausible valuation metrics."""
    fund_invalid = CompanyFundamentalSchema(
        symbol="TEST.NS",
        company_name="Test Company",
        market_cap=1000000.0,
        trailing_pe=99999.0,  # Implausible P/E
    )
    status, missing, issues = DataValidator.validate_fundamentals(fund_invalid, record_to_db=False)
    assert status == "INVALID"
    assert any("trailing P/E" in i for i in issues)

    fund_valid = CompanyFundamentalSchema(
        symbol="TEST.NS",
        company_name="Test Company",
        market_cap=1000000.0,
        trailing_pe=22.5,
        price_to_book=3.1,
        return_on_equity=0.18,
        profit_margin=0.12,
        debt_to_equity=0.5,
        revenue_growth=0.10,
    )
    status_valid, missing_v, issues_v = DataValidator.validate_fundamentals(fund_valid, record_to_db=False)
    assert status_valid == "VALID"
    assert len(issues_v) == 0

