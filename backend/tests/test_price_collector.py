"""
Unit tests for Historical Price Collector and MultiIndex normalizer.
"""

import pytest
import pandas as pd
import numpy as np
from unittest.mock import patch, MagicMock
from backend.data_engine.data_normalizer import DataNormalizer
from backend.data_engine.price_collector import HistoricalPriceCollector
from backend.data_engine.data_storage import StorageEngine


def create_sample_multiindex_df():
    """Create a mock yf.download MultiIndex DataFrame."""
    dates = pd.date_range("2026-01-01", periods=3, freq="D")
    tuples = [
        ("Open", "RELIANCE.NS"), ("Open", "TCS.NS"),
        ("High", "RELIANCE.NS"), ("High", "TCS.NS"),
        ("Low", "RELIANCE.NS"), ("Low", "TCS.NS"),
        ("Close", "RELIANCE.NS"), ("Close", "TCS.NS"),
        ("Adj Close", "RELIANCE.NS"), ("Adj Close", "TCS.NS"),
        ("Volume", "RELIANCE.NS"), ("Volume", "TCS.NS"),
    ]
    cols = pd.MultiIndex.from_tuples(tuples, names=["Price", "Ticker"])
    data = np.array([
        [100, 200, 105, 205, 95, 195, 102, 202, 102, 202, 1000, 2000],
        [102, 202, 108, 208, 101, 199, 106, 204, 106, 204, 1200, 2100],
        [106, 204, 110, 210, 104, 201, 108, 208, 108, 208, 1100, 1900],
    ])
    return pd.DataFrame(data, index=dates, columns=cols)


def test_normalize_multiindex_dataframe():
    """Verify that DataNormalizer properly slices and normalizes MultiIndex columns."""
    raw_df = create_sample_multiindex_df()
    norm_df = DataNormalizer.normalize_price_dataframe(raw_df, symbol="RELIANCE.NS")

    assert not norm_df.empty
    assert list(norm_df.columns) == [
        "date", "symbol", "open", "high", "low", "close", "adj_close", "volume", "adjustment_basis"
    ]
    assert len(norm_df) == 3
    assert norm_df["symbol"].iloc[0] == "RELIANCE.NS"
    assert norm_df["close"].iloc[0] == 102.0
    assert norm_df["volume"].iloc[0] == 1000


def test_incremental_price_collection(tmp_path):
    """Verify incremental collection merges new records without duplicating dates."""
    storage = StorageEngine(prices_dir=tmp_path / "prices", benchmarks_dir=tmp_path / "benchmarks")
    collector = HistoricalPriceCollector(storage=storage)

    # First initial batch
    initial_dates = pd.date_range("2026-01-01", periods=3, freq="D")
    df1 = pd.DataFrame({
        "date": initial_dates.strftime("%Y-%m-%d"),
        "symbol": "RELIANCE.NS",
        "open": [100.0, 102.0, 105.0],
        "high": [105.0, 106.0, 108.0],
        "low": [98.0, 100.0, 103.0],
        "close": [102.0, 105.0, 107.0],
        "adj_close": [102.0, 105.0, 107.0],
        "volume": [1000, 1200, 1100],
        "adjustment_basis": "unadjusted_with_adj_close"
    })
    storage.save_prices("RELIANCE.NS", df1, incremental=False)

    # Incremental update overlapping last day and adding new day
    update_dates = pd.date_range("2026-01-03", periods=2, freq="D")
    df2 = pd.DataFrame({
        "date": update_dates.strftime("%Y-%m-%d"),
        "symbol": "RELIANCE.NS",
        "open": [105.0, 107.0],
        "high": [108.0, 112.0],
        "low": [103.0, 106.0],
        "close": [107.5, 110.0],  # Updated final close for 2026-01-03
        "adj_close": [107.5, 110.0],
        "volume": [1150, 1300],
        "adjustment_basis": "unadjusted_with_adj_close"
    })
    total_saved = storage.save_prices("RELIANCE.NS", df2, incremental=True)

    # Total unique dates should be 4 (2026-01-01 to 2026-01-04)
    assert total_saved == 4
    loaded = storage.load_prices("RELIANCE.NS")
    assert len(loaded) == 4
    # The updated close on 2026-01-03 should overwrite the initial
    row_jan3 = loaded[loaded["date"] == "2026-01-03"].iloc[0]
    assert row_jan3["close"] == 107.5


def test_partial_download_failure_handling(tmp_path):
    """Test that a failed ticker in batch does not fail the entire run."""
    storage = StorageEngine(prices_dir=tmp_path / "prices", benchmarks_dir=tmp_path / "benchmarks")
    collector = HistoricalPriceCollector(storage=storage)

    with patch.object(collector, "collect_single_symbol") as mock_single:
        # RELIANCE succeeds, FAKESTOCK fails
        mock_single.side_effect = lambda sym, **kwargs: (
            (True, 10, "Success") if sym == "RELIANCE.NS" else (False, 0, "Ticker not found")
        )
        summary = collector.collect_batch_symbols(["RELIANCE.NS", "FAKESTOCK.NS"])
        assert summary["successful"] == 1
        assert summary["failed"] == 1
        assert len(summary["errors"]) == 1

