"""
PS-11 Tests: Point-in-Time Strategy Universe, Eligibility Gates, Performance Intelligence
(Rolling Trading Sessions & Cost Sensitivity), and Transparent Ranking Decomposition.
"""

from backend.strategy_intelligence.adapters.platform_adapters import StrategyBacktestBundle
from backend.strategy_intelligence.config import StrategyIntelligenceConfig
from backend.strategy_intelligence.enums import StrategyEligibilityState
from backend.strategy_intelligence.intelligence.ranking_correlation import (
    StrategyCorrelationEngine,
    StrategyRankingEngine,
)
from backend.strategy_intelligence.intelligence.universe_eligibility import StrategyUniverseEligibilityEngine
from backend.strategy_intelligence.performance.performance_analyzer import StrategyPerformanceAnalyzer


def _make_bundle(
    sid: str,
    dates: list[str],
    rets: list[float],
    trades: int = 35,
    gross: float = 25000.0,
    net: float = 15000.0,
    dd: float = 5.0,
) -> StrategyBacktestBundle:
    eq = 1_000_000.0
    equities = []
    for r in rets:
        eq *= 1.0 + r
        equities.append(eq)
    tr_list = [
        {
            "trade_id": f"{sid}_T{i}",
            "symbol": "RELIANCE.NS",
            "entry_date": dates[min(i, len(dates) - 1)],
            "exit_date": dates[min(i, len(dates) - 1)],
            "gross_pnl": gross / max(1, trades),
            "transaction_cost": 100.0,
            "slippage_cost": 50.0,
            "net_pnl": net / max(1, trades),
            "entry_regime": "BULLISH",
            "quantity": 10,
            "entry_price": 1500.0,
        }
        for i in range(trades)
    ]
    return StrategyBacktestBundle(
        strategy_id=sid,
        start_date=dates[0],
        end_date=dates[-1],
        initial_capital=1_000_000.0,
        final_equity=equities[-1] if equities else 1_000_000.0,
        total_trades=trades,
        winning_trades=(trades // 2 if net > 0 else trades // 4),
        losing_trades=(trades - trades // 2 if net > 0 else trades - trades // 4),
        gross_pnl=gross,
        net_pnl=net,
        total_transaction_costs=trades * 100.0,
        total_slippage_cost=trades * 50.0,
        max_drawdown_pct=dd,
        expectancy_inr=round(net / max(1, trades), 2) if trades > 0 else None,
        avg_exposure_pct=40.0 if trades > 0 else 0.0,
        turnover_ratio=1.2 if trades > 0 else 0.0,
        dates=dates,
        daily_returns=rets,
        equities=equities,
        trades=tr_list,
    )


def test_universe_eligibility_point_in_time_and_gates():
    cfg = StrategyIntelligenceConfig()
    engine = StrategyUniverseEligibilityEngine(config=cfg)
    dates = [f"2026-01-{d:02d}" for d in range(1, 31)] + [f"2026-02-{d:02d}" for d in range(1, 21)]
    pos_rets = [0.002 if i % 2 == 0 else -0.0005 for i in range(50)]
    neg_rets = [-0.002 for _ in range(50)]

    # 1. Eligible with PS-07 complete
    e_ok, ev_ok = engine._evaluate_single_strategy(
        sid="alpha_ok",
        meta={"strategy_name": "Alpha", "implementation_version": "1.0.0", "config_hash": "abc", "version_id": "SVER_1"},
        ps07={"statistical_classifications": ["STATISTICALLY_CREDIBLE"], "robustness_classifications": ["ROBUST"], "walk_forward_folds_count": 4},
        bundle=_make_bundle("alpha_ok", dates, pos_rets, trades=40, gross=30000.0, net=20000.0, dd=4.0),
        as_of_date="2026-02-20",
        config=cfg,
    )
    assert e_ok.allocation_eligibility == StrategyEligibilityState.ELIGIBLE_FOR_ALLOCATION_RESEARCH
    assert not ev_ok.positive_allocation_blocked

    # 2. Future unavailable at as_of_date -> UNAVAILABLE (point-in-time check)
    e_fut, ev_fut = engine._evaluate_single_strategy(
        sid="future_strat",
        meta={"strategy_name": "Future"},
        ps07=None,
        bundle=_make_bundle("future_strat", dates, pos_rets),
        as_of_date="2026-02-20",
        config=cfg,
        strategy_registry_overrides={"future_strat": {"available_from_date": "2026-03-01"}},
    )
    assert e_fut.allocation_eligibility == StrategyEligibilityState.UNAVAILABLE
    assert ev_fut.positive_allocation_blocked

    # 3. Negative expectancy -> RESEARCH_ONLY and positive_allocation_blocked = True
    e_neg, ev_neg = engine._evaluate_single_strategy(
        sid="neg_exp",
        meta={"strategy_name": "Neg", "config_hash": "c1", "version_id": "V1"},
        ps07={"statistical_classifications": ["NEGATIVE_EXPECTANCY"], "robustness_classifications": ["ROBUST"], "walk_forward_folds_count": 3},
        bundle=_make_bundle("neg_exp", dates, neg_rets, trades=30, gross=-5000.0, net=-12000.0, dd=8.0),
        as_of_date="2026-02-20",
        config=cfg,
    )
    assert e_neg.allocation_eligibility == StrategyEligibilityState.RESEARCH_ONLY
    assert ev_neg.negative_expectancy_flagged
    assert ev_neg.positive_allocation_blocked

    # 4. Zero-trade inactive strategy -> INACTIVE
    e_zero, ev_zero = engine._evaluate_single_strategy(
        sid="zero_tr",
        meta={"strategy_name": "Zero", "config_hash": "c2", "version_id": "V2"},
        ps07=None,
        bundle=_make_bundle("zero_tr", dates, [0.0] * 50, trades=0, gross=0.0, net=0.0, dd=0.0),
        as_of_date="2026-02-20",
        config=cfg,
    )
    assert e_zero.allocation_eligibility == StrategyEligibilityState.INACTIVE
    assert ev_zero.zero_trade_inactive

    # 5. Insufficient OOS sessions (< 20) -> INSUFFICIENT_EVIDENCE
    e_short, _ = engine._evaluate_single_strategy(
        sid="short_s",
        meta={"strategy_name": "Short", "config_hash": "c3", "version_id": "V3"},
        ps07=None,
        bundle=_make_bundle("short_s", dates[:10], pos_rets[:10], trades=15),
        as_of_date="2026-02-20",
        config=cfg,
    )
    assert e_short.allocation_eligibility == StrategyEligibilityState.INSUFFICIENT_EVIDENCE

    # 6. Drawdown breach -> REJECTED
    e_rej, ev_rej = engine._evaluate_single_strategy(
        sid="bad_dd",
        meta={"strategy_name": "BadDD", "config_hash": "c4", "version_id": "V4"},
        ps07=None,
        bundle=_make_bundle("bad_dd", dates, pos_rets, dd=35.0),
        as_of_date="2026-02-20",
        config=cfg,
    )
    assert e_rej.allocation_eligibility == StrategyEligibilityState.REJECTED
    assert ev_rej.positive_allocation_blocked

    # 7. Manually inactive -> INACTIVE
    e_inact, _ = engine._evaluate_single_strategy(
        sid="manual_off",
        meta={"strategy_name": "ManualOff"},
        ps07=None,
        bundle=_make_bundle("manual_off", dates, pos_rets),
        as_of_date="2026-02-20",
        config=cfg,
        strategy_registry_overrides={"manual_off": {"inactive": True}},
    )
    assert e_inact.allocation_eligibility == StrategyEligibilityState.INACTIVE


def test_performance_rolling_trading_sessions_and_transparent_ranking():
    cfg = StrategyIntelligenceConfig()
    perf = StrategyPerformanceAnalyzer(config=cfg)
    corr_eng = StrategyCorrelationEngine(config=cfg)
    rank_eng = StrategyRankingEngine(config=cfg)

    dates = [f"2026-01-{(i % 28) + 1:02d}" for i in range(65)]
    # Unique sorted ISO strings spanning 65 sessions
    dates = [f"2026-{(i // 28) + 1:02d}-{(i % 28) + 1:02d}" for i in range(65)]
    b_good = _make_bundle("good_s", dates, [0.002 if i % 3 != 0 else -0.001 for i in range(65)], trades=40, gross=40000.0, net=28000.0, dd=4.0)
    b_miss = _make_bundle("miss_ps07", dates, [0.002 if i % 3 != 0 else -0.001 for i in range(65)], trades=12, gross=10000.0, net=4000.0, dd=6.0)
    b_zero = _make_bundle("inactive_s", dates, [0.0] * 65, trades=0, gross=0.0, net=0.0, dd=0.0)

    ps07 = {
        "good_s": {"statistical_classifications": ["STATISTICALLY_CREDIBLE"], "robustness_classifications": ["ROBUST"], "walk_forward_folds_count": 5, "walk_forward_profitable_folds": 4},
        "miss_ps07": {},
        "inactive_s": {},
    }
    rep = perf.analyze_universe({"good_s": b_good, "miss_ps07": b_miss, "inactive_s": b_zero}, ps07_map=ps07)
    sn_good = next(s for s in rep.snapshots if s.strategy_id == "good_s")
    # 65 trading sessions satisfies 20 and 60 session rolling windows, NOT 120 or 252
    rw_map = {w.window_sessions: w.sufficient_sample for w in sn_good.rolling_stats}
    assert rw_map[20] is True
    assert rw_map[60] is True
    assert rw_map[120] is False
    assert rw_map[252] is False

    corr_rep = corr_eng.analyze(rep.snapshots, dates[-1], lookback_sessions=60)
    assert "inactive_s" in corr_rep.excluded_inactive_strategies

    elig_map = {}
    rnk = rank_eng.rank_strategies(dates[-1], rep.snapshots, elig_map, ps07, corr_rep)
    top = rnk.rankings[0]
    miss = next(x for x in rnk.rankings if x.strategy_id == "miss_ps07")
    z = next(x for x in rnk.rankings if x.strategy_id == "inactive_s")

    assert top.strategy_id == "good_s"
    assert top.total_score > miss.total_score > z.total_score == 0.0
    assert any("MISSING_PS07" in w for w in miss.missing_data_warnings)
    # Missing factors contributed 0.0 (never imputed upward)
    miss_stat = next(c for c in miss.components if c.factor == "statistical_confidence")
    assert miss_stat.is_missing and miss_stat.weighted_contribution == 0.0
    assert "NOT represent probability" in top.disclaimer

