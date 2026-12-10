"""
PS-09 Tests: All 7 Explicit No-Look-Ahead Scenarios, Research Comparison, Chronological
Walk-Forward with Untouched Holdout, Robustness, Persistence & Production Isolation.
"""

from contextlib import contextmanager
from datetime import date
from pathlib import Path
import numpy as np
import pandas as pd
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from backend.database.models import BacktestRunRecord, Base, IndexMembership, PaperAccountRecord, PaperOrderRecord, Stock
from backend.paper_trading.broker.mock_broker import MockBroker
from backend.paper_trading.storage.paper_trading_storage import PaperTradingStorage
from backend.portfolio_construction import (
    OptimizerType,
    PortfolioConstructionConfig,
    PortfolioConstructionService,
)
from backend.portfolio_construction.ranking.signal_ranker import SignalRanker
from backend.portfolio_construction.reporting.report_generator import PortfolioConstructionReportGenerator
from backend.portfolio_construction.research.portfolio_research_service import PortfolioResearchService
from backend.portfolio_construction.risk.covariance import PortfolioRiskEstimator


def _make_noleak_market():
    rng = np.random.default_rng(123)
    dates = pd.bdate_range("2025-10-01", "2026-08-31")
    d_strs = [d.strftime("%Y-%m-%d") for d in dates]
    syms = ["RELIANCE.NS", "TCS.NS", "HDFCBANK.NS", "INFY.NS", "ICICIBANK.NS"]
    frames = {}
    for idx, s in enumerate(syms):
        r = rng.normal(0.0006, 0.012 + idx * 0.002, len(dates))
        # Inject massive synthetic future jump ONLY after 2026-08-01!
        for j, ds in enumerate(d_strs):
            if ds >= "2026-08-05" and s == "RELIANCE.NS":
                r[j] = 0.08
        px = (1200.0 + idx * 400.0) * np.cumprod(1.0 + r)
        frames[s] = pd.DataFrame({
            "date": d_strs, "open": px, "high": px * 1.01, "low": px * 0.99, "close": px, "volume": [700_000.0] * len(dates),
        })
    bench = pd.DataFrame({
        "date": d_strs, "open": [24000.0] * len(dates), "high": [24200.0] * len(dates),
        "low": [23800.0] * len(dates), "close": [24000.0 + i * 5.0 for i in range(len(dates))], "volume": [0] * len(dates),
    })
    return frames, bench


class _NoLeakMarketStub:
    def __init__(self):
        self.frames, self.bench = _make_noleak_market()

    def get_active_symbols(self):
        return list(self.frames.keys())

    def get_constituents(self, index_name=None):
        return []

    def get_historical_prices(self, symbol: str, start_date=None, end_date=None):
        return self.frames.get(symbol, pd.DataFrame()).copy()

    def get_multiple_historical_prices(self, symbols, end_date=None):
        return {s: self.get_historical_prices(s) for s in symbols}

    def get_benchmark_data(self, start_date=None, end_date=None):
        return self.bench.copy()


@pytest.fixture()
def isolated_ps09_research_db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    db_file = tmp_path / "ps09_res.db"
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
    import backend.portfolio_construction.candidates.candidate_adapter as adp_mod
    import backend.portfolio_construction.persistence.repository as repo_mod

    for m in (db_conn, adp_mod, repo_mod):
        monkeypatch.setattr(m, "get_db_session", _sess)
    monkeypatch.setattr(db_conn, "engine", test_engine)
    monkeypatch.setattr(db_conn, "SessionLocal", TestSession)

    inds = {"RELIANCE.NS": "Energy", "TCS.NS": "IT", "HDFCBANK.NS": "Finance", "INFY.NS": "IT", "ICICIBANK.NS": "Finance"}
    with _sess() as db:
        for sym, ind in inds.items():
            db.add(Stock(symbol=sym, nse_symbol=sym.replace(".NS", ""), company_name=sym, sector=None, industry=ind))
            db.add(IndexMembership(index_name="NIFTY 50", symbol=sym, is_active=True, joined_date=date(2025, 1, 1), source="TEST"))
    yield tmp_path, _sess
    test_engine.dispose()


def test_no_lookahead_seven_invariants_and_research_isolation(isolated_ps09_research_db):
    tmp_path, sess_ctx = isolated_ps09_research_db
    pt_store = PaperTradingStorage(paper_dir=tmp_path / "pt")
    existing_acc = MockBroker(storage=pt_store).create_account("ps09_protected", initial_capital=1_000_000.0)

    mds = _NoLeakMarketStub()
    cfg = PortfolioConstructionConfig()
    # Hard safety invariant checks
    assert cfg.allow_real_money is False
    assert cfg.allow_broker_execution is False
    assert cfg.allow_paper_execution is False

    # 1 & 2. Future price jump (+8% daily after 2026-08-05 on RELIANCE) MUST NOT change covariance or trailing mu on 2026-07-31!
    est = PortfolioRiskEstimator(cfg, market_data_service=mds)
    cov_before = est.estimate_covariance(["RELIANCE.NS", "TCS.NS"], "2026-07-31", price_map=mds.frames)
    mu_before = PortfolioResearchService._trailing_expected_returns(["RELIANCE.NS", "TCS.NS"], "2026-07-31", mds.frames)

    # Corrupt future RELIANCE prices after 2026-08-01 wildly
    corrupted = {k: v.copy() for k, v in mds.frames.items()}
    corrupted["RELIANCE.NS"].loc[corrupted["RELIANCE.NS"]["date"] >= "2026-08-01", "close"] *= 9.5
    cov_after = est.estimate_covariance(["RELIANCE.NS", "TCS.NS"], "2026-07-31", price_map=corrupted)
    mu_after = PortfolioResearchService._trailing_expected_returns(["RELIANCE.NS", "TCS.NS"], "2026-07-31", corrupted)

    assert cov_before.dataset_hash == cov_after.dataset_hash
    assert mu_before == mu_after

    # 3 & 7. Historical candidate builder + ranking strictly ignores future prices >= 2026-08-01!
    pc = PortfolioConstructionService(
        config=cfg,
        market_data_service=mds,
        report_generator=PortfolioConstructionReportGenerator(output_dir=tmp_path / "ps09_rep"),
    )
    cands_clean = PortfolioResearchService._build_point_in_time_candidates(mds.get_active_symbols(), "2026-07-31", mds.frames, pc.adapter)
    cands_corrupt = PortfolioResearchService._build_point_in_time_candidates(mds.get_active_symbols(), "2026-07-31", corrupted, pc.adapter)
    assert [c.recent_momentum_pct for c in cands_clean] == [c.recent_momentum_pct for c in cands_corrupt]
    rk_clean = [r.symbol for r in SignalRanker(cfg).rank_candidates(cands_clean)]
    rk_corrupt = [r.symbol for r in SignalRanker(cfg).rank_candidates(cands_corrupt)]
    assert rk_clean == rk_corrupt

    # 4, 5, 6. Full Allocation Persistence + Research Comparison + Chronological Walk-Forward (Untouched Holdout) + Robustness
    plan, _, _, _, _ = pc.run_allocation(OptimizerType.RISK_PARITY, decision_date="2026-07-31", persist=True, export=True)
    loaded = pc.repository.get_allocation_run(plan.allocation_run_id)
    assert loaded is not None and loaded.allocation_run_id == plan.allocation_run_id

    comp = pc.run_research_comparison("2026-01-01", "2026-07-31", optimizers=[OptimizerType.EQUAL_WEIGHT, OptimizerType.VOLATILITY_ADJUSTED, OptimizerType.RISK_PARITY], persist=True, export=True)
    assert len(comp.method_results) == 3

    wf = pc.run_walk_forward("2026-01-01", "2026-08-31", optimizers=[OptimizerType.EQUAL_WEIGHT, OptimizerType.RISK_PARITY], train_months=2, persist=True, export=True)
    assert wf.holdout_preserved_untouched is True
    assert wf.holdout_start is not None and wf.holdout_end == "2026-08-31"
    assert all(f.test_end < wf.holdout_start for f in wf.folds)

    rob = pc.run_robustness("2026-03-01", "2026-07-31", optimizers=[OptimizerType.EQUAL_WEIGHT, OptimizerType.RISK_PARITY], persist=True, export=True)
    assert len(rob.scenarios) == 8  # 4 scenarios x 2 optimizers

    # Exported report files verification
    rep_dir = tmp_path / "ps09_rep"
    for fname in [
        "PS09_ALLOCATION_REPORT.md", "PS09_CANDIDATE_REPORT.md", "PS09_CORRELATION_REPORT.md",
        "PS09_CORRELATION_MATRIX.csv", "PS09_PORTFOLIO_RISK_REPORT.md", "PS09_RESEARCH_COMPARISON.md",
        "PS09_RESEARCH_COMPARISON.csv", "PS09_WALK_FORWARD_REPORT.md", "PS09_ROBUSTNESS_REPORT.md",
    ]:
        assert (rep_dir / fname).exists(), f"Missing report {fname}"

    # Verify PS-02 BacktestRunRecord & PS-03 PaperAccountRecord strictly untouched!
    with sess_ctx() as db:
        assert db.query(BacktestRunRecord).count() == 0
        acc = db.query(PaperAccountRecord).filter_by(account_id=existing_acc.account_id).first()
        assert acc is not None and acc.current_cash == 1_000_000.0
    assert len(pt_store.load_orders(existing_acc.account_id)) == 0
