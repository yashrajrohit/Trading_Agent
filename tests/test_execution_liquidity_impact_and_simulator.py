"""
PS-10 Tests: Liquidity Analysis, ADV/Participation Scenarios, Market Impact Models,
Calibration Eligibility Honesty & Research Execution Simulator (incl. Disabled TWAP/VWAP Gate).
"""

import numpy as np
import pandas as pd
import pytest

from backend.execution_research import (
    EvidenceSourceType,
    ExecutionOrderStyle,
    ExecutionResearchConfig,
    ImpactModelType,
    LiquidityTier,
)
from backend.execution_research.exceptions import UnsupportedMicrostructureModeError
from backend.execution_research.liquidity.liquidity_analyzer import LiquidityAnalyzer
from backend.execution_research.market_impact.impact_models import MarketImpactEstimator
from backend.execution_research.policies.policy_registry import ExecutionPolicyRegistry
from backend.execution_research.simulation.execution_simulator import ResearchExecutionSimulator


def _make_liq_df(start="2026-01-01", periods=60, close_px=1500.0, vol=500_000.0):
    dates = pd.bdate_range(start, periods=periods)
    rng = np.random.default_rng(11)
    closes = close_px * np.cumprod(1.0 + rng.normal(0.0005, 0.015, len(dates)))
    return pd.DataFrame(
        {
            "date": [d.strftime("%Y-%m-%d") for d in dates],
            "open": closes,
            "high": closes * 1.01,
            "low": closes * 0.99,
            "close": closes,
            "volume": [vol] * len(dates),
        }
    )


def test_liquidity_tiers_missing_volume_and_market_impact():
    cfg = ExecutionResearchConfig()
    liq = LiquidityAnalyzer(config=cfg)

    df_high = _make_liq_df(close_px=2000.0, vol=500_000.0)  # ₹100 Cr/day -> HIGH_LIQUIDITY
    df_low = _make_liq_df(close_px=100.0, vol=250_000.0)    # ₹2.5 Cr/day -> LOW_LIQUIDITY
    df_zero = _make_liq_df(close_px=500.0, vol=0.0)
    est_dt = df_high["date"].iloc[-1]

    m_hi = liq.evaluate_symbol("HIGH.NS", est_dt, price_df=df_high)
    assert m_hi.liquidity_tier == LiquidityTier.HIGH_LIQUIDITY
    assert m_hi.provenance == EvidenceSourceType.EOD_ESTIMATE
    assert set(m_hi.participation_scenarios.keys()) == {"1pct_ADV", "2pct_ADV", "5pct_ADV", "10pct_ADV", "15pct_ADV"}

    m_lo = liq.evaluate_symbol("LOW.NS", est_dt, price_df=df_low)
    assert m_lo.liquidity_tier == LiquidityTier.LOW_LIQUIDITY

    m_zero = liq.evaluate_symbol("ZERO.NS", est_dt, price_df=df_zero)
    assert m_zero.liquidity_tier == LiquidityTier.INSUFFICIENT_DATA
    assert "ZERO_TRADED_VOLUME_IN_WINDOW" in m_zero.warnings

    # Market impact models & calibration honesty (< 30 fills -> calibration_eligible=False)
    imp_est = MarketImpactEstimator(cfg)
    assert imp_est.check_calibration_eligibility(5) is False
    assert imp_est.check_calibration_eligibility(30) is True

    sq = imp_est.estimate("HIGH.NS", 5000, 2000.0, adv_shares=500_000.0, daily_vol_pct=1.5, model_type=ImpactModelType.SQUARE_ROOT, observed_calibration_samples=3)
    assert sq.calibration_eligible is False
    assert sq.provenance == EvidenceSourceType.MODEL_ESTIMATE
    assert sq.participation_rate_pct == pytest.approx(1.0, abs=0.01)
    assert sq.estimated_impact_bps == pytest.approx(0.35 * 0.015 * 0.1 * 10000.0, abs=0.2)

    missing_adv = imp_est.estimate("ZERO.NS", 100, 500.0, adv_shares=0.0, daily_vol_pct=1.5)
    assert missing_adv.provenance == EvidenceSourceType.UNAVAILABLE


def test_simulator_partial_fills_zero_volume_guard_and_disabled_vwap():
    cfg = ExecutionResearchConfig()
    sim = ResearchExecutionSimulator(cfg)
    pol_reg = ExecutionPolicyRegistry()
    pol_c = pol_reg.get_policy("POL_C_PARTICIPATION_CAPPED")  # 2% ADV cap

    # 1. Partial fill when requested (1000) > 2% * 10,000 ADV (200 shares)
    out = sim.simulate_order(
        symbol="TEST.NS", side="BUY", requested_quantity=1000, reference_price=500.0,
        decision_date="2026-08-01", adv_shares=10_000.0, daily_vol_pct=1.5, policy=pol_c,
    )
    assert out.filled_quantity == 200
    assert out.unfilled_quantity == 800
    assert out.completion_ratio == pytest.approx(0.2, abs=0.001)
    assert out.provenance == EvidenceSourceType.SIMULATED

    # 2. Missing volume -> HOLD_ZERO_FILL (0 filled, no fabricated liquidity!)
    miss_out = sim.simulate_order(
        symbol="NOVOL.NS", side="BUY", requested_quantity=100, reference_price=500.0,
        decision_date="2026-08-01", adv_shares=None,
    )
    assert miss_out.filled_quantity == 0
    assert miss_out.rejected_by_policy is True
    assert "MISSING_VOLUME_HOLD_ZERO_FILL" in (miss_out.rejection_reason or "")

    # 3. Unsupported TWAP / VWAP style raises UnsupportedMicrostructureModeError cleanly!
    with pytest.raises(UnsupportedMicrostructureModeError):
        sim.simulate_order(
            symbol="TEST.NS", side="BUY", requested_quantity=100, reference_price=500.0,
            decision_date="2026-08-01", adv_shares=10_000.0, order_style=ExecutionOrderStyle.VWAP_STYLE,
        )

