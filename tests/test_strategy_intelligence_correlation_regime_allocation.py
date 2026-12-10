"""
PS-11 Tests: Synchronized Correlations, Clustering, Diversification Breakdown,
Regime Intelligence, and Static/Adaptive Allocation Methods (ALLOC_A..ALLOC_I).
"""

import pandas as pd

from backend.strategy_intelligence.adapters.platform_adapters import StrategyBacktestBundle
from backend.strategy_intelligence.allocation.allocation_engine import StrategyAllocationEngine
from backend.strategy_intelligence.config import StrategyIntelligenceConfig
from backend.strategy_intelligence.enums import AllocationMethodType
from backend.strategy_intelligence.intelligence.ranking_correlation import (
    StrategyCorrelationEngine,
    StrategyRegimeAnalyzer,
)
from backend.strategy_intelligence.schemas import StrategyPerformanceSnapshot


def _snap(sid: str, dates: list[str], rets: list[float], trades: int = 25) -> StrategyPerformanceSnapshot:
    return StrategyPerformanceSnapshot(
        snapshot_id=f"SN_{sid}",
        strategy_id=sid,
        strategy_version="1.0.0",
        start_date=dates[0],
        end_date=dates[-1],
        trading_sessions=len(dates),
        total_trades=trades,
        daily_dates=dates,
        daily_returns=rets,
    )


def test_correlation_sign_clusters_misalignment_and_zero_variance_guard():
    cfg = StrategyIntelligenceConfig()
    corr_eng = StrategyCorrelationEngine(config=cfg)

    dates = [f"2026-{(i // 28) + 1:02d}-{(i % 28) + 1:02d}" for i in range(60)]
    base = [((i % 7) - 3) * 0.002 + (0.001 if i % 2 == 0 else -0.001) for i in range(60)]
    neg = [-x for x in base]
    ortho = [((i * 3) % 5 - 2) * 0.0015 for i in range(60)]
    # Misaligned subset (only last 45 dates)
    mis_dates = dates[15:]
    mis_rets = base[15:]

    sn_a = _snap("strat_a", dates, base)
    sn_a_dup = _snap("strat_a_dup", mis_dates, mis_rets)
    sn_neg = _snap("strat_neg", dates, neg)
    sn_orth = _snap("strat_orth", dates, ortho)
    sn_flat = _snap("strat_flat", dates, [0.0] * 60, trades=0)

    rep = corr_eng.analyze([sn_a, sn_a_dup, sn_neg, sn_orth, sn_flat], dates[-1], lookback_sessions=60)
    assert "strat_flat" in rep.excluded_inactive_strategies
    pairs = {(min(p.strategy_a, p.strategy_b), max(p.strategy_a, p.strategy_b)): p for p in rep.pair_details}

    p_dup = pairs[("strat_a", "strat_a_dup")]
    assert p_dup.overlap_sessions == 45  # Inner-aligned dates strictly!
    assert p_dup.pearson_corr > 0.99

    p_neg = pairs[("strat_a", "strat_neg")]
    assert p_neg.pearson_corr < -0.99

    assert ["strat_a", "strat_a_dup"] in rep.highly_correlated_clusters
    assert rep.effective_num_strategies >= 3.9
    assert rep.diversification_ratio is not None and rep.diversification_ratio > 1.0


def test_all_nine_allocation_methods_constraints_and_fallback_provenance():
    cfg = StrategyIntelligenceConfig()
    cfg.constraints.max_strategy_weight = 0.45
    cfg.constraints.min_cash_reserve_pct = 5.0
    alloc = StrategyAllocationEngine(config=cfg)

    dates = [f"2026-{(i // 28) + 1:02d}-{(i % 28) + 1:02d}" for i in range(60)]
    r1 = [0.002 if i % 2 == 0 else -0.0005 for i in range(60)]
    r2 = [0.003 if i % 3 == 0 else -0.001 for i in range(60)]
    r3 = [-0.001 if i % 2 == 0 else 0.0025 for i in range(60)]
    r4 = [0.001 if i % 4 == 0 else 0.0002 for i in range(60)]
    ret_df = pd.DataFrame(
        {"trend_following": r1, "momentum": r2, "breakout": r3, "pullback": r4},
        index=dates,
    )
    sids = ["trend_following", "momentum", "breakout", "pullback"]
    reg_perf = {"BULLISH": {"trend_following": 5000.0, "momentum": -2000.0, "breakout": 3000.0, "pullback": 1000.0}}

    for method in AllocationMethodType:
        dec = alloc.compute_allocation(
            method=method,
            decision_date="2026-03-04",
            information_cutoff_date="2026-03-03",
            active_strategy_ids=sids,
            hist_returns_df=ret_df,
            regime="BULLISH",
            regime_perf_map=reg_perf,
            positive_alloc_blocked={"momentum": True},
        )
        assert dec.constraints_satisfied
        assert all(v >= 0.0 for v in dec.weights.values())
        # Respects max_strategy_weight (0.45 * 0.95 = 0.4275 max single weight) & 5% cash floor
        assert sum(dec.weights.values()) <= 0.9505
        assert max(dec.weights.values()) <= 0.45 * 0.95 + 0.01

    # Too few strategies (< min_eligible_strategies=2) triggers documented baseline fallback
    fb_dec = alloc.compute_allocation(
        method=AllocationMethodType.ALLOC_I_COMBINED_ADAPTIVE,
        decision_date="2026-03-04",
        information_cutoff_date="2026-03-03",
        active_strategy_ids=["trend_following"],
        hist_returns_df=ret_df[["trend_following"]],
    )
    assert fb_dec.fallback_used is True
    assert fb_dec.solver_status == "FALLBACK_USED"


def test_regime_intelligence_analyzer():
    cfg = StrategyIntelligenceConfig()
    reg_eng = StrategyRegimeAnalyzer(config=cfg)
    b = StrategyBacktestBundle(
        strategy_id="trend_following",
        start_date="2026-01-01",
        end_date="2026-08-31",
        regime_breakdowns=[
            {"regime": "BULLISH", "total_trades": 20, "win_rate_pct": 55.0, "net_pnl": 12000.0},
            {"regime": "BEARISH", "total_trades": 5, "win_rate_pct": 20.0, "net_pnl": -8000.0},
        ],
    )
    rep = reg_eng.analyze("2026-08-31", {"trend_following": b})
    assert len(rep.performance_by_regime) == 2
    assert "BULLISH" in rep.regime_conditioned_eligibility

