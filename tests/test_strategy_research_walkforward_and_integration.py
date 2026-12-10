"""
Walk-Forward Chronological Isolation, Out-of-Sample Contamination, Robustness,
Research Isolation Proof (zero PS-02/PS-03 mutations), and Fault-Safety Tests for PS-07.
"""

from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List

import pandas as pd
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from backend.backtesting.backtest_config import BacktestConfig
from backend.backtesting.schemas.backtest_schema import (
    BacktestResult,
    BacktestRun,
    BacktestStatus,
)
from backend.backtesting.schemas.execution_schema import ExecutionStatsSummary
from backend.backtesting.schemas.performance_schema import (
    BenchmarkComparison,
    GroupBreakdown,
    PerformanceMetrics,
    ReliabilityReport,
)
from backend.backtesting.schemas.portfolio_schema import BacktestTrade
from backend.database.models import BacktestRunRecord, Base, PaperAccountRecord, Stock
from backend.paper_trading.broker.mock_broker import MockBroker
from backend.paper_trading.storage.paper_trading_storage import PaperTradingStorage
from backend.strategy_research import (
    ExperimentStatus,
    ExperimentType,
    RobustnessClassification,
    StrategyResearchConfig,
    StrategyResearchService,
)
from backend.strategy_research.reporting.research_report import ResearchReportGenerator


class _StubMarketData:
    def __init__(self):
        dates = pd.bdate_range("2022-01-01", "2026-10-31")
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
            symbol = "RELIANCE.NS"
        return [_S()]

    def get_historical_prices(self, symbol, start_date=None, end_date=None):
        df = self.df
        if start_date:
            df = df[df["date"] >= start_date]
        if end_date:
            df = df[df["date"] <= end_date]
        return df

    def get_benchmark_data(self, start_date=None, end_date=None):
        return self.get_historical_prices("RELIANCE.NS", start_date=start_date, end_date=end_date)


class _SpyBacktestService:
    """
    Deterministic lightweight stand-in verifying exact windows, frozen params,
    save=False isolation, slippage cost degradation, and regime attribution.
    """

    def __init__(self):
        self.calls: List[Dict[str, Any]] = []

    def run_backtest(self, config: BacktestConfig, save: bool = True, generate_report: bool = True, **kwargs) -> BacktestResult:
        assert save is False, "PS-07 MUST NOT overwrite or save into PS-02 backtest_runs!"
        self.calls.append({
            "start": config.start_date,
            "end": config.end_date,
            "lookback": config.strategy_config.breakout_lookback if config.strategy_config else 20,
            "slippage_bps": config.slippage_config.fixed_bps,
            "tag": config.backtest_name,
        })

        lb = config.strategy_config.breakout_lookback if config.strategy_config else 20
        bps = config.slippage_config.fixed_bps

        # Make lookback=20 positive at low slippage, lookback!=20 negative, and bps>=20 negative (cost fragile)
        base_edge = 12000.0 if lb == 20 else -4000.0
        slip_drag = bps * 700.0
        net = round(base_edge - slip_drag, 2)
        n_tr = 24
        per_tr = round(net / n_tr, 2)

        trades = [
            BacktestTrade(
                trade_id=f"T_{i}",
                backtest_id=f"BT_SIM_{len(self.calls)}",
                position_id=f"POS_{i}",
                symbol="RELIANCE.NS",
                strategy_id="breakout",
                entry_date=config.start_date,
                exit_date=config.end_date,
                quantity=10,
                entry_price=100.0,
                exit_price=100.0 + (per_tr / 10.0),
                gross_pnl=per_tr + 10.0,
                transaction_cost=10.0,
                slippage_cost=slip_drag / n_tr,
                net_pnl=per_tr,
                return_pct=0.5 if per_tr > 0 else -0.5,
                risk_amount=100.0,
                holding_period=5,
                exit_reason="TARGET" if per_tr > 0 else "STOP",
                entry_regime="BULLISH" if i % 2 == 0 else "SIDEWAYS",
            )
            for i in range(n_tr)
        ]

        return BacktestResult(
            run=BacktestRun(
                backtest_id=f"BT_SIM_{len(self.calls)}",
                backtest_name=config.backtest_name,
                status=BacktestStatus.COMPLETED,
                universe=config.universe,
                historical_universe_methodology="CURRENT_UNIVERSE",
                is_survivorship_bias_free=False,
                start_date=config.start_date,
                end_date=config.end_date,
                initial_capital=1_000_000.0,
                final_equity=1_000_000.0 + net,
                total_return=round((net / 1_000_000.0) * 100.0, 2),
                maximum_drawdown=8.5 if net < 0 else 4.2,
                sharpe_ratio=1.1 if net > 0 else -0.8,
                win_rate=58.0 if net > 0 else 33.0,
                profit_factor=1.5 if net > 0 else 0.7,
                total_trades=n_tr,
                created_at="2026-11-11T19:00:00+05:30",
                configuration_hash=config.compute_hash(),
            ),
            config=config,
            metrics=PerformanceMetrics(
                initial_capital=1_000_000.0,
                final_equity=1_000_000.0 + net,
                gross_pnl=net + 240.0 + slip_drag,
                net_pnl=net,
                total_return_pct=round((net / 1_000_000.0) * 100.0, 2),
                maximum_drawdown_pct=8.5 if net < 0 else 4.2,
                sharpe_ratio=1.1 if net > 0 else -0.8,
                total_trades=n_tr,
                winning_trades=14 if net > 0 else 8,
                losing_trades=10 if net > 0 else 16,
                win_rate_pct=58.33 if net > 0 else 33.33,
                profit_factor=1.5 if net > 0 else 0.7,
                expectancy=per_tr,
                total_transaction_costs=240.0,
                total_slippage_cost=slip_drag,
            ),
            benchmark_comparison=BenchmarkComparison(benchmark_symbol="^NSEI", benchmark_total_return_pct=4.0),
            execution_stats=ExecutionStatsSummary(),
            reliability=ReliabilityReport(total_trades=n_tr, trading_days=120),
            regime_breakdowns=[
                GroupBreakdown(group_key="BULLISH", total_trades=12, winning_trades=8, losing_trades=4, win_rate_pct=66.7, gross_pnl=net / 2, transaction_cost=120.0, net_pnl=net / 2, expectancy=per_tr, average_holding_period=5.0),
                GroupBreakdown(group_key="SIDEWAYS", total_trades=12, winning_trades=6, losing_trades=6, win_rate_pct=50.0, gross_pnl=net / 2, transaction_cost=120.0, net_pnl=net / 2, expectancy=per_tr, average_holding_period=5.0),
            ],
            trades=trades,
        )


@pytest.fixture()
def isolated_wf_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    db_file = tmp_path / "sr_wf_test.db"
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
    import backend.paper_trading.storage.paper_trading_storage as pt_store
    import backend.strategy_research.repositories.research_repository as sr_repo
    import backend.strategy_research.validation.data_integrity as sr_data

    for mod in (db_conn, pt_store, sr_repo, sr_data):
        if hasattr(mod, "get_db_session"):
            monkeypatch.setattr(mod, "get_db_session", _test_get_db_session)
    monkeypatch.setattr(db_conn, "engine", test_engine)
    monkeypatch.setattr(db_conn, "SessionLocal", TestSession)

    with _test_get_db_session() as db:
        db.add(Stock(symbol="RELIANCE.NS", nse_symbol="RELIANCE", company_name="Reliance", sector="Energy"))

    yield tmp_path, _test_get_db_session
    test_engine.dispose()


def test_walk_forward_leak_free_oos_contamination_robustness_and_isolation(isolated_wf_env):
    tmp_path, session_ctx = isolated_wf_env
    pt_storage = PaperTradingStorage(paper_dir=tmp_path / "pt")
    broker = MockBroker(storage=pt_storage)
    pre_acc = broker.create_account("existing_untouched_acc", initial_capital=1_000_000.0)

    spy = _SpyBacktestService()
    rs = StrategyResearchService(
        config=StrategyResearchConfig(),
        backtest_service=spy,
        market_data_service=_StubMarketData(),
        paper_storage=pt_storage,
        report_generator=ResearchReportGenerator(output_dir=tmp_path / "sr_rep"),
    )

    # 1. Walk-Forward with EXPANDING windows & controlled search space (2 candidates -> best lookback=20 frozen on test)
    exp_wf = rs.create_experiment(ExperimentType.WALK_FORWARD, "breakout", "2023-01-01", "2026-06-30", random_seed=42)
    wf = rs.run_walk_forward(
        exp_wf.experiment_id,
        train_months=12,
        validation_months=6,
        test_months=6,
        step_months=6,
        window_mode="EXPANDING",
        candidate_budget=2,
        custom_space={"breakout_lookback": [20, 30]},
    )
    assert wf.folds_count >= 2
    assert wf.completed_folds_count == wf.folds_count
    # Every fold selected lookback=20 strictly from train/validation and froze it on unseen test
    for f in wf.folds:
        assert f.train_end < f.validation_start and f.validation_end < f.test_start
        assert f.selected_params["breakout_lookback"] == 20
        assert f.test_metrics.net_pnl > 0

    # Verify rejected candidate params never ran on TEST windows and each fold's TR/VAL calls stay strictly < test_start
    lb30_test_calls = [c for c in spy.calls if "_TEST" in str(c["tag"]) and c["lookback"] == 30]
    assert len(lb30_test_calls) == 0, "Rejected candidate parameters leaked into test window!"
    for f in wf.folds:
        fold_prefix = f"WF{f.fold_index}_"
        tune_calls = [
            c for c in spy.calls
            if str(c["tag"]).startswith(fold_prefix) and "_TEST" not in str(c["tag"])
        ]
        assert tune_calls, f"Missing train/val calls for fold {f.fold_index}"
        assert all(c["end"] < f.test_start for c in tune_calls), (
            f"Fold {f.fold_index} tuning call leaked into or past test_start {f.test_start}"
        )

    # Insufficient span raises clear ValueError & marks experiment FAILED
    exp_short = rs.create_experiment(ExperimentType.WALK_FORWARD, "breakout", "2025-01-01", "2025-06-01")
    with pytest.raises(ValueError, match="Insufficient span"):
        rs.run_walk_forward(exp_short.experiment_id, train_months=12, validation_months=6, test_months=6)
    assert rs.repository.get_experiment(exp_short.experiment_id).experiment_status == ExperimentStatus.FAILED

    # 2. Out-of-Sample Contamination Detection
    exp_oos = rs.create_experiment(ExperimentType.OUT_OF_SAMPLE, "breakout", "2026-01-01", "2026-06-30")
    oos1, _ = rs.run_out_of_sample(exp_oos.experiment_id, frozen_params={"breakout_lookback": 20})
    assert oos1.is_contaminated is False
    oos2, _ = rs.run_out_of_sample(exp_oos.experiment_id, frozen_params={"breakout_lookback": 20})
    assert oos2.is_contaminated is True
    assert any("CONTAMINATION" in w for w in oos2.warnings)

    # 3. Robustness Cost Stress Detection (slippage >= 20 bps turns net negative -> COST_FRAGILE)
    exp_rob = rs.create_experiment(ExperimentType.ROBUSTNESS, "breakout", "2025-01-01", "2025-12-31")
    rob = rs.run_robustness(exp_rob.experiment_id, center_params={"breakout_lookback": 20})
    assert rob.classification == RobustnessClassification.COST_FRAGILE
    assert rob.survives_high_cost_stress is False

    # 4. Regime analysis & Strategy Comparison
    exp_reg = rs.create_experiment(ExperimentType.REGIME_ANALYSIS, "breakout", "2025-01-01", "2025-12-31")
    reg = rs.run_regime_analysis(exp_reg.experiment_id)
    assert len(reg.breakdown) == 2

    comp = rs.compare_strategies(strategies=["trend_following", "breakout"], start_date="2025-01-01", end_date="2025-12-31")
    assert len(comp) == 2

    # 5. Strict Research Isolation: PS-03 pre-existing account & PS-02 backtest_runs untouched!
    with session_ctx() as db:
        assert db.query(BacktestRunRecord).count() == 0
        acc_row = db.query(PaperAccountRecord).filter_by(account_id=pre_acc.account_id).first()
        assert acc_row.current_cash == 1_000_000.0
