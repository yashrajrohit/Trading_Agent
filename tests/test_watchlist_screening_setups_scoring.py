"""
Unit tests for CandidateScreener, SetupDetector, LevelEstimator, CandidateScorer,
and WatchlistSelector.
"""

from datetime import date, timedelta
import pandas as pd
import numpy as np

from backend.watchlist.watchlist_config import WatchlistConfig
from backend.watchlist.candidate_screener import CandidateScreener
from backend.watchlist.setup_detector import SetupDetector
from backend.watchlist.level_estimator import LevelEstimator
from backend.watchlist.candidate_scorer import CandidateScorer
from backend.watchlist.watchlist_selector import WatchlistSelector
from backend.watchlist.schemas.watchlist_schema import (
    SetupType,
    MarketRegimeType,
    RejectionReason,
    WatchlistCandidate,
    SetupDetail,
    ScoreBreakdown,
    DataQualityStatus,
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


def test_screener_stages_liquidity_volatility_rs():
    p_df, i_df = make_valid_price_and_ind(n=220, start_price=100.0, trend_step=0.5)
    b_df, _ = make_valid_price_and_ind(n=220, start_price=100.0, trend_step=0.1)
    b_df["symbol"] = "^NSEI"

    cfg = WatchlistConfig(excluded_symbols=["BANNED.NS"], max_atr_pct=5.0)
    screener = CandidateScreener(cfg)

    res = screener.screen("TEST.NS", p_df, i_df, benchmark_df=b_df)
    assert res.passed is True
    rs20 = res.stage_details["relative_strength_metrics"]["rs_20d"]
    assert rs20 is not None and rs20 > 0.0  # Stock grew faster than benchmark

    # Excluded symbol test
    res_excl = screener.screen("BANNED.NS", p_df, i_df, benchmark_df=b_df)
    assert res_excl.passed is False
    assert RejectionReason.EXCLUDED_SYMBOL in res_excl.rejection_reasons

    # Extreme volatility rejection
    i_hv = i_df.copy()
    i_hv.loc[i_hv.index[-1], "atr_14"] = p_df["close"].iloc[-1] * 0.12  # 12% ATR > 5% max
    res_hv = screener.screen("TEST.NS", p_df, i_hv, benchmark_df=b_df)
    assert res_hv.passed is False
    assert RejectionReason.FAILED_VOLATILITY_FILTER in res_hv.rejection_reasons

    # Low liquidity rejection
    p_low = p_df.copy()
    p_low["volume"] = 100
    res_liq = screener.screen("TEST.NS", p_low, i_df, benchmark_df=b_df)
    assert res_liq.passed is False
    assert RejectionReason.FAILED_LIQUIDITY in res_liq.rejection_reasons


def test_setup_detector_all_setups_and_regime_suppression():
    cfg = WatchlistConfig(disable_mean_reversion_in_bearish=True)
    screener = CandidateScreener(cfg)
    detector = SetupDetector(cfg)

    # 1. Breakout setup: latest close breaks above prior 20-day high with RVOL >= 1.5
    p_bo, i_bo = make_valid_price_and_ind(n=220, start_price=100.0, trend_step=0.2)
    prior_max_high = p_bo["high"].iloc[-21:-1].max()
    p_bo.loc[p_bo.index[-1], "close"] = prior_max_high * 1.02
    p_bo.loc[p_bo.index[-1], "high"] = prior_max_high * 1.03
    i_bo.loc[i_bo.index[-1], "relative_volume"] = 1.8
    scr_bo = screener.screen("BO.NS", p_bo, i_bo)
    setup_bo, lvls_bo = detector.detect_setup("BO.NS", p_bo, scr_bo, MarketRegimeType.BULLISH)
    assert setup_bo.setup_type == SetupType.BREAKOUT
    assert setup_bo.is_hypothetical is True
    assert lvls_bo.is_valid is True
    assert lvls_bo.hypothetical_stop < lvls_bo.hypothetical_entry < lvls_bo.hypothetical_target

    # 2. Pullback setup: close near SMA20, RSI cooled into [38..58], no breakout
    p_pb, i_pb = make_valid_price_and_ind(n=220, start_price=100.0, trend_step=0.2)
    sma20_val = i_pb["sma_20"].iloc[-1]
    p_pb.loc[p_pb.index[-1], "close"] = sma20_val * 1.005  # within 0.5% of SMA20
    p_pb.loc[p_pb.index[-1], "high"] = sma20_val * 1.01
    p_pb.loc[p_pb.index[-1], "low"] = sma20_val * 0.99
    i_pb.loc[i_pb.index[-1], "rsi_14"] = 44.0
    i_pb.loc[i_pb.index[-1], "relative_volume"] = 0.8
    scr_pb = screener.screen("PB.NS", p_pb, i_pb)
    setup_pb, _ = detector.detect_setup("PB.NS", p_pb, scr_pb, MarketRegimeType.BULLISH)
    assert setup_pb.setup_type == SetupType.PULLBACK

    # 3. Mean Reversion setup: oversold RSI + low %B below SMA50, suppressed in BEARISH
    p_mr, i_mr = make_valid_price_and_ind(n=220, start_price=100.0, trend_step=0.2)
    sma50_val = i_mr["sma_50"].iloc[-1]
    p_mr.loc[p_mr.index[-1], "close"] = sma50_val * 0.92
    p_mr.loc[p_mr.index[-1], "high"] = sma50_val * 0.94
    p_mr.loc[p_mr.index[-1], "low"] = sma50_val * 0.90
    i_mr.loc[i_mr.index[-1], "rsi_14"] = 28.0
    i_mr.loc[i_mr.index[-1], "bollinger_percent_b"] = 0.05
    i_mr.loc[i_mr.index[-1], "relative_volume"] = 0.8
    i_mr.loc[i_mr.index[-1], "macd_histogram"] = -1.2
    scr_mr = screener.screen("MR.NS", p_mr, i_mr)
    setup_mr_side, _ = detector.detect_setup("MR.NS", p_mr, scr_mr, MarketRegimeType.SIDEWAYS)
    assert setup_mr_side.setup_type == SetupType.MEAN_REVERSION

    setup_mr_bear, _ = detector.detect_setup("MR.NS", p_mr, scr_mr, MarketRegimeType.BEARISH)
    assert setup_mr_bear.setup_type == SetupType.NO_SETUP


def test_level_estimator_invariants_and_missing_atr():
    p_df, _ = make_valid_price_and_ind(n=60, start_price=500.0, trend_step=1.0)
    est = LevelEstimator(WatchlistConfig(atr_stop_multiplier=1.5, target_rr_multiplier=2.0, min_risk_reward_ratio=1.5))

    # Valid levels
    lvls = est.estimate_levels(p_df, atr_14=10.0, setup_type=SetupType.TREND_CONTINUATION)
    assert lvls.is_valid is True
    assert lvls.hypothetical_stop < lvls.hypothetical_entry < lvls.hypothetical_target
    assert lvls.risk_reward_ratio >= 1.5

    # Missing ATR -> None levels with explanation
    lvls_no_atr = est.estimate_levels(p_df, atr_14=None, setup_type=SetupType.TREND_CONTINUATION)
    assert lvls_no_atr.is_valid is False
    assert lvls_no_atr.hypothetical_entry is None
    assert "ATR" in lvls_no_atr.explanation

    # NO_SETUP -> None levels
    lvls_none = est.estimate_levels(p_df, atr_14=10.0, setup_type=SetupType.NO_SETUP)
    assert lvls_none.is_valid is False
    assert lvls_none.hypothetical_entry is None


def test_candidate_scorer_missing_values_never_inflate():
    """Verify a candidate with missing indicators NEVER scores higher than complete strong stock."""
    cfg = WatchlistConfig()
    screener = CandidateScreener(cfg)
    detector = SetupDetector(cfg)
    scorer = CandidateScorer(cfg)

    p_full, i_full = make_valid_price_and_ind(n=220)
    b_df, _ = make_valid_price_and_ind(n=220, start_price=100.0, trend_step=0.05)

    scr_full = screener.screen("FULL.NS", p_full, i_full, benchmark_df=b_df)
    setup_full, _ = detector.detect_setup("FULL.NS", p_full, scr_full, MarketRegimeType.BULLISH)
    score_full = scorer.score_candidate("FULL.NS", scr_full, setup_full, MarketRegimeType.BULLISH)

    # Remove optional trend/momentum indicators
    i_sparse = i_full.copy()
    i_sparse.loc[i_sparse.index[-1], ["sma_200", "macd", "macd_signal", "macd_histogram", "roc_10", "roc_20"]] = np.nan
    scr_sparse = screener.screen("SPARSE.NS", p_full, i_sparse, benchmark_df=b_df)
    setup_sparse, _ = detector.detect_setup("SPARSE.NS", p_full, scr_sparse, MarketRegimeType.BULLISH)
    score_sparse = scorer.score_candidate("SPARSE.NS", scr_sparse, setup_sparse, MarketRegimeType.BULLISH)

    assert 0.0 <= score_full.overall_score <= 100.0
    assert 0.0 <= score_sparse.overall_score <= 100.0
    assert score_full.overall_score > score_sparse.overall_score


def _make_cand(symbol, score, rs_20d=2.0, liq=50.0, sector=None, setup_type=SetupType.TREND_CONTINUATION):
    return WatchlistCandidate(
        symbol=symbol,
        company_name=symbol,
        sector=sector,
        rank=1,
        score=score,
        data_quality_status=DataQualityStatus.VALID,
        relative_strength_metrics={"rs_20d": rs_20d},
        liquidity_metrics={"avg_traded_value_cr": liq},
        setup=SetupDetail(setup_type=setup_type, setup_quality=80.0),
        score_breakdown=ScoreBreakdown(
            overall_score=score,
            pre_regime_score=score,
            trend_score=80.0,
            momentum_score=80.0,
            relative_strength_score=80.0,
            liquidity_score=80.0,
            volatility_score=80.0,
            setup_score=80.0,
        ),
    )


def test_watchlist_selector_tiebreaking_caps_and_edge_cases():
    # 1. Empty list -> empty watchlist
    sel_empty, rej_empty = WatchlistSelector(WatchlistConfig()).select([])
    assert sel_empty == [] and rej_empty == []

    # 2. Single eligible candidate -> 1 selected (not forced to 10)
    sel_one, _ = WatchlistSelector(WatchlistConfig(max_watchlist_size=10)).select([_make_cand("ONE.NS", 75.0)])
    assert len(sel_one) == 1 and sel_one[0].rank == 1

    # 3. Deterministic tie-breaking & sector cap & missing sector handling
    cfg = WatchlistConfig(max_watchlist_size=4, max_stocks_per_sector=2, min_candidate_score=50.0)
    selector = WatchlistSelector(cfg)
    cands = [
        _make_cand("TIE_B.NS", 80.0, rs_20d=3.0, liq=100.0, sector="Tech"),
        _make_cand("TIE_A.NS", 80.0, rs_20d=3.0, liq=100.0, sector="Tech"),  # Beats TIE_B alphabetically
        _make_cand("TECH_3.NS", 79.0, sector="Tech"),  # Blocked by Tech sector cap (2)!
        _make_cand("NOSEC.NS", 78.0, sector=None),     # Missing sector handled gracefully
        _make_cand("LOW.NS", 40.0, sector="Energy"),   # Below min_candidate_score
        _make_cand("NOSETUP.NS", 85.0, sector="Auto", setup_type=SetupType.NO_SETUP),  # Disallowed setup
    ]

    selected, rejected = selector.select(cands)
    sel_syms = [c.symbol for c in selected]
    assert sel_syms == ["TIE_A.NS", "TIE_B.NS", "NOSEC.NS"]
    assert [c.rank for c in selected] == [1, 2, 3]

    rej_map = {r.symbol: r.rejection_reasons for r in rejected}
    assert RejectionReason.SECTOR_CAP_REACHED in rej_map["TECH_3.NS"]
    assert RejectionReason.BELOW_MIN_SCORE in rej_map["LOW.NS"]
    assert RejectionReason.DISALLOWED_SETUP in rej_map["NOSETUP.NS"]
