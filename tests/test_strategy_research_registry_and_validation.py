"""
Unit & Integration Tests for PS-07:
- Strategy Research Version Registry (immutability, hashing, comparison, validation)
- Data Manifest & Eligibility Validator (survivorship bias truth check, INELIGIBLE handling)
- Search Space Validation & Seeded Determinism
- Statistical Validation (IID + Circular Block Bootstrap, Wilson CI, negative/zero samples, M-testing)
- Promotion Gate (eligible vs missing evidence vs manual review enforcement) & Paper Trial PS-03/04/05/06 Integration
"""

from contextlib import contextmanager
from datetime import date, datetime
from pathlib import Path

import pandas as pd
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from backend.database.models import (
    BacktestRunRecord,
    Base,
    PaperAccountRecord,
    Stock,
)
from backend.paper_trading.storage.paper_trading_storage import PaperTradingStorage
from backend.strategy.strategy_config import StrategyConfig
from backend.strategy_research import (
    DataEligibilityStatus,
    ExperimentType,
    ForwardDiscrepancyStatus,
    PromotionStatus,
    RobustnessClassification,
    RobustnessResult,
    StatisticalClassification,
    StrategyResearchConfig,
    StrategyResearchService,
    WalkForwardResult,
)
from backend.strategy_research.enums import PaperTrialStatus
from backend.strategy_research.optimization.search_space import (
    generate_candidates,
    validate_candidate_params,
)
from backend.strategy_research.reporting.research_report import ResearchReportGenerator
from backend.strategy_research.schemas import (
    CompactPerformanceSummary,
    OutOfSampleResult,
)


class _StubMarketData:
    def __init__(self, symbols, start_dt="2023-01-01", end_dt="2026-10-31", empty=False):
        self.symbols = symbols
        self.empty = empty
        dates = pd.bdate_range(start_dt, end_dt)
        self.df = pd.DataFrame({
            "date": [d.date() for d in dates],
            "open": [100.0] * len(dates),
            "high": [102.0] * len(dates),
            "low": [99.0] * len(dates),
            "close": [101.0] * len(dates),
            "volume": [100_000] * len(dates),
        })

    def get_constituents(self, index_name=None):
        class _S:
            def __init__(self, s):
                self.symbol = s
        return [_S(s) for s in self.symbols]

    def get_historical_prices(self, symbol, start_date=None, end_date=None):
        if self.empty or symbol not in self.symbols:
            return pd.DataFrame()
        df = self.df
        if start_date:
            df = df[df["date"] >= start_date]
        if end_date:
            df = df[df["date"] <= end_date]
        return df

    def get_benchmark_data(self, start_date=None, end_date=None):
        return self.get_historical_prices(self.symbols[0], start_date=start_date, end_date=end_date) if not self.empty else pd.DataFrame()


@pytest.fixture()
def isolated_sr_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    db_file = tmp_path / "sr_test.db"
    test_engine = create_engine(f"sqlite:///{db_file.as_posix()}", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=test_engine)
    TestSession = sessionmaker(autocommit=False, autoflush=False, bind=test_engine)

    @contextmanager
    def _test_get_db_session():
        sess = TestSession()
        try:
            yield sess
            sess.commit()
        except Exception:
            sess.rollback()
            raise
        finally:
            sess.close()

    import backend.database.connection as db_conn
    import backend.market_feed.storage.forward_data_recorder as mf_rec
    import backend.paper_trading.storage.paper_trading_storage as pt_store
    import backend.portfolio_monitoring.repositories.monitoring_repository as pm_repo
    import backend.portfolio_monitoring.services.portfolio_state_service as pm_state
    import backend.strategy_research.repositories.research_repository as sr_repo
    import backend.strategy_research.validation.data_integrity as sr_data
    import backend.trade_journal.repositories.journal_repository as tj_repo
    import backend.trade_journal.services.source_loader as tj_loader

    for mod in (db_conn, pt_store, mf_rec, pm_repo, pm_state, tj_repo, tj_loader, sr_repo, sr_data):
        if hasattr(mod, "get_db_session"):
            monkeypatch.setattr(mod, "get_db_session", _test_get_db_session)
    monkeypatch.setattr(db_conn, "engine", test_engine)
    monkeypatch.setattr(db_conn, "SessionLocal", TestSession)

    with _test_get_db_session() as db:
        db.add(Stock(symbol="RELIANCE.NS", nse_symbol="RELIANCE", company_name="Reliance", sector="Energy"))

    yield tmp_path, _test_get_db_session
    test_engine.dispose()


def test_strategy_registry_immutability_and_comparison(isolated_sr_env):
    tmp_path, _ = isolated_sr_env
    mds = _StubMarketData(["RELIANCE.NS"])
    rs = StrategyResearchService(
        market_data_service=mds,
        paper_storage=PaperTradingStorage(paper_dir=tmp_path / "pt"),
        report_generator=ResearchReportGenerator(output_dir=tmp_path / "sr_rep"),
    )

    v1 = rs.register_strategy("trend_following", notes="baseline v1")
    v1_dup = rs.register_strategy("trend_following", notes="should return existing immutable")
    assert v1.version_id == v1_dup.version_id

    alt_cfg = StrategyConfig(enabled_strategies=["trend_following"], trend_stop_atr_mult=2.2)
    v2 = rs.registry_service.register_version("trend_following", strategy_config=alt_cfg, notes="wider stop")
    assert v2.version_id != v1.version_id
    cmp = rs.registry_service.compare_versions(v1, v2)
    assert cmp["same_config_hash"] is False
    assert "trend_stop_atr_mult" in cmp["param_diffs"]

    with pytest.raises(ValueError):
        rs.register_strategy("non_existent_strategy")


def test_data_manifest_survivorship_and_ineligible_dataset(isolated_sr_env):
    tmp_path, _ = isolated_sr_env

    # 1. No PIT membership -> must be ELIGIBLE_WITH_LIMITATIONS & is_survivorship_bias_free = False
    rs_ok = StrategyResearchService(
        market_data_service=_StubMarketData(["RELIANCE.NS"]),
        report_generator=ResearchReportGenerator(output_dir=tmp_path / "sr_rep"),
    )
    exp_lim = rs_ok.create_experiment(ExperimentType.BASELINE, "trend_following", "2024-01-01", "2025-12-31")
    assert exp_lim.eligibility_status == DataEligibilityStatus.ELIGIBLE_WITH_LIMITATIONS
    assert exp_lim.is_survivorship_bias_free is False
    assert exp_lim.manifest.universe_method == "CURRENT_UNIVERSE_FALLBACK"

    # 2. Explicit PIT records covering start_date -> is_survivorship_bias_free = True
    exp_pit = rs_ok.create_experiment(
        ExperimentType.BASELINE,
        "trend_following",
        "2024-01-01",
        "2025-12-31",
        point_in_time_records=[{"symbol": "RELIANCE.NS", "joined_date": "2020-01-01", "left_date": None, "is_active": True}],
    )
    assert exp_pit.is_survivorship_bias_free is True
    assert exp_pit.manifest.universe_method == "POINT_IN_TIME"

    # 3. Empty OHLCV -> INELIGIBLE -> blocks execution cleanly!
    rs_bad = StrategyResearchService(market_data_service=_StubMarketData(["RELIANCE.NS"], empty=True))
    exp_bad = rs_bad.create_experiment(ExperimentType.BASELINE, "trend_following", "2024-01-01", "2025-12-31")
    assert exp_bad.eligibility_status == DataEligibilityStatus.INELIGIBLE
    with pytest.raises(ValueError, match="rejected"):
        rs_bad.exp_service.ensure_eligible(exp_bad)


def test_search_validation_statistical_bootstrap_promotion_and_paper_trial(isolated_sr_env):
    tmp_path, _ = isolated_sr_env
    mds = _StubMarketData(["RELIANCE.NS"])
    pt_storage = PaperTradingStorage(paper_dir=tmp_path / "pt")
    rs = StrategyResearchService(
        config=StrategyResearchConfig(),
        market_data_service=mds,
        paper_storage=pt_storage,
        report_generator=ResearchReportGenerator(output_dir=tmp_path / "sr_rep"),
    )

    # Search space validation & deterministic candidate generation
    c1 = generate_candidates("breakout", method="random", budget=5, seed=99)
    c2 = generate_candidates("breakout", method="random", budget=5, seed=99)
    assert c1 == c2 and len(c1) == 5
    ok_bad, err_bad, _ = validate_candidate_params("trend_following", {"trend_rsi_min": 80.0, "trend_rsi_max": 50.0})
    assert not ok_bad and "trend_rsi_min" in err_bad

    # Statistical validation: negative expectancy vs zero trades vs positive OOS + deterministic bootstrap
    st_empty = rs.stat_service.validate_trade_pnls("E0", "R0", "trend_following", [], persist=False)
    assert st_empty.classification == StatisticalClassification.INSUFFICIENT_SAMPLE

    st_neg = rs.stat_service.validate_trade_pnls("E0", "R0", "trend_following", [-200.0] * 40 + [100.0] * 10, persist=False)
    assert st_neg.classification == StatisticalClassification.NEGATIVE_EXPECTANCY

    pos_pnls = [500.0, 400.0, -150.0, 600.0, 350.0, -100.0] * 7  # 42 trades, strong positive expectancy
    st_pos1 = rs.stat_service.validate_trade_pnls("E1", "R1", "trend_following", pos_pnls, candidates_tested=8, is_out_of_sample=True, seed=42, persist=False)
    st_pos2 = rs.stat_service.validate_trade_pnls("E1", "R1", "trend_following", pos_pnls, candidates_tested=8, is_out_of_sample=True, seed=42, persist=False)
    assert st_pos1.ci_lower_mean_pnl_inr == st_pos2.ci_lower_mean_pnl_inr
    assert st_pos1.block_ci_lower_mean_pnl_inr == st_pos2.block_ci_lower_mean_pnl_inr
    assert st_pos1.classification == StatisticalClassification.OOS_EVIDENCE_SUPPORTED
    assert any("Multiple testing" in w for w in st_pos1.warnings)

    # Promotion gate tests
    exp = rs.create_experiment(ExperimentType.OUT_OF_SAMPLE, "trend_following", "2024-01-01", "2025-12-31")
    wf_good = WalkForwardResult(
        experiment_id=exp.experiment_id, run_id="WF1", strategy_id="trend_following",
        window_mode="EXPANDING", folds_count=2, completed_folds_count=2, profitable_folds_count=2,
    )
    oos_good = OutOfSampleResult(
        experiment_id=exp.experiment_id, run_id="OOS1", strategy_id="trend_following",
        strategy_version_id=exp.strategy_version_id, test_start="2025-01-01", test_end="2025-12-31",
        metrics=CompactPerformanceSummary(total_trades=42, net_pnl=10_000.0, total_return_pct=1.0, expectancy_inr=238.0, maximum_drawdown_pct=5.0),
    )
    rob_fragile = RobustnessResult(
        robustness_id="ROB_F", experiment_id=exp.experiment_id, run_id="R_F",
        strategy_id="trend_following", classification=RobustnessClassification.PARAMETER_FRAGILE,
    )
    rob_good = RobustnessResult(
        robustness_id="ROB_G", experiment_id=exp.experiment_id, run_id="R_G",
        strategy_id="trend_following", classification=RobustnessClassification.ROBUSTNESS_SUPPORTED,
    )

    # Fragile candidate rejected
    dec_frag = rs.promotion_service.evaluate_candidate(exp, walk_forward=wf_good, oos=oos_good, robustness=rob_fragile, statistical=st_pos1, persist=False)
    assert dec_frag.status == PromotionStatus.ROBUSTNESS_REVIEW_REQUIRED

    # Eligible candidate -> requires manual sign-off BEFORE paper trial launch!
    dec_elig = rs.promotion_service.evaluate_candidate(exp, walk_forward=wf_good, oos=oos_good, robustness=rob_good, statistical=st_pos1, persist=True)
    assert dec_elig.status == PromotionStatus.PAPER_TRIAL_ELIGIBLE
    assert dec_elig.manual_review_approved is False
    with pytest.raises(ValueError, match="manual review sign-off"):
        rs.launch_paper_trial(dec_elig.promotion_id)

    # Manual review approval -> isolated SIGNAL_ONLY trial launch & full PS-03/04/05/06 check
    rs.promotion_service.review_promotion(dec_elig.promotion_id, approve=True, reviewer="lead_quant")
    trial = rs.launch_paper_trial(dec_elig.promotion_id, execution_mode="SIGNAL_ONLY")
    assert trial.trial_status == PaperTrialStatus.PAPER_TRIAL_INITIALIZED
    assert trial.execution_mode == "SIGNAL_ONLY"

    eval_trial = rs.evaluate_paper_trial(trial.trial_id)
    assert eval_trial.trial_status == PaperTrialStatus.FORWARD_OBSERVATION
    assert eval_trial.forward_discrepancy_status == ForwardDiscrepancyStatus.INSUFFICIENT_FORWARD_SAMPLE
    assert eval_trial.observed_metrics["executed_trades"] == 0

