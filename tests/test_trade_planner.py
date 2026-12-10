"""
Unit tests for TradePlanner, EntryEstimator, StopLossEstimator,
TargetEstimator, and RewardRiskCalculator.
"""

from datetime import date, timedelta
import pandas as pd

from backend.watchlist.schemas.watchlist_schema import (
    WatchlistCandidate,
    SetupDetail,
    SetupType,
    ScoreBreakdown,
    DataQualityStatus,
    MarketRegimeType,
)
from backend.strategy.strategy_config import StrategyConfig
from backend.strategy.strategies import TrendFollowingStrategy
from backend.strategy.planning import (
    TradePlanner,
    RewardRiskCalculator,
)
from backend.strategy.schemas.signal_schema import StrategySignal, SignalType, TradeDirection
from backend.strategy.schemas.trade_plan_schema import PlanStatus
from backend.strategy.schemas.strategy_schema import MarketContext


def _sample_inputs(ref_price=500.0, atr_14=10.0, wl_entry=None, true_sector="Financials"):
    dates = [(date(2026, 10, 1) + timedelta(days=i)).isoformat() for i in range(60)]
    p_df = pd.DataFrame({
        "date": dates,
        "symbol": ["BANK.NS"] * 60,
        "open": [ref_price * 0.99] * 60,
        "high": [ref_price * 1.01] * 60,
        "low": [ref_price * 0.985] * 60,
        "close": [ref_price] * 60,
        "volume": [500_000] * 60,
    })
    i_df = pd.DataFrame({
        "date": dates,
        "symbol": ["BANK.NS"] * 60,
        "sma_20": [ref_price * 0.98] * 60,
        "sma_50": [ref_price * 0.95] * 60,
        "atr_14": [atr_14] * 60,
        "rsi_14": [60.0] * 60,
    })
    cand = WatchlistCandidate(
        symbol="BANK.NS",
        company_name="Bank Ltd",
        sector="Fallback Industry",
        rank=1,
        score=85.0,
        data_quality_status=DataQualityStatus.VALID,
        hypothetical_entry=wl_entry,
        volatility_metrics={"atr_14": atr_14},
        setup=SetupDetail(setup_type=SetupType.TREND_CONTINUATION, setup_quality=85.0),
        score_breakdown=ScoreBreakdown(
            overall_score=85.0, pre_regime_score=85.0,
            trend_score=80.0, momentum_score=80.0, relative_strength_score=80.0,
            liquidity_score=80.0, volatility_score=80.0, setup_score=85.0,
        ),
    )
    sig = StrategySignal(
        signal_id="SIG_001",
        watchlist_id="WL_001",
        symbol="BANK.NS",
        strategy_id="trend_following",
        strategy_name="Trend Following",
        strategy_version="1.0.0",
        signal_type=SignalType.LONG_ENTRY,
        direction=TradeDirection.LONG,
        signal_timestamp="2026-11-06T15:30:00+05:30",
        evaluation_date="2026-11-09",
        reference_price=ref_price,
        signal_strength=85.0,
        confidence=0.85,
        market_regime="BULLISH",
        supporting_indicators={"atr_14": atr_14, "sma_20": ref_price * 0.98},
        supporting_conditions=["Close > SMA50"],
        invalidation_conditions=["Close < SMA50"],
        is_valid=True,
    )
    ctx = MarketContext(
        watchlist_id="WL_001",
        trading_date="2026-11-09",
        cutoff_date="2026-11-06",
        universe="NIFTY_50",
        market_regime=MarketRegimeType.BULLISH,
        price_history_map={"BANK.NS": p_df},
        indicator_history_map={"BANK.NS": i_df},
        true_sector_map={"BANK.NS": true_sector},
    )
    return sig, cand, ctx


def test_trade_planner_valid_plan_math_and_sector_attribution():
    cfg = StrategyConfig(trend_stop_atr_mult=1.5, trend_target_rr=2.0, min_reward_risk_ratio=1.5)
    planner = TradePlanner(cfg)
    sig, cand, ctx = _sample_inputs(ref_price=500.0, atr_14=10.0, wl_entry=500.0, true_sector="Financials")

    plan = planner.create_trade_plan(sig, TrendFollowingStrategy(), cand, ctx)
    assert plan.plan_status == PlanStatus.VALID
    assert plan.entry_price == 500.0
    assert plan.stop_loss < plan.entry_price < plan.target_price
    assert plan.risk_per_share == round(plan.entry_price - plan.stop_loss, 2)
    assert plan.potential_reward_per_share == round(plan.target_price - plan.entry_price, 2)
    assert plan.reward_risk_ratio >= 1.5
    assert plan.sector == "Financials"
    assert plan.sector_is_missing is False
    assert plan.estimated_cost_pct > 0.0

    # When Stock.sector is missing (None), must flag sector_is_missing=True and NOT reuse fallback industry
    _, cand_no_sec, ctx_no_sec = _sample_inputs(true_sector=None)
    plan_no_sec = planner.create_trade_plan(sig, TrendFollowingStrategy(), cand_no_sec, ctx_no_sec)
    assert plan_no_sec.sector is None
    assert plan_no_sec.sector_is_missing is True


def test_trade_planner_rejects_invalid_cases():
    cfg = StrategyConfig(max_entry_deviation_pct=3.0, min_reward_risk_ratio=1.5)
    planner = TradePlanner(cfg)

    # 1. Stale entry deviation (> 3% from watchlist entry)
    sig, cand, ctx = _sample_inputs(ref_price=500.0, atr_14=10.0, wl_entry=450.0)
    plan_stale = planner.create_trade_plan(sig, TrendFollowingStrategy(), cand, ctx)
    assert plan_stale.plan_status == PlanStatus.INVALID
    assert any("STALE_ENTRY" in e for e in plan_stale.validation_errors)

    # 2. Missing / zero ATR -> invalid stop
    sig_no_atr, cand_no_atr, ctx_no_atr = _sample_inputs(ref_price=500.0, atr_14=0.0)
    plan_no_atr = planner.create_trade_plan(sig_no_atr, TrendFollowingStrategy(), cand_no_atr, ctx_no_atr)
    assert plan_no_atr.plan_status == PlanStatus.INVALID
    assert any("INVALID_OR_MISSING_ATR" in e for e in plan_no_atr.validation_errors)

    # 3. Excessive stop distance (> max_stop_distance_pct)
    sig_wide, cand_wide, ctx_wide = _sample_inputs(ref_price=100.0, atr_14=10.0)  # 1.5 * 10 = 15% > 8% max
    plan_wide = planner.create_trade_plan(sig_wide, TrendFollowingStrategy(), cand_wide, ctx_wide)
    assert plan_wide.plan_status == PlanStatus.INVALID
    assert any("STOP_TOO_WIDE" in e for e in plan_wide.validation_errors)

    # 4. RewardRiskCalculator invalid ordering checks
    _, _, _, err_zero = RewardRiskCalculator.calculate(100.0, 100.0, 120.0)
    assert err_zero is not None and "NON_POSITIVE_RISK" in err_zero
    _, _, _, err_neg_rew = RewardRiskCalculator.calculate(100.0, 95.0, 98.0)
    assert err_neg_rew is not None and "NON_POSITIVE_REWARD" in err_neg_rew

