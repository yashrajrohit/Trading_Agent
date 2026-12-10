"""
Unit tests for EligibilityEngine.
Verifies constituent validity, data depth, missing columns, liquidity checks,
and stale data detection.
"""

from datetime import date, timedelta
import pandas as pd
import numpy as np

from backend.stock_scanner.scanner_config import ScannerConfig
from backend.stock_scanner.eligibility_engine import EligibilityEngine
from backend.stock_scanner.schemas.scanner_schema import EligibilityStatus


def make_dummy_price_df(n_sessions=120, close_val=100.0, volume_val=1_000_000, end_date=date(2026, 11, 6)):
    dates = [end_date - timedelta(days=n_sessions - i) for i in range(n_sessions)]
    return pd.DataFrame({
        "date": [d.isoformat() for d in dates],
        "open": [close_val] * n_sessions,
        "high": [close_val * 1.02] * n_sessions,
        "low": [close_val * 0.98] * n_sessions,
        "close": [close_val] * n_sessions,
        "volume": [volume_val] * n_sessions,
    })


def test_eligibility_passes_for_healthy_stock():
    cfg = ScannerConfig(min_historical_sessions=100, min_average_daily_turnover_cr=5.0)
    engine = EligibilityEngine(cfg)

    # Turnover: 100 * 1,000,000 = 100,000,000 INR = 10 Cr > 5 Cr
    price_df = make_dummy_price_df(120, close_val=100.0, volume_val=1_000_000)
    company_info = {"symbol": "TEST.NS", "is_active": True, "company_name": "Test Ltd"}

    res = engine.evaluate_stock("TEST.NS", company_info, price_df, latest_indicator_summary=object())
    assert res.is_eligible is True
    assert res.status == EligibilityStatus.ELIGIBLE
    assert res.average_daily_turnover_cr == 10.0


def test_eligibility_detects_inactive_constituent():
    engine = EligibilityEngine()
    price_df = make_dummy_price_df()
    company_info = {"symbol": "INACTIVE.NS", "is_active": False}

    res = engine.evaluate_stock("INACTIVE.NS", company_info, price_df, latest_indicator_summary=object())
    assert res.is_eligible is False
    assert res.status == EligibilityStatus.INACTIVE_CONSTITUENT


def test_eligibility_detects_insufficient_history():
    cfg = ScannerConfig(min_historical_sessions=100)
    engine = EligibilityEngine(cfg)
    price_df = make_dummy_price_df(n_sessions=50)  # Only 50 sessions
    company_info = {"symbol": "NEWIPO.NS", "is_active": True}

    res = engine.evaluate_stock("NEWIPO.NS", company_info, price_df, latest_indicator_summary=object())
    assert res.is_eligible is False
    assert res.status == EligibilityStatus.INSUFFICIENT_HISTORY


def test_eligibility_detects_failed_liquidity():
    cfg = ScannerConfig(min_average_daily_turnover_cr=5.0)
    engine = EligibilityEngine(cfg)
    # Turnover: 10 * 10,000 = 100,000 INR = 0.01 Cr < 5.0 Cr
    price_df = make_dummy_price_df(close_val=10.0, volume_val=10_000)
    company_info = {"symbol": "ILLIQUID.NS", "is_active": True}

    res = engine.evaluate_stock("ILLIQUID.NS", company_info, price_df, latest_indicator_summary=object())
    assert res.is_eligible is False
    assert res.status == EligibilityStatus.FAILED_LIQUIDITY_FILTER


def test_eligibility_detects_stale_data():
    engine = EligibilityEngine()
    # End date is 20 days behind benchmark
    price_df = make_dummy_price_df(end_date=date(2026, 10, 1))
    benchmark_date = date(2026, 10, 25)
    company_info = {"symbol": "STALE.NS", "is_active": True}

    res = engine.evaluate_stock(
        "STALE.NS", company_info, price_df, latest_indicator_summary=object(), benchmark_latest_date=benchmark_date
    )
    assert res.is_eligible is False
    assert res.status == EligibilityStatus.STALE_DATA

