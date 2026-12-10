"""
Unit tests for StrategyRegistry, all 5 independent Strategy plugins,
Regime-Aware StrategySelector, and SignalGenerator/Validator.
"""

from datetime import date, timedelta
import pandas as pd
import pytest

from backend.watchlist.schemas.watchlist_schema import (
    WatchlistCandidate,
    SetupDetail,
    SetupType,
    ScoreBreakdown,
    DataQualityStatus,
    MarketRegimeType,
)
from backend.strategy.strategy_config import StrategyConfig
from backend.strategy.registry import StrategyRegistry, create_default_registry
from backend.strategy.strategies import (
    BaseStrategy,
    TrendFollowingStrategy,
    MomentumStrategy,
    BreakoutStrategy,
    PullbackStrategy,
    MeanReversionStrategy,
)
from backend.strategy.signals.signal_generator import SignalGenerator
from backend.strategy.schemas.signal_schema import SignalType
from backend.strategy.schemas.strategy_schema import MarketContext


def _make_hist(n=220, start_price=100.0, step=0.3, end_date=date(2026, 11, 6)):
    dates = []
    cur = end_date
    while len(dates) < n:
        if cur.weekday() < 5:
            dates.append(cur.isoformat())
        cur -= timedelta(days=1)
    dates.reverse()

    closes = [start_price + i * step for i in range(n)]
    p_df = pd.DataFrame({
        "date": dates,
        "symbol": ["TEST.NS"] * n,
        "open": [c * 0.996 for c in closes],
        "high": [c * 1.006 for c in closes],
        "low": [c * 0.994 for c in closes],
        "close": closes,
        "adj_close": closes,
        "volume": [1_000_000] * n,
    })
    i_df = pd.DataFrame({
        "date": dates,
        "symbol": ["TEST.NS"] * n,
        "close": closes,
        "sma_20": [c * 0.97 for c in closes],
        "sma_50": [c * 0.93 for c in closes],
        "sma_200": [c * 0.85 for c in closes],
        "ema_20": [c * 0.975 for c in closes],
        "rsi_14": [60.0] * n,
        "macd": [3.0] * n,
        "macd_signal": [2.0] * n,
        "macd_histogram": [1.0] * n,
        "roc_10": [3.5] * n,
        "roc_20": [5.5] * n,
        "atr_14": [c * 0.02 for c in closes],
        "bollinger_lower": [c * 0.90 for c in closes],
        "bollinger_percent_b": [0.75] * n,
        "relative_volume": [1.4] * n,
        "relative_strength_20d": [3.5] * n,
        "trend_classification": ["STRONG_BULLISH"] * n,
    })
    return p_df, i_df


def _make_candidate(symbol="TEST.NS", setup_type=SetupType.TREND_CONTINUATION, dq=DataQualityStatus.VALID):
    return WatchlistCandidate(
        symbol=symbol,
        company_name="Test Corp",
        sector="IT",
        rank=1,
        score=85.0,
        data_quality_status=dq,
        market_metrics={"close": 165.0},
        liquidity_metrics={"avg_traded_value_cr": 50.0},
        relative_strength_metrics={"rs_20d": 3.5},
        volatility_metrics={"atr_14": 3.3, "atr_pct": 2.0},
        setup=SetupDetail(setup_type=setup_type, setup_quality=85.0),
        score_breakdown=ScoreBreakdown(
            overall_score=85.0,
            pre_regime_score=85.0,
            trend_score=90.0,
            momentum_score=85.0,
            relative_strength_score=80.0,
            liquidity_score=80.0,
            volatility_score=80.0,
            setup_score=85.0,
        ),
    )


def _make_ctx(p_df, i_df, regime=MarketRegimeType.BULLISH):
    return MarketContext(
        watchlist_id="WL_TEST",
        trading_date="2026-11-09",
        cutoff_date="2026-11-06",
        universe="NIFTY_50",
        market_regime=regime,
        price_history_map={"TEST.NS": p_df},
        indicator_history_map={"TEST.NS": i_df},
        true_sector_map={"TEST.NS": "IT"},
    )


def test_strategy_registry_registration_duplicates_and_enabling():
    reg = StrategyRegistry()
    t = TrendFollowingStrategy()
    reg.register(t)
    assert reg.get("trend_following") is t

    # Reject duplicate registration
    with pytest.raises(ValueError, match="Duplicate strategy registration"):
        reg.register(TrendFollowingStrategy())

    # Reject invalid non-BaseStrategy registration
    with pytest.raises(TypeError):
        reg.register("not_a_strategy")  # type: ignore

    # Enable / disable via StrategyConfig
    full_reg = create_default_registry()
    assert len(full_reg.list_all()) == 5
    cfg = StrategyConfig(enabled_strategies=["breakout", "pullback"])
    enabled_ids = [s.strategy_id for s in full_reg.list_enabled(cfg)]
    assert enabled_ids == ["breakout", "pullback"]


def test_five_strategies_positive_and_negative_qualification():
    cfg = StrategyConfig()
    cand = _make_candidate()

    # 1. Trend Following
    p_df, i_df = _make_hist(n=220)
    ctx_bull = _make_ctx(p_df, i_df, MarketRegimeType.BULLISH)
    sig_tf = TrendFollowingStrategy().generate_signal(cand, ctx_bull, cfg)
    assert sig_tf.signal_type == SignalType.LONG_ENTRY

    # 2. Momentum (rejects high RSI without MACD/ROC confirmation)
    sig_mom = MomentumStrategy().generate_signal(cand, ctx_bull, cfg)
    assert sig_mom.signal_type == SignalType.LONG_ENTRY
    i_bad_mom = i_df.copy()
    i_bad_mom.loc[i_bad_mom.index[-1], "macd_histogram"] = -1.5
    ctx_bad_mom = _make_ctx(p_df, i_bad_mom, MarketRegimeType.BULLISH)
    assert MomentumStrategy().generate_signal(cand, ctx_bad_mom, cfg).signal_type == SignalType.NO_TRADE

    # 3. Breakout (must clear prior 20d high & not overextended)
    p_bo, i_bo = _make_hist(n=220)
    prior_high = p_bo["high"].iloc[-21:-1].max()
    p_bo.loc[p_bo.index[-1], "close"] = prior_high * 1.02
    p_bo.loc[p_bo.index[-1], "high"] = prior_high * 1.025
    sig_bo = BreakoutStrategy().generate_signal(cand, _make_ctx(p_bo, i_bo, MarketRegimeType.BULLISH), cfg)
    assert sig_bo.signal_type == SignalType.LONG_ENTRY

    # 4. Pullback (close near SMA20/EMA20, RSI cooled [38..58], trend intact)
    p_pb, i_pb = _make_hist(n=220)
    ema20 = i_pb["ema_20"].iloc[-1]
    p_pb.loc[p_pb.index[-1], "close"] = ema20 * 1.005
    p_pb.loc[p_pb.index[-1], "open"] = ema20 * 0.998
    i_pb.loc[i_pb.index[-1], "rsi_14"] = 45.0
    sig_pb = PullbackStrategy().generate_signal(cand, _make_ctx(p_pb, i_pb, MarketRegimeType.BULLISH), cfg)
    assert sig_pb.signal_type == SignalType.LONG_ENTRY

    # 5. Mean Reversion (Sideways allowed with stabilization; disabled in Bullish/Bearish)
    p_mr, i_mr = _make_hist(n=220)
    p_mr.loc[p_mr.index[-1], "close"] = i_mr["sma_20"].iloc[-1] * 0.94
    p_mr.loc[p_mr.index[-1], "open"] = i_mr["sma_20"].iloc[-1] * 0.935  # green stabilization candle
    i_mr.loc[i_mr.index[-1], "rsi_14"] = 30.0
    i_mr.loc[i_mr.index[-1], "bollinger_percent_b"] = 0.08
    i_mr.loc[i_mr.index[-1], "trend_classification"] = "NEUTRAL"

    mr_strat = MeanReversionStrategy()
    assert mr_strat.generate_signal(cand, _make_ctx(p_mr, i_mr, MarketRegimeType.SIDEWAYS), cfg).signal_type == SignalType.LONG_ENTRY
    assert mr_strat.generate_signal(cand, _make_ctx(p_mr, i_mr, MarketRegimeType.BULLISH), cfg).signal_type == SignalType.NO_TRADE
    assert mr_strat.generate_signal(cand, _make_ctx(p_mr, i_mr, MarketRegimeType.BEARISH), cfg).signal_type == SignalType.NO_TRADE


def test_regime_matrix_restrictions_and_invalid_candidate():
    reg = create_default_registry()
    cfg = StrategyConfig()
    gen = SignalGenerator(reg, cfg)
    p_df, i_df = _make_hist(n=220)
    cand = _make_candidate()

    # BEARISH & UNKNOWN regimes produce NO_TRADE by default
    sig_bear, _, app_bear, _, _ = gen.evaluate_candidate(cand, _make_ctx(p_df, i_df, MarketRegimeType.BEARISH))
    assert sig_bear.signal_type == SignalType.NO_TRADE
    assert app_bear == []

    sig_unk, _, app_unk, _, _ = gen.evaluate_candidate(cand, _make_ctx(p_df, i_df, MarketRegimeType.UNKNOWN))
    assert sig_unk.signal_type == SignalType.NO_TRADE
    assert app_unk == []

    # INVALID candidate data quality must produce NO_TRADE
    bad_cand = _make_candidate(dq=DataQualityStatus.INVALID)
    sig_bad, _, _, _, _ = gen.evaluate_candidate(bad_cand, _make_ctx(p_df, i_df, MarketRegimeType.BULLISH))
    assert sig_bad.signal_type == SignalType.NO_TRADE

    # Duplicate signal suppression for same (symbol, strategy_id, timestamp)
    gen.reset_dedup_cache()
    sig1, _, _, _, _ = gen.evaluate_candidate(cand, _make_ctx(p_df, i_df, MarketRegimeType.BULLISH))
    assert sig1.signal_type == SignalType.LONG_ENTRY
    sig2, all2, _, _, _ = gen.evaluate_candidate(cand, _make_ctx(p_df, i_df, MarketRegimeType.BULLISH))
    assert sig2.signal_type == SignalType.NO_TRADE
    assert any("DUPLICATE_SIGNAL_SUPPRESSED" in s.validation_errors for s in all2)

