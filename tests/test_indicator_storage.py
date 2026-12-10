"""
Unit tests for Indicator Storage and Atomic Persistence.
"""

import pytest
import pandas as pd
from datetime import date
from backend.indicators.indicator_storage import IndicatorStorage
from backend.indicators.indicator_config import IndicatorConfig


def test_atomic_save_and_filter(tmp_path):
    """Verify atomic Parquet save, deduplication, and date filtering."""
    storage = IndicatorStorage(indicators_dir=tmp_path / "indicators")
    cfg = IndicatorConfig()

    df1 = pd.DataFrame({
        "date": ["2026-01-01", "2026-01-02", "2026-01-03"],
        "sma_20": [100.0, 101.0, 102.0],
        "rsi_14": [50.0, 52.0, 54.0],
    })
    saved = storage.save_indicators("RELIANCE.NS", df1, config=cfg)
    assert saved == 3

    # Incremental update overlapping last day and adding new day
    df2 = pd.DataFrame({
        "date": ["2026-01-03", "2026-01-04"],
        "sma_20": [102.5, 103.0],  # Updated 2026-01-03
        "rsi_14": [54.5, 56.0],
    })
    saved_inc = storage.save_indicators("RELIANCE.NS", df2, config=cfg, incremental=True)
    assert saved_inc == 4

    # Filter by date range
    loaded = storage.load_indicators("RELIANCE.NS", start_date=date(2026, 1, 2), end_date=date(2026, 1, 3))
    assert len(loaded) == 2
    assert list(loaded["date"]) == ["2026-01-02", "2026-01-03"]
    # Check updated value preserved
    jan3 = loaded[loaded["date"] == "2026-01-03"].iloc[0]
    assert jan3["sma_20"] == 102.5


def test_config_hash_mismatch_triggers_full_overwrite(tmp_path):
    """Verify that changing configuration hash overwrites rather than mixes incompatible values."""
    storage = IndicatorStorage(indicators_dir=tmp_path / "indicators")

    cfg1 = IndicatorConfig(rsi_period=14)
    df1 = pd.DataFrame({"date": ["2026-01-01"], "rsi_14": [50.0]})
    storage.save_indicators("TCS.NS", df1, config=cfg1)

    # Now change configuration (e.g. RSI 21)
    cfg2 = IndicatorConfig(rsi_period=21)
    assert cfg1.compute_hash() != cfg2.compute_hash()

    df2 = pd.DataFrame({"date": ["2026-01-02"], "rsi_21": [45.0]})
    storage.save_indicators("TCS.NS", df2, config=cfg2, incremental=True)

    loaded = storage.load_indicators("TCS.NS")
    # Should only contain df2 rows and new config hash
    assert len(loaded) == 1
    assert loaded["config_hash"].iloc[0] == cfg2.compute_hash()

