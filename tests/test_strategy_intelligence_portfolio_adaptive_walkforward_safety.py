"""
PS-11 Tests: Multi-Strategy Portfolio Conflicts & Shared Capital, No-Lookahead Adaptive Replay,
Walk-Forward + Untouched Holdout, Cost-Aware Capital Budgeting, Persistence & Safety Isolation.
"""

from contextlib import contextmanager
from pathlib import Path
import pandas as pd
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from backend.database.models import (
    BacktestRunRecord,
    Base,
    PaperAccountRecord,
    PaperOrderRecord,
    PortfolioConstructionRunRecord,
    StrategyIntelligenceExperimentRecord,
)
from backend.strategy_intelligence.adapters.platform_adapters import StrategyBacktestBundle
from backend.strategy_intelligence.allocation.allocation_engine import StrategyAllocationEngine
from backend.strategy_intelligence.allocation.capital_budgeting import StrategyCapitalBudgetingEngine
from backend.strategy_intelligence.config import StrategyIntelligenceConfig
from backend.strategy_intelligence.enums import (
    AllocationMethodType,
    ResearchConclusionType,
    SignalConflictPolicy,
)
from backend.strategy_intelligence.exceptions import (
    NoLookAheadViolationError,
    SafetyConstraintViolationError,
)
from backend.strategy_intelligence.intelligence.ranking_correlation import StrategyCorrelationEngine
from backend.strategy_intelligence.persistence.repository import StrategyIntelligenceRepository
from backend.strategy_intelligence.portfolio.multi_strategy_portfolio import MultiStrategyPortfolioEngine
from backend.strategy_intelligence.research.validation_runner import StrategyIntelligenceValidationRunner
from backend.strategy_intelligence.schemas import StrategyPerformanceSnapshot
from backend.strategy_intelligence.validators import assert_chronological_cutoff, assert_research_safety


@pytest.fixture()
def isolated_ps11_db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    db_file = tmp_path / "ps11_test.db"
    test_engine = create_engine(f"sqlite:///{db_file.as_posix()}", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=test_engine)
    TestSession = sessionmaker(autocommit=False, autoflush=False, bind=test_engine)

    @contextmanager
    def _sess():
        s = TestSession()
        try:
            yield s
            s.commit()
        except Exception:
            s.rollback()
            raise
        finally:
            s.close()

    import backend.database.connection as db_conn
    import backend.strategy_intelligence.adapters.platform_adapters as ad_mod
    import backend.strategy_intelligence.persistence.repository as rep_mod

    for m in (db_conn, ad_mod, rep_mod):
        if hasattr(m, "get_db_session"):
            monkeypatch.setattr(m, "get_db_session", _sess)
    monkeypatch.setattr(db_conn, "engine", test_engine)
    monkeypatch.setattr(db_conn, "SessionLocal", TestSession)
    yield tmp_path
    test_engine.dispose()


def test_multi_strategy_portfolio_shared_capital_and_conflict_policies():
    cfg = StrategyIntelligenceConfig(initial_capital_inr=1_000_000.0)
    prt_eng = MultiStrategyPortfolioEngine(config=cfg)

    # Overlapping BUY + opposing BUY vs SELL + over-capitalized requests > ₹10L cap
    sigs = {
        "trend_following": [
            {"symbol": "RELIANCE.NS", "side": "BUY", "entry_price": 1500.0, "requested_capital_inr": 400_000.0},
            {"symbol": "TCS.NS", "side": "BUY", "entry_price": 3500.0, "requested_capital_inr": 400_000.0},
        ],
        "momentum": [
            {"symbol": "RELIANCE.NS", "side": "SELL", "entry_price": 1500.0, "requested_capital_inr": 150_000.0},
            {"symbol": "TCS.NS", "side": "BUY", "entry_price": 3500.0, "requested_capital_inr": 350_000.0},
        ],
    }
    weights = {"trend_following": 0.60, "momentum": 0.50}  # Sum 1.10 > 0.95 max deployable -> auto-scaled!

    for pol in SignalConflictPolicy:
        res = prt_eng.build_portfolio_view(
            as_of_date="2026-11-06",
            allocation_method=AllocationMethodType.ALLOC_A_EQUAL_WEIGHT,
            strategy_weights=weights,
            snapshots=[],
            bundles={},
            conflict_policy=pol,
            explicit_signals=sigs,
        )
        assert res.cash_reserve_inr >= 50_000.0 - 1.0  # Strict >= 5% cash reserve (no negative cash!)
        assert res.allocated_capital_inr <= 950_000.0 + 1.0
        assert res.gross_exposure_pct <= 95.05
        assert res.conflicts_detected == 2  # RELIANCE.NS (BUY vs SELL) + TCS.NS (BUY+BUY overlap)


def test_no_lookahead_adaptive_replay_walk_forward_cost_and_persistence(isolated_ps11_db):
    cfg = StrategyIntelligenceConfig(random_seed=42)
    alloc_eng = StrategyAllocationEngine(config=cfg)
    val_runner = StrategyIntelligenceValidationRunner(config=cfg)
    budget_eng = StrategyCapitalBudgetingEngine(config=cfg)
    corr_eng = StrategyCorrelationEngine(config=cfg)
    repo = StrategyIntelligenceRepository()

    dates = [f"2026-{(i // 28) + 1:02d}-{(i % 28) + 1:02d}" for i in range(110)]
    r_tf = [0.002 if i % 3 != 0 else -0.001 for i in range(110)]
    r_mo = [0.0015 if i % 2 == 0 else -0.002 for i in range(110)]
    r_pb = [0.0012 if i % 4 != 0 else -0.0015 for i in range(110)]

    snaps = [
        StrategyPerformanceSnapshot(snapshot_id="S1", strategy_id="trend_following", strategy_version="1.0.0", start_date=dates[0], end_date=dates[-1], trading_sessions=110, total_trades=30, avg_exposure_pct=45.0, daily_dates=dates, daily_returns=r_tf),
        StrategyPerformanceSnapshot(snapshot_id="S2", strategy_id="momentum", strategy_version="1.0.0", start_date=dates[0], end_date=dates[-1], trading_sessions=110, total_trades=35, avg_exposure_pct=50.0, daily_dates=dates, daily_returns=r_mo),
        StrategyPerformanceSnapshot(snapshot_id="S3", strategy_id="pullback", strategy_version="1.0.0", start_date=dates[0], end_date=dates[-1], trading_sessions=110, total_trades=32, avg_exposure_pct=40.0, daily_dates=dates, daily_returns=r_pb),
    ]
    bundles = {
        s.strategy_id: StrategyBacktestBundle(strategy_id=s.strategy_id, start_date=dates[0], end_date=dates[-1], total_trades=s.total_trades, gross_pnl=5000.0, net_pnl=2000.0, total_transaction_costs=2000.0, total_slippage_cost=1000.0, max_drawdown_pct=4.5, dates=dates, daily_returns=s.daily_returns)
        for s in snaps
    }

    # 1. Exact No-Lookahead Test: Mutate returns AFTER cutoff '2026-03-01' -> weights before cutoff MUST remain identical!
    cutoff = dates[50]
    df1 = pd.DataFrame({"trend_following": r_tf, "momentum": r_mo, "pullback": r_pb}, index=dates)
    df2 = df1.copy()
    df2.loc[df2.index > cutoff, "trend_following"] = -0.25  # Severe future crash injected after cutoff!

    dec1 = alloc_eng.compute_allocation(AllocationMethodType.ALLOC_I_COMBINED_ADAPTIVE, dates[51], cutoff, ["trend_following", "momentum", "pullback"], df1)
    dec2 = alloc_eng.compute_allocation(AllocationMethodType.ALLOC_I_COMBINED_ADAPTIVE, dates[51], cutoff, ["trend_following", "momentum", "pullback"], df2)
    assert dec1.weights == dec2.weights

    with pytest.raises(NoLookAheadViolationError):
        assert_chronological_cutoff(dates[52], dates[51], "unit_test")

    # 2. Chronological Adaptive Replay & Cost-Aware & Walk-Forward + Holdout
    adp_rep = alloc_eng.run_adaptive_replay(dates[0], dates[-1], snaps, {}, bundles)
    assert len(adp_rep.rebalance_steps) >= 2
    for st in adp_rep.rebalance_steps:
        assert st.information_cutoff_date < st.step_date

    wf = val_runner.run_walk_forward_and_holdout(dates[0], dates[-1], snaps, {}, bundles, holdout_months=1)
    assert wf.holdout_preserved_untouched is True
    assert wf.holdout_result is not None and wf.holdout_result.is_holdout is True
    assert wf.bootstrap_stats is not None
    assert wf.bootstrap_stats.bootstrap_seed == 42

    cost_rep = val_runner.evaluate_cost_aware_allocation(dates[0], dates[-1], snaps, {}, bundles)
    assert cost_rep.cost_erosion_pct >= 0.0

    corr_rep = corr_eng.analyze(snaps, dates[-1], lookback_sessions=100)
    bud_rep = budget_eng.build_budget(dates[-1], dec1.weights, snaps, bundles, {}, corr_rep)
    assert len(bud_rep.rows) == 3

    # 3. Persistence saves to PS-11 tables cleanly without touching upstream tables
    repo.save_allocation_decision(dec1)
    repo.save_walk_forward_report(wf)
    repo.save_capital_budget(bud_rep)

    import backend.database.connection as db_conn
    with db_conn.get_db_session() as db:
        assert db.query(StrategyIntelligenceExperimentRecord).count() == 1
        assert db.query(BacktestRunRecord).count() == 0
        assert db.query(PaperAccountRecord).count() == 0
        assert db.query(PaperOrderRecord).count() == 0
        assert db.query(PortfolioConstructionRunRecord).count() == 0


def test_safety_constraints_cannot_be_bypassed():
    bad_cfg = StrategyIntelligenceConfig.model_construct(
        operating_mode="LIVE",
        allow_real_money=True,
        allow_broker_execution=True,
        allow_paper_execution=True,
        enable_production_suppression=True,
    )
    with pytest.raises(SafetyConstraintViolationError):
        assert_research_safety(bad_cfg)

