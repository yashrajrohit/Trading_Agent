"""
Unit tests for WatchlistConfig, DataQualityValidator, and MarketRegimeDetector.
Covers all OHLCV/indicator edge cases, warm-up rules, and deterministic regime rules.
"""

from datetime import date, timedelta
import pandas as pd
import numpy as np
import pytest

from backend.watchlist.watchlist_config import WatchlistConfig
from backend.watchlist.data_quality_validator import DataQualityValidator, CORE_REQUIRED_INDICATORS
from backend.watchlist.market_regime import MarketRegimeDetector
from backend.watchlist.schemas.watchlist_schema import (
    DataQualityStatus,
    RejectionReason,
    MarketRegimeType,
)


def make_valid_price_and_ind(n=260, start_price=100.0, trend_step=0.2, end_date=date(2026, 11, 6)):
    dates = []
    cur = end_date
    while len(dates) < n:
        if cur.weekday() < 5:
            dates.append(cur.isoformat())
        cur -= timedelta(days=1)
    dates.reverse()

    closes = [start_price + i * trend_step for i in range(n)]
    price_df = pd.DataFrame({
        "date": dates,
        "symbol": ["TEST.NS"] * n,
        "open": [c * 0.998 for c in closes],
        "high": [c * 1.005 for c in closes],
        "low": [c * 0.995 for c in closes],
        "close": closes,
        "adj_close": closes,
        "volume": [1_000_000] * n,
    })

    ind_df = pd.DataFrame({
        "date": dates,
        "symbol": ["TEST.NS"] * n,
        "close": closes,
        "volume": [1_000_000] * n,
        "sma_20": [c * 0.98 for c in closes],
        "sma_50": [c * 0.95 for c in closes],
        "sma_200": [c * 0.90 for c in closes],
        "ema_20": [c * 0.985 for c in closes],
        "ema_50": [c * 0.96 for c in closes],
        "close_above_sma20": [True] * n,
        "close_above_sma50": [True] * n,
        "close_above_sma200": [True] * n,
        "sma20_above_sma50": [True] * n,
        "sma50_above_sma200": [True] * n,
        "ema20_above_ema50": [True] * n,
        "rsi_14": [58.0] * n,
        "macd": [2.5] * n,
        "macd_signal": [1.8] * n,
        "macd_histogram": [0.7] * n,
        "roc_10": [3.0] * n,
        "roc_20": [5.0] * n,
        "atr_14": [c * 0.02 for c in closes],
        "bollinger_upper": [c * 1.05 for c in closes],
        "bollinger_middle": [c * 0.98 for c in closes],
        "bollinger_lower": [c * 0.91 for c in closes],
        "bollinger_bandwidth": [0.14] * n,
        "bollinger_percent_b": [0.75] * n,
        "historical_volatility": [22.0] * n,
        "volume_sma_20": [900_000.0] * n,
        "relative_volume": [1.25] * n,
        "relative_strength_20d": [2.5] * n,
        "relative_strength_60d": [4.0] * n,
    })
    return price_df, ind_df


def test_watchlist_config_weights_and_profiles():
    cfg = WatchlistConfig()
    assert abs(sum(cfg.weights_dict.values()) - 100.0) < 1e-6

    with pytest.raises(ValueError, match="must sum to 100.0"):
        WatchlistConfig(weight_trend_strength=50.0)

    tm_cfg = WatchlistConfig.from_profile("trend_momentum", max_watchlist_size=8)
    assert tm_cfg.scoring_profile == "trend_momentum"
    assert tm_cfg.max_watchlist_size == 8
    assert tm_cfg.compute_hash() == WatchlistConfig.from_profile("trend_momentum", max_watchlist_size=8).compute_hash()


def test_data_quality_valid_and_partially_valid():
    p_df, i_df = make_valid_price_and_ind(n=260)
    validator = DataQualityValidator(WatchlistConfig(min_history_sessions=200))

    qa = validator.validate_candidate("TEST.NS", p_df, i_df)
    assert qa.status == DataQualityStatus.VALID
    assert qa.rejection_reasons == []

    # Drop optional indicator -> PARTIALLY_VALID
    i_partial = i_df.drop(columns=["bollinger_bandwidth"])
    qa_part = validator.validate_candidate("TEST.NS", p_df, i_partial)
    assert qa_part.status == DataQualityStatus.PARTIALLY_VALID
    assert "bollinger_bandwidth" in qa_part.missing_indicators


def test_data_quality_rejects_edge_cases():
    p_df, i_df = make_valid_price_and_ind(n=260)
    validator = DataQualityValidator(WatchlistConfig(min_history_sessions=200))

    # 1. Missing history
    qa_empty = validator.validate_candidate("TEST.NS", pd.DataFrame(), i_df)
    assert qa_empty.status == DataQualityStatus.INVALID
    assert RejectionReason.INSUFFICIENT_HISTORY in qa_empty.rejection_reasons

    # 2. Insufficient history & incomplete warm-up
    qa_short = validator.validate_candidate("TEST.NS", p_df.tail(30), i_df.tail(30))
    assert qa_short.status == DataQualityStatus.INVALID
    assert RejectionReason.INSUFFICIENT_HISTORY in qa_short.rejection_reasons

    # 3. Zero volume on latest session
    p_zvol = p_df.copy()
    p_zvol.loc[p_zvol.index[-1], "volume"] = 0
    qa_zvol = validator.validate_candidate("TEST.NS", p_zvol, i_df)
    assert qa_zvol.status == DataQualityStatus.INVALID
    assert RejectionReason.ZERO_VOLUME in qa_zvol.rejection_reasons

    # 4. Negative price
    p_neg = p_df.copy()
    p_neg.loc[p_neg.index[-1], "close"] = -10.0
    qa_neg = validator.validate_candidate("TEST.NS", p_neg, i_df)
    assert qa_neg.status == DataQualityStatus.INVALID
    assert RejectionReason.INVALID_PRICE in qa_neg.rejection_reasons

    # 5. High < Low
    p_hl = p_df.copy()
    p_hl.loc[p_hl.index[-1], "high"] = 50.0
    p_hl.loc[p_hl.index[-1], "low"] = 100.0
    qa_hl = validator.validate_candidate("TEST.NS", p_hl, i_df)
    assert qa_hl.status == DataQualityStatus.INVALID
    assert RejectionReason.INVALID_OHLC in qa_hl.rejection_reasons

    # 6. NaN & Inf indicators
    i_nan = i_df.copy()
    i_nan.loc[i_nan.index[-1], "rsi_14"] = np.nan
    qa_nan = validator.validate_candidate("TEST.NS", p_df, i_nan)
    assert qa_nan.status == DataQualityStatus.INVALID
    assert RejectionReason.MISSING_REQUIRED_INDICATOR in qa_nan.rejection_reasons

    i_inf = i_df.copy()
    i_inf.loc[i_inf.index[-1], "atr_14"] = np.inf
    qa_inf = validator.validate_candidate("TEST.NS", p_df, i_inf)
    assert qa_inf.status == DataQualityStatus.INVALID
    assert RejectionReason.MISSING_REQUIRED_INDICATOR in qa_inf.rejection_reasons

    # 7. Duplicate timestamps
    p_dup = pd.concat([p_df, p_df.tail(1)], ignore_index=True)
    qa_dup = validator.validate_candidate("TEST.NS", p_dup, i_df)
    assert qa_dup.status == DataQualityStatus.INVALID
    assert RejectionReason.DUPLICATE_TIMESTAMPS in qa_dup.rejection_reasons

    # 8. Stale data
    latest_d = pd.to_datetime(p_df["date"].iloc[-1]).date()
    qa_stale = validator.validate_candidate("TEST.NS", p_df, i_df, expected_cutoff_date=latest_d + timedelta(days=15))
    assert qa_stale.status == DataQualityStatus.INVALID
    assert RejectionReason.STALE_DATA in qa_stale.rejection_reasons

    # 9. Symbol mismatch
    p_sym = p_df.copy()
    p_sym["symbol"] = "OTHER.NS"
    qa_sym = validator.validate_candidate("TEST.NS", p_sym, i_df)
    assert qa_sym.status == DataQualityStatus.INVALID
    assert RejectionReason.SYMBOL_MISMATCH in qa_sym.rejection_reasons

    # 10. Price discontinuity (> 40%)
    p_jump = p_df.copy()
    p_jump.loc[p_jump.index[-1], "close"] = p_jump["close"].iloc[-2] * 2.0
    p_jump.loc[p_jump.index[-1], "high"] = p_jump["close"].iloc[-1] * 1.01
    qa_jump = validator.validate_candidate("TEST.NS", p_jump, i_df)
    assert qa_jump.status == DataQualityStatus.INVALID
    assert RejectionReason.PRICE_DISCONTINUITY in qa_jump.rejection_reasons


def test_market_regime_detector_classifications():
    detector = MarketRegimeDetector(WatchlistConfig())

    # 1. Missing benchmark -> UNKNOWN
    res_unknown = detector.detect_regime(None)
    assert res_unknown.regime == MarketRegimeType.UNKNOWN

    # 2. Bullish uptrend benchmark
    p_bull, i_bull = make_valid_price_and_ind(n=250, start_price=20000.0, trend_step=25.0)
    res_bull = detector.detect_regime(p_bull, constituent_indicators={"A.NS": i_bull, "B.NS": i_bull})
    assert res_bull.regime == MarketRegimeType.BULLISH

    # 3. Bearish downtrend benchmark
    p_bear, i_bear = make_valid_price_and_ind(n=250, start_price=26000.0, trend_step=-25.0)
    i_bear["close_above_sma50"] = False
    i_bear["roc_20"] = -5.0
    res_bear = detector.detect_regime(p_bear, constituent_indicators={"A.NS": i_bear})
    assert res_bear.regime == MarketRegimeType.BEARISH

    # 4. High Volatility benchmark (large intraday swings -> high ATR% and HV)
    p_hv = p_bull.copy()
    p_hv["high"] = p_hv["close"] * 1.04
    p_hv["low"] = p_hv["close"] * 0.96
    p_hv.loc[p_hv.index[-10:], "close"] = [p_hv["close"].iloc[-11] * (1.03 if k % 2 == 0 else 0.97) for k in range(10)]
    res_hv = detector.detect_regime(p_hv)
    assert res_hv.regime == MarketRegimeType.HIGH_VOLATILITY
