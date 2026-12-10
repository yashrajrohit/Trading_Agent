"""
Unit tests for RiskConfig, PositionSizer, DrawdownMonitor, Trade/Portfolio/Exposure
Validators, and RiskEngine / RiskService.
"""

from datetime import date, timedelta
import pandas as pd
import numpy as np
import pytest

from backend.strategy.schemas.signal_schema import TradeDirection
from backend.strategy.schemas.trade_plan_schema import TradePlan, PlanStatus
from backend.risk.risk_config import RiskConfig
from backend.risk.risk_engine import RiskEngine
from backend.risk.risk_service import RiskService
from backend.risk.schemas.risk_schema import (
    PortfolioState,
    OpenPosition,
    RiskDecisionType,
    RiskStateStatus,
)


def _make_plan(
    symbol="RELIANCE.NS",
    entry=1000.0,
    stop=980.0,
    target=1040.0,
    sector="Energy",
    sector_is_missing=False,
    status=PlanStatus.VALID,
    trading_date="2026-11-10",
):
    rps = round(entry - stop, 2)
    rew = round(target - entry, 2)
    rrr = round(rew / rps, 2) if rps > 0 else 0.0
    return TradePlan(
        trade_plan_id=f"PLAN_{symbol}",
        signal_id=f"SIG_{symbol}",
        watchlist_id="WL_001",
        symbol=symbol,
        company_name=symbol,
        sector=sector,
        sector_is_missing=sector_is_missing,
        strategy_id="trend_following",
        strategy_name="Trend Following",
        strategy_version="1.0.0",
        direction=TradeDirection.LONG,
        reference_price=entry,
        entry_price=entry,
        stop_loss=stop,
        target_price=target,
        risk_per_share=rps,
        potential_reward_per_share=rew,
        reward_risk_ratio=rrr,
        market_regime="BULLISH",
        created_at="2026-11-06T15:35:00+05:30",
        trading_date=trading_date,
        strategy_config_hash="abc123",
        plan_status=status,
    )


def _make_portfolio(
    equity=1_000_000.0,
    avail=1_000_000.0,
    open_pos=None,
    daily_pnl=0.0,
    trading_date="2026-11-10",
    risk_state=RiskStateStatus.ACTIVE,
):
    pos_list = open_pos or []
    inv = sum(p.market_value for p in pos_list)
    return PortfolioState(
        account_equity=equity,
        available_capital=avail,
        invested_capital=inv,
        daily_realized_pnl=daily_pnl,
        daily_unrealized_pnl=0.0,
        open_positions=pos_list,
        trading_date=trading_date,
        risk_state=risk_state,
    )


def test_risk_profiles_and_validation():
    c = RiskConfig.from_profile("CONSERVATIVE")
    b = RiskConfig.from_profile("BALANCED")
    a = RiskConfig.from_profile("AGGRESSIVE")
    assert c.max_risk_per_trade_pct < b.max_risk_per_trade_pct < a.max_risk_per_trade_pct
    assert a.min_reward_risk_ratio >= 1.5  # Mandatory safety check preserved

    with pytest.raises(ValueError):
        RiskConfig(max_single_position_pct=90.0, max_portfolio_exposure_pct=50.0)


def test_position_sizing_risk_vs_capital_and_restrictions():
    cfg = RiskConfig(
        max_risk_per_trade_pct=0.5,      # Max risk = ₹5,000 on 10L
        max_single_position_pct=15.0,    # Max cap = ₹1,50,000
        enable_correlation_check=False,
    )
    engine = RiskEngine(cfg, persist_kill_switch=False)

    # Case 1: Pure Risk sizing -> Entry=1000, Stop=950 (risk/share=50) -> qty=5000/50 = 100 shares (Cap=100,000 < 150,000) -> APPROVED
    plan1 = _make_plan(entry=1000.0, stop=950.0, target=1100.0)
    dec1 = engine.evaluate_trade_plan(plan1, _make_portfolio())
    assert dec1.decision == RiskDecisionType.APPROVED
    assert dec1.approved_quantity == 100
    assert dec1.approved_capital == 100_000.0
    assert dec1.risk_amount == 5_000.0

    # Case 2: Capped by max_single_position_pct -> Entry=1000, Stop=980 (risk/share=20) -> qty_by_risk=250, qty_by_pos_cap=150 -> APPROVED_WITH_RESTRICTIONS
    plan2 = _make_plan(entry=1000.0, stop=980.0, target=1040.0)
    dec2 = engine.evaluate_trade_plan(plan2, _make_portfolio())
    assert dec2.decision == RiskDecisionType.APPROVED_WITH_RESTRICTIONS
    assert dec2.approved_quantity == 150
    assert dec2.approved_capital == 150_000.0

    # Case 3: Insufficient capital -> Zero quantity -> REJECTED
    dec3 = engine.evaluate_trade_plan(plan1, _make_portfolio(avail=500.0))
    assert dec3.decision == RiskDecisionType.REJECTED
    assert dec3.approved_quantity == 0
    assert "INSUFFICIENT_CAPITAL_FOR_SINGLE_SHARE" in dec3.rejection_reasons


def test_trade_level_and_portfolio_rejections():
    cfg = RiskConfig(max_open_positions=2, max_portfolio_exposure_pct=80.0, enable_correlation_check=False)
    engine = RiskEngine(cfg, persist_kill_switch=False)
    port = _make_portfolio()

    # Invalid stop >= entry
    bad_stop = _make_plan(entry=100.0, stop=105.0, target=130.0)
    dec_bs = engine.evaluate_trade_plan(bad_stop, port)
    assert dec_bs.decision == RiskDecisionType.REJECTED

    # Invalid R:R (< 1.5)
    bad_rr = _make_plan(entry=100.0, stop=96.0, target=104.0)  # R:R = 1.0
    dec_rr = engine.evaluate_trade_plan(bad_rr, port)
    assert dec_rr.decision == RiskDecisionType.REJECTED
    assert any("REWARD_RISK_BELOW_MIN" in r for r in dec_rr.rejection_reasons)

    # Duplicate open position & max open positions
    pos1 = OpenPosition(symbol="TCS.NS", quantity=50, entry_price=2000.0, stop_loss=1950.0, sector="IT")
    pos2 = OpenPosition(symbol="INFY.NS", quantity=100, entry_price=1000.0, stop_loss=970.0, sector="IT")
    dec_dup = engine.evaluate_trade_plan(_make_plan(symbol="TCS.NS", sector="IT"), _make_portfolio(avail=900_000.0, open_pos=[pos1]))
    assert dec_dup.decision == RiskDecisionType.REJECTED
    assert any("DUPLICATE_OPEN_POSITION" in r for r in dec_dup.rejection_reasons)

    dec_max = engine.evaluate_trade_plan(_make_plan(symbol="HDFCBANK.NS", sector="Financials"), _make_portfolio(avail=800_000.0, open_pos=[pos1, pos2]))
    assert dec_max.decision == RiskDecisionType.REJECTED
    assert any("MAX_OPEN_POSITIONS_REACHED" in r for r in dec_max.rejection_reasons)


def test_sector_limits_missing_sector_policies_and_correlation():
    # 1. Sector exposure limit (30% = ₹3,00,000)
    pos_sec = OpenPosition(symbol="ICICIBANK.NS", quantity=300, entry_price=1000.0, stop_loss=980.0, sector="Financials")
    cfg = RiskConfig(max_sector_exposure_pct=30.0, enable_correlation_check=False)
    engine = RiskEngine(cfg, persist_kill_switch=False)

    dec_sec = engine.evaluate_trade_plan(
        _make_plan(symbol="HDFCBANK.NS", entry=1000.0, stop=980.0, target=1040.0, sector="Financials"),
        _make_portfolio(avail=700_000.0, open_pos=[pos_sec]),
    )
    assert dec_sec.decision == RiskDecisionType.REJECTED
    assert "SECTOR_EXPOSURE_EXCEEDED" in dec_sec.rejection_reasons or "SECTOR_EXPOSURE_LIMIT_REACHED" in dec_sec.rejection_reasons

    # 2. Missing sector policy = REJECT
    cfg_rej = RiskConfig(missing_sector_policy="REJECT", enable_correlation_check=False)
    dec_ms = RiskEngine(cfg_rej, persist_kill_switch=False).evaluate_trade_plan(
        _make_plan(sector=None, sector_is_missing=True), _make_portfolio()
    )
    assert dec_ms.decision == RiskDecisionType.REJECTED
    assert any("MISSING_SECTOR_METADATA_REJECTED" in r for r in dec_ms.rejection_reasons)

    # 3. Correlation check: identical price movements -> corr ~ 1.0 > 0.85 -> REJECTED
    dates = [(date(2026, 8, 1) + timedelta(days=i)).isoformat() for i in range(70)]
    returns = np.sin(np.linspace(0, 10, 70)) * 0.02
    closes = 100.0 * np.cumprod(1.0 + returns)
    p_df = pd.DataFrame({"date": dates, "close": closes})

    cfg_corr = RiskConfig(enable_correlation_check=True, correlation_lookback_days=60, max_correlation_threshold=0.85)
    pos_corr = OpenPosition(symbol="PEER1.NS", quantity=10, entry_price=100.0, stop_loss=95.0, sector="Metals")
    dec_corr = RiskEngine(cfg_corr, persist_kill_switch=False).evaluate_trade_plan(
        _make_plan(symbol="PEER2.NS", entry=100.0, stop=95.0, target=110.0, sector="Auto"),
        _make_portfolio(avail=999_000.0, open_pos=[pos_corr]),
        price_history_map={"PEER1.NS": p_df, "PEER2.NS": p_df},
    )
    assert dec_corr.decision == RiskDecisionType.REJECTED
    assert any("HIGH_CORRELATION_EXPOSURE" in r for r in dec_corr.rejection_reasons)


def test_daily_loss_limit_and_kill_switch_lifecycle():
    cfg = RiskConfig(max_daily_loss_pct=2.0, kill_switch_auto_reset_new_date=True, enable_correlation_check=False)
    engine = RiskEngine(cfg, persist_kill_switch=False)
    plan = _make_plan(trading_date="2026-11-10")

    # Breach 2% daily loss (-20,000 on 10,00,000) -> trips kill switch!
    breached_port = _make_portfolio(daily_pnl=-21_000.0, trading_date="2026-11-10")
    dec_halt = engine.evaluate_trade_plan(plan, breached_port)
    assert dec_halt.decision == RiskDecisionType.REJECTED
    assert dec_halt.risk_checks["daily_loss_limit"] == "FAIL"

    # Even if P&L looks flat on a second trade on SAME day, Kill Switch MUST remain HALTED (no mid-session auto-reset)
    same_day_clean_port = _make_portfolio(daily_pnl=0.0, trading_date="2026-11-10")
    dec_still_halted = engine.evaluate_trade_plan(plan, same_day_clean_port)
    assert dec_still_halted.decision == RiskDecisionType.REJECTED
    assert any("KILL_SWITCH_HALTED" in r for r in dec_still_halted.rejection_reasons)

    # New trading session date auto-resets if configured
    next_day_plan = _make_plan(trading_date="2026-11-11")
    next_day_port = _make_portfolio(daily_pnl=0.0, trading_date="2026-11-11")
    dec_next = engine.evaluate_trade_plan(next_day_plan, next_day_port)
    assert dec_next.decision != RiskDecisionType.REJECTED

