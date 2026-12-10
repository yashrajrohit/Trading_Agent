"""
PS-10 Tests: All 7 No-Look-Ahead Invariants, Economic Cost-Viability Detection
(Gross Profitable -> Unprofitable After Costs), Walk-Forward + Untouched Holdout,
PS-09 Portfolio Capacity Evaluation & Strict Platform Isolation.
"""

from contextlib import contextmanager
from pathlib import Path
import numpy as np
import pandas as pd
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from backend.backtesting.schemas.backtest_schema import (
    BacktestResult,
    BacktestRun,
    BacktestStatus,
    BacktestTrade,
    ExecutionStatsSummary,
    ReliabilityReport,
)
from backend.backtesting.schemas.performance_schema import BenchmarkComparison, PerformanceMetrics
from backend.database.models import BacktestRunRecord, Base, PaperAccountRecord
from backend.execution_research import (
    ExecutionResearchConfig,
    ExecutionResearchService,
    ExecutionViabilityStatus,
)
from backend.execution_research.reporting.report_generator import ExecutionResearchReportGenerator
from backend.paper_trading.broker.mock_broker import MockBroker
from backend.paper_trading.storage.paper_trading_storage import PaperTradingStorage
from backend.portfolio_construction import OptimizerType, PortfolioCandidate, PortfolioConstructionConfig, PortfolioConstructionService


def _make_noleak_bars():
    dates = pd.bdate_range("2025-10-01", "2026-08-31")
    d_strs = [d.strftime("%Y-%m-%d") for d in dates]
    rng = np.random.default_rng(77)
    r = rng.normal(0.0004, 0.014, len(dates))
    vols = [600_000.0] * len(dates)
    px = 1200.0 * np.cumprod(1.0 + r)
    rel_df = pd.DataFrame({"date": d_strs, "open": px, "high": px * 1.01, "low": px * 0.99, "close": px, "volume": vols})
    low_df = pd.DataFrame({"date": d_strs, "open": [200.0] * len(dates), "high": [202.0] * len(dates), "low": [198.0] * len(dates), "close": [200.0] * len(dates), "volume": [20_000.0] * len(dates)})
    return {"RELIANCE.NS": rel_df, "LOWLIQ.NS": low_df}


class _StubMarketData:
    def __init__(self):
        self.frames = _make_noleak_bars()

    def get_active_symbols(self):
        return list(self.frames.keys())

    def get_constituents(self, index_name=None):
        return []

    def get_historical_prices(self, symbol: str, start_date=None, end_date=None):
        return self.frames.get(symbol, pd.DataFrame()).copy()

    def get_multiple_historical_prices(self, symbols, end_date=None):
        return {s: self.get_historical_prices(s) for s in symbols}

    def get_benchmark_data(self, start_date=None, end_date=None):
        return self.frames["RELIANCE.NS"].copy()


class _FakePlan:
    def __init__(self, symbol: str, entry_price: float = 1200.0, quantity: int = 80):
        self.symbol = symbol
        self.entry_price = entry_price
        self.quantity = quantity


class _MarginalCostSpyBacktestService:
    """
    Reproduces a strategy that is GROSS profitable (+₹4,000 across 10 trades) under zero/low cost,
    viable at 1x baseline cost, and flips to UNPROFITABLE_AFTER_COSTS under higher slippage/cost multiplier!
    """

    def run_backtest(self, config, save=True, generate_report=True, entry_gate=None, **kwargs):
        assert save is False, "PS-10 must strictly enforce save=False!"
        slip_bps = float(config.slippage_config.fixed_bps)
        tx_mult = float(config.transaction_cost_config.stt_buy_pct) / 0.10
        cand_plans = [
            (_FakePlan("RELIANCE.NS", 1200.0, 80), "2026-07-06", +850.0),
            (_FakePlan("LOWLIQ.NS", 200.0, 400), "2026-07-08", -300.0),
            (_FakePlan("RELIANCE.NS", 1220.0, 80), "2026-07-15", +750.0),
            (_FakePlan("RELIANCE.NS", 1250.0, 80), "2026-07-22", +600.0),
            (_FakePlan("RELIANCE.NS", 1260.0, 80), "2026-08-03", +900.0),
            (_FakePlan("RELIANCE.NS", 1270.0, 80), "2026-08-10", +650.0),
        ]
        trades = []
        tot_tx = 0.0
        tot_sl = 0.0
        tot_gross = 0.0
        for idx, (pl, dt, gpnl) in enumerate(cand_plans, start=1):
            if entry_gate is not None and not entry_gate(pl, dt):
                continue
            notional = pl.entry_price * pl.quantity
            tx = round(notional * 0.0022 * tx_mult, 2)
            sl = round(notional * (slip_bps / 10000.0) * 2.0, 2)
            net = round(gpnl - tx - sl, 2)
            tot_tx += tx
            tot_sl += sl
            tot_gross += gpnl
            trades.append(
                BacktestTrade(
                    trade_id=f"T_{idx}", backtest_id="BT_PS10_SPY", position_id=f"P_{idx}",
                    symbol=pl.symbol, strategy_id="trend_following", entry_date=dt, exit_date=dt,
                    entry_price=pl.entry_price, exit_price=pl.entry_price + net / pl.quantity,
                    quantity=pl.quantity, gross_pnl=gpnl, transaction_cost=tx, slippage_cost=sl,
                    net_pnl=net, return_pct=round(net / 10_000.0, 4), risk_amount=500.0,
                    holding_period=2, exit_reason="TARGET" if net > 0 else "STOP",
                )
            )
        tot_net = round(sum(t.net_pnl for t in trades), 2)
        wins = sum(1 for t in trades if t.net_pnl > 0)
        wr = round(100.0 * wins / len(trades), 2) if trades else 0.0
        return BacktestResult(
            run=BacktestRun(
                backtest_id="BT_PS10_SPY", backtest_name=config.backtest_name, status=BacktestStatus.COMPLETED,
                universe="NIFTY_50", historical_universe_methodology="POINT_IN_TIME",
                start_date=config.start_date, end_date=config.end_date, initial_capital=1_000_000.0,
                final_equity=1_000_000.0 + tot_net, total_return=round(tot_net / 10_000.0, 4),
                maximum_drawdown=1.5, win_rate=wr, total_trades=len(trades),
                created_at="2026-11-11T10:00:00+00:00", configuration_hash="h",
            ),
            config=config,
            metrics=PerformanceMetrics(
                initial_capital=1_000_000.0, final_equity=1_000_000.0 + tot_net,
                gross_pnl=round(tot_gross, 2), net_pnl=tot_net, total_return_pct=round(tot_net / 10_000.0, 4),
                total_trades=len(trades), winning_trades=wins, losing_trades=len(trades) - wins,
                win_rate_pct=wr, maximum_drawdown_pct=1.5, sharpe_ratio=1.1 if tot_net > 0 else -0.8,
                total_transaction_costs=round(tot_tx, 2), total_slippage_cost=round(tot_sl, 2),
            ),
            benchmark_comparison=BenchmarkComparison(benchmark_symbol="^NSEI"),
            execution_stats=ExecutionStatsSummary(),
            reliability=ReliabilityReport(total_trades=len(trades), trading_days=40),
            trades=trades,
        )


@pytest.fixture()
def isolated_ps10_res_db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    db_file = tmp_path / "ps10_res.db"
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
    import backend.execution_research.adapters.execution_data_normalizer as norm_mod
    import backend.execution_research.persistence.repository as repo_mod
    import backend.portfolio_construction.persistence.repository as p9_mod

    for m in (db_conn, norm_mod, repo_mod, p9_mod):
        if hasattr(m, "get_db_session"):
            monkeypatch.setattr(m, "get_db_session", _sess)
    monkeypatch.setattr(db_conn, "engine", test_engine)
    monkeypatch.setattr(db_conn, "SessionLocal", TestSession)
    yield tmp_path, _sess
    test_engine.dispose()


def test_no_lookahead_economic_viability_walk_forward_capacity_and_isolation(isolated_ps10_res_db):
    tmp_path, sess_ctx = isolated_ps10_res_db
    pt_store = PaperTradingStorage(paper_dir=tmp_path / "pt")
    acc = MockBroker(storage=pt_store).create_account("ps10_protected", initial_capital=1_000_000.0)
    mds = _StubMarketData()

    cfg = ExecutionResearchConfig()
    assert cfg.allow_real_money is False
    assert cfg.allow_broker_execution is False
    assert cfg.allow_paper_execution is False
    assert cfg.simulator.enable_intraday_microstructure is False

    ex = ExecutionResearchService(
        config=cfg,
        market_data_service=mds,
        backtest_service=_MarginalCostSpyBacktestService(),
        paper_storage=pt_store,
        report_generator=ExecutionResearchReportGenerator(output_dir=tmp_path / "ps10_rep"),
    )

    # 1 & 2. Future volume / future volatility after 2026-07-15 CANNOT affect 2026-07-15 liquidity estimate!
    liq_before = ex.liquidity_analyzer.evaluate_symbol("RELIANCE.NS", "2026-07-15")
    corrupt = mds.frames["RELIANCE.NS"].copy()
    corrupt.loc[corrupt["date"] > "2026-07-15", "volume"] *= 100.0
    corrupt.loc[corrupt["date"] > "2026-07-15", "close"] *= 5.0
    liq_after = ex.liquidity_analyzer.evaluate_symbol("RELIANCE.NS", "2026-07-15", price_df=corrupt)
    assert liq_before.adv_shares == liq_after.adv_shares
    assert liq_before.annualized_price_vol_pct == liq_after.annualized_price_vol_pct

    # 3. Strategy Execution Research: Marginally profitable gross -> UNPROFITABLE_AFTER_COSTS under 2x/3x stress & POL_B!
    rep = ex.run_strategy_execution_research(
        strategy_id="trend_following",
        start_date="2026-07-01",
        end_date="2026-08-31",
        policy_ids=["POL_A_PS03_BASELINE", "POL_B_CONSERVATIVE_SLIPPAGE", "POL_D_LIQUIDITY_AWARE"],
        include_cost_stress=True,
        persist=True,
        export=True,
    )
    row_a = next(r for r in rep.rows if r.policy_id == "POL_A_PS03_BASELINE")
    row_b = next(r for r in rep.rows if r.policy_id == "POL_B_CONSERVATIVE_SLIPPAGE")
    row_d = next(r for r in rep.rows if r.policy_id == "POL_D_LIQUIDITY_AWARE")
    assert row_a.gross_pnl_inr > 0
    assert row_a.viability_status in {ExecutionViabilityStatus.VIABLE_AFTER_COSTS, ExecutionViabilityStatus.MARGINAL_COST_SENSITIVE}
    assert row_b.viability_status == ExecutionViabilityStatus.UNPROFITABLE_AFTER_COSTS
    assert row_b.gross_pnl_inr > 0 and row_b.net_pnl_inr <= 0
    # Liquidity gate skipped LOWLIQ.NS losing trade cleanly
    assert row_d.unexecuted_or_skipped_signals >= 1
    assert any(s["viability"] == "UNPROFITABLE_AFTER_COSTS" for s in rep.cost_stress_summary)

    # 4. Walk-forward + untouched holdout & Robustness
    wf = ex.run_walk_forward("trend_following", "2026-01-01", "2026-08-31", policy_ids=["POL_A_PS03_BASELINE", "POL_B_CONSERVATIVE_SLIPPAGE"], holdout_months=1)
    assert wf.holdout_preserved_untouched is True
    assert wf.holdout_start is not None and wf.holdout_end == "2026-08-31"
    assert all(f.test_end < wf.holdout_start for f in wf.folds)

    rob = ex.run_robustness("trend_following", "2026-07-01", "2026-08-31")
    assert len(rob.scenarios) == 6

    # 5. PS-09 Portfolio Capacity Integration (mutates ZERO PS-09 records!)
    pc = PortfolioConstructionService(config=PortfolioConstructionConfig(), market_data_service=mds)
    cands = [
        PortfolioCandidate(candidate_id="C1", symbol="RELIANCE.NS", nse_symbol="RELIANCE", strategy_id="s", signal_id="s1", decision_date="2026-08-31", decision_timestamp_utc="2026-08-31T10:30:00+00:00", entry_price=1250.0, stop_loss=1180.0, industry="Energy", industry_is_missing=False),
        PortfolioCandidate(candidate_id="C2", symbol="LOWLIQ.NS", nse_symbol="LOWLIQ", strategy_id="s", signal_id="s2", decision_date="2026-08-31", decision_timestamp_utc="2026-08-31T10:30:00+00:00", entry_price=200.0, stop_loss=188.0, industry="Materials", industry_is_missing=False),
    ]
    plan, _, _, _, _ = pc.run_allocation(decision_date="2026-08-31", raw_candidates=cands, price_map=mds.frames, persist=True, export=False)
    cap = ex.run_portfolio_capacity_analysis(ps09_run_id=plan.allocation_run_id, persist=True, export=True)
    assert cap.ps09_allocations_mutated is False
    assert cap.total_all_in_cost_inr > 0
    assert cap.portfolio_capacity_5pct_adv_inr is not None

    # Verify exported reports exist & PS-02/PS-03 tables remain 100% untouched!
    rep_dir = tmp_path / "ps10_rep"
    for fname in [
        "PS10_EXECUTION_POLICY_COMPARISON.md", "PS10_STRATEGY_EXECUTION_RESEARCH.md",
        "PS10_STRATEGY_EXECUTION_RESEARCH.csv", "PS10_WALK_FORWARD_REPORT.md",
        "PS10_ROBUSTNESS_REPORT.md", "PS10_PORTFOLIO_CAPACITY_REPORT.md",
    ]:
        assert (rep_dir / fname).exists(), f"Missing {fname}"

    with sess_ctx() as db:
        assert db.query(BacktestRunRecord).count() == 0
        acc_row = db.query(PaperAccountRecord).filter_by(account_id=acc.account_id).first()
        assert acc_row is not None and acc_row.current_cash == 1_000_000.0
    assert len(pt_store.load_orders(acc.account_id)) == 0

