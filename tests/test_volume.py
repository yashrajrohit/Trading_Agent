"""
Unit tests for Volume Indicators (Volume SMA, Relative Volume, and Confirmations).
"""

import pytest
import pandas as pd
import numpy as np

from backend.indicators.volume import (
    calculate_volume_sma,
    calculate_relative_volume,
    classify_volume_series,
    calculate_volume_price_confirmations,
    calculate_volume_indicators,
)


def test_relative_volume_excludes_current_session():
    """CRITICAL TEST: Ensure relative volume strictly excludes current session from baseline."""
    # 20 sessions of baseline volume = 1,000
    # 21st session (index 20) volume spike = 10,000
    volumes = pd.Series([1000.0] * 20 + [10000.0])
    rvol = calculate_relative_volume(volumes, period=20)

    # First 20 values are NaN because previous 20 sessions are not yet available
    assert pd.isna(rvol.iloc[19])

    # At bar 20: current volume = 10,000.
    # Baseline is mean of previous 20 bars (bars 0 to 19, which is 1,000).
    # If current volume were erroneously included, baseline would be (19*1000 + 10000)/20 = 1450,
    # and rvol would be 10000 / 1450 = 6.896.
    # With correct exclusion: rvol MUST BE EXACTLY 10000 / 1000 = 10.0!
    assert pytest.approx(rvol.iloc[20]) == 10.0


def test_volume_classification():
    """Verify classification thresholds."""
    rvol = pd.Series([np.nan, 0.5, 1.0, 2.0])
    cls = classify_volume_series(rvol, high_threshold=1.5, low_threshold=0.7)
    assert cls.iloc[0] == "INSUFFICIENT_DATA"
    assert cls.iloc[1] == "LOW_VOLUME"
    assert cls.iloc[2] == "NORMAL_VOLUME"
    assert cls.iloc[3] == "HIGH_VOLUME"


def test_volume_price_confirmations():
    """Verify 4 descriptive volume-price combinations."""
    close = pd.Series([100.0, 102.0, 101.0, 103.0, 102.0])
    volume = pd.Series([1000, 1500, 1800, 1200, 900])
    conf = calculate_volume_price_confirmations(close, volume)

    # Bar 1: Price 100 -> 102 (UP), Vol 1000 -> 1500 (UP) -> price_up_volume_up
    assert conf["price_up_volume_up"].iloc[1] is True or conf["price_up_volume_up"].iloc[1] == 1
    # Bar 2: Price 102 -> 101 (DOWN), Vol 1500 -> 1800 (UP) -> price_down_volume_up
    assert conf["price_down_volume_up"].iloc[2] is True or conf["price_down_volume_up"].iloc[2] == 1
    # Bar 3: Price 101 -> 103 (UP), Vol 1800 -> 1200 (DOWN) -> price_up_volume_down
    assert conf["price_up_volume_down"].iloc[3] is True or conf["price_up_volume_down"].iloc[3] == 1
    # Bar 4: Price 103 -> 102 (DOWN), Vol 1200 -> 900 (DOWN) -> price_down_volume_down
    assert conf["price_down_volume_down"].iloc[4] is True or conf["price_down_volume_down"].iloc[4] == 1

