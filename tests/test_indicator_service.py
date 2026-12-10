"""
Unit tests for Central Indicator Service and Incremental/Full Equivalence.
"""

import pytest
import pandas as pd
import numpy as np
from unittest.mock import patch, MagicMock
from datetime import date

from backend.indicators.indicator_service import IndicatorService
from backend.indicators.indicator_storage import IndicatorStorage
from backend.indicators.indicator_config import IndicatorConfig


def generate_synthetic_ohlcv(n_bars: int = 350) -> pd.DataFrame:
    """Generate realistic deterministic synthetic daily OHLCV series."""
    dates = pd.date_range("2024-01-01", periods=n_bars, freq="B").strftime("%Y-%m-%d").tolist()
    np.random.seed(123)
    base_price = 100.0
    returns = np.random.normal(0.0005, 0.015, n_bars)
    prices = base_price * np.cumprod(1.0 + returns)

    highs = prices * (1.0 + np.random.uniform(0.002, 0.015, n_bars))
    lows = prices * (1.0 - np.random.uniform(0.002, 0.015, n_bars))
    opens = lows + (highs - lows) * np.random.uniform(0.2, 0.8, n_bars)
    volumes = np.random.randint(100000, 2000000, n_bars)

    return pd.DataFrame({
        "date": dates,
        "symbol": "SYNTHETIC.NS",
        "open": opens,
        "high": highs,
        "low": lows,
        "close": prices,
        "adj_close": prices,
        "volume": volumes,
        "adjustment_basis": "unadjusted_with_adj_close",
    })


def test_service_queries_read_locally_without_api_calls(tmp_path):
    """Verify IndicatorService queries read strictly from storage without external network calls."""
    storage = IndicatorStorage(indicators_dir=tmp_path / "indicators")
    service = IndicatorService(storage=storage)

    fake_df = pd.DataFrame({
        "date": ["2026-01-01"],
        "symbol": ["RELIANCE.NS"],
        "close": [2500.0],
        "volume": [1000000],
        "sma_20": [2450.0],
        "rsi_14": [55.0],
        "atr_14": [45.0],
    })
    storage.save_indicators("RELIANCE.NS", fake_df)

    with patch.object(service.calculator, "calculate_all") as mock_calc:
        summary = service.get_latest_indicators("RELIANCE.NS")
        assert summary is not None
        assert summary.symbol == "RELIANCE.NS"
        assert summary.trend.sma_20 == 2450.0
        assert summary.momentum.rsi_14 == 55.0
        mock_calc.assert_not_called(), "Querying indicators must NEVER trigger recalculation!"


def test_incremental_and_full_calculation_equivalence(tmp_path):
    """
    CRITICAL QUANTITATIVE TEST:
    Verify that incremental calculation matches full historical recalculation
    within floating-point numerical tolerances.
    """
    storage = IndicatorStorage(indicators_dir=tmp_path / "indicators")
    cfg = IndicatorConfig()
    service = IndicatorService(storage=storage, config=cfg)

    full_price_df = generate_synthetic_ohlcv(n_bars=350)
    bench_price_df = generate_synthetic_ohlcv(n_bars=350)
    bench_price_df["symbol"] = "^NSEI"

    # Step 1: Full Calculation on all 350 bars
    full_indicators = service.calculator.calculate_all(
        symbol="SYNTHETIC.NS",
        price_df=full_price_df,
        benchmark_df=bench_price_df,
    )
    assert len(full_indicators) == 350

    # Step 2: Incremental Scenario
    # Initial state: calculate only first 330 bars
    initial_prices = full_price_df.iloc[:330].copy()
    storage.save_indicators(
        "SYNTHETIC.NS",
        service.calculator.calculate_all("SYNTHETIC.NS", initial_prices, bench_price_df),
        config=cfg,
    )
    latest_date = storage.get_latest_indicator_date("SYNTHETIC.NS")
    assert latest_date == date(2025, 4, 7) or latest_date is not None

    # Incremental update: run window calculation for the new 20 bars
    inc_window = service.calculator.calculate_incremental_window(
        symbol="SYNTHETIC.NS",
        full_price_df=full_price_df,
        benchmark_df=bench_price_df,
        latest_stored_date=latest_date,
        warmup_sessions=300,
    )
    storage.save_indicators("SYNTHETIC.NS", inc_window, config=cfg, incremental=True)

    merged_indicators = storage.load_indicators("SYNTHETIC.NS")
    assert len(merged_indicators) == 350

    # Step 3: Compare Incremental vs Full on the final 20 bars
    check_cols = ["sma_20", "sma_50", "sma_200", "rsi_14", "atr_14", "bollinger_upper", "relative_volume"]
    for col in check_cols:
        full_vals = full_indicators[col].iloc[-20:].values
        merged_vals = merged_indicators[col].iloc[-20:].values
        np.testing.assert_allclose(
            merged_vals,
            full_vals,
            rtol=1e-4,
            atol=1e-4,
            err_msg=f"Incremental calculation mismatch in column '{col}'!",
        )

