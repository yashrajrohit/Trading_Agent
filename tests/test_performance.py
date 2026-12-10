"""
Unit tests for Price Performance and Benchmark Alignment.
"""

import pytest
import pandas as pd
import numpy as np

from backend.indicators.performance import (
    calculate_session_returns,
    calculate_benchmark_relative_performance,
)


def test_session_returns():
    """Verify session-based percentage returns."""
    prices = pd.Series([100.0, 102.0, 105.0, 110.0])
    ret = calculate_session_returns(prices, periods={"1d": 1, "2d": 2})

    # return_1d at index 1: (102/100 - 1)*100 = 2.0%
    assert pytest.approx(ret["return_1d"].iloc[1]) == 2.0
    # return_1d at index 2: (105/102 - 1)*100 = 2.9411%
    assert pytest.approx(ret["return_1d"].iloc[2], rel=1e-3) == 2.9411
    # return_2d at index 2: (105/100 - 1)*100 = 5.0%
    assert pytest.approx(ret["return_2d"].iloc[2]) == 5.0


def test_benchmark_relative_performance_strict_alignment():
    """
    Verify relative performance rules:
    - Inner join on date
    - No forward filling of missing benchmark dates
    - Stock Return - Benchmark Return
    """
    # Stock dates: 2026-01-01 to 2026-01-05 (5 sessions)
    stock_df = pd.DataFrame({
        "date": ["2026-01-01", "2026-01-02", "2026-01-03", "2026-01-04", "2026-01-05"],
        "close": [100.0, 102.0, 104.0, 108.0, 110.0],  # +10% over 4 days
    })

    # Benchmark dates: Missing 2026-01-03 (e.g. trading halt or holiday anomaly)
    bench_df = pd.DataFrame({
        "date": ["2026-01-01", "2026-01-02", "2026-01-04", "2026-01-05"],
        "close": [1000.0, 1010.0, 1020.0, 1050.0],  # +5% over matched 3 days
    })

    # Compare over 3 matching sessions
    rel_df = calculate_benchmark_relative_performance(
        stock_df=stock_df,
        benchmark_df=bench_df,
        periods=[3],
    )

    # Matched dates are: Jan 01, Jan 02, Jan 04, Jan 05 (4 dates total, so 1 3-session return)
    # Stock prices on matched dates: Jan 01: 100, Jan 05: 110 -> Stock Return = +10.0%
    # Bench prices on matched dates: Jan 01: 1000, Jan 05: 1050 -> Bench Return = +5.0%
    # Relative Strength = 10.0 - 5.0 = +5.0 percentage points!
    assert pytest.approx(rel_df["relative_strength_3d"].iloc[4]) == 5.0
    assert rel_df["benchmark_start_date_3d"].iloc[4] == "2026-01-01"
    assert rel_df["benchmark_end_date_3d"].iloc[4] == "2026-01-05"

    # For the unmatched date (Jan 03), relative strength must be NaN
    assert pd.isna(rel_df["relative_strength_3d"].iloc[2])

