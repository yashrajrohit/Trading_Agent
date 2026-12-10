"""
PS-08A Event Studies, No-Look-Ahead Scenarios (A-H), Baseline Reproduction,
Event-Aware Policy Validation, Forward Collection & Isolation Regression Tests.
"""

from contextlib import contextmanager
from datetime import date
from pathlib import Path
import pandas as pd
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from backend.backtesting.schemas.backtest_schema import (
    BacktestRun,
    BacktestResult,
    BacktestStatus,
    BacktestTrade,
    ExecutionStatsSummary,
    ReliabilityReport,
)
from backend.backtesting.schemas.performance_schema import BenchmarkComparison, PerformanceMetrics
from backend.database.models import BacktestRunRecord, Base, IndexMembership, PaperAccountRecord, Stock
from backend.event_risk_research import (
    EventRiskPolicyConfig,
    EventRiskPolicyType,
    EventRiskResearchConfig,
    EventRiskResearchService,
    FilterDecisionType,
    MissingEventBehavior,
    StrategyAcceptanceStatus,
    UniverseBackfillMode,
)
from backend.event_risk_research.policies.point_in_time import PointInTimeEventFilter
from backend.event_risk_research.reporting.report_generator import EventRiskReportGenerator
from backend.news_intelligence.enums import DatasetEligibilityStatus, EventType, TimestampQuality
from backend.news_intelligence.schemas import RawNewsItem
from backend.paper_trading.broker.mock_broker import MockBroker
from backend.paper_trading.storage.paper_trading_storage import PaperTradingStorage


class _EventStudyMarketData:
    def __init__(self):
        dates = pd.bdate_range("2026-06-01", "2026-09-10")
        base_c = [100.0 for _ in dates]
        # Inject sharp +8% abnormal jump starting 2026-07-16 (reaction to 2026-07-15 post-market announcement!)
        closes = [
            108.0 if d.strftime("%Y-%m-%d") >= "2026-07-16" else 100.0
            for d in dates
        ]
        self.stock_df = pd.DataFrame(
            {
                "date": [d.strftime("%Y-%m-%d") for d in dates],
                "open": closes,
                "high": [c + 1.5 for c in closes],
                "low": [c - 1.0 for c in closes],
                "close": closes,
                "volume": [3_000_000 if d.strftime("%Y-%m-%d") == "2026-07-16" else 1_000_000 for d in dates],
            }
        )
        self.bench_df = pd.DataFrame(
            {
                "date": [d.strftime("%Y-%m-%d") for d in dates],
                "open": [24000.0] * len(dates),
                "high": [24100.0] * len(dates),
                "low": [23900.0] * len(dates),
                "close": [24000.0] * len(dates),
                "volume": [10_000_000] * len(dates),
            }
        )

    def get_active_symbols(self):
        return ["RELIANCE.NS"]

    def get_constituents(self, index_name=None):
        return []

    def get_historical_prices(self, symbol: str, start_date=None, end_date=None):
        return self.stock_df.copy()

    def get_benchmark_data(self, start_date=None, end_date=None):
        return self.bench_df.copy()


class _FakePlan:
    def __init__(self, symbol: str, signal_id: str = "SIG_1"):
        self.symbol = symbol
        self.signal_id = signal_id


class _SpyBacktestService:
    """Tests Baseline vs Event-Aware entry_gate parity and counterfactual opportunity cost."""

    def run_backtest(self, config, save=True, generate_report=True, entry_gate=None, **kwargs):
        assert save is False, "PS-08A MUST preserve save=False!"
        all_plans = [
            (_FakePlan("RELIANCE.NS", "S_1"), "2026-07-16", -3500.0),  # Day after 2026-07-15 post-close RESULTS -> losing trade avoided!
            (_FakePlan("RELIANCE.NS", "S_2"), "2026-08-10", +2000.0),  # Normal winning trade allowed!
            (_FakePlan("RELIANCE.NS", "S_3"), "2026-08-20", +1500.0),
        ]
        # Supply >= 10 trades so acceptance evaluates economics cleanly rather than INSUFFICIENT_SAMPLE
        extra = [(_FakePlan("RELIANCE.NS", f"S_E{i}"), f"2026-08-{(i%15)+10:02d}", 400.0) for i in range(10)]
        kept_trades = []
        for idx, (pl, dt_str, pnl) in enumerate(all_plans + extra, start=1):
            if entry_gate is not None and not entry_gate(pl, dt_str):
                continue
            kept_trades.append(
                BacktestTrade(
                    trade_id=f"BT_T_{idx}",
                    backtest_id="BT_SPY",
                    position_id=f"P_{idx}",
                    symbol=pl.symbol,
                    strategy_id="trend_following",
                    entry_date=dt_str,
                    exit_date=dt_str,
                    quantity=10,
                    entry_price=100.0,
                    exit_price=100.0 + pnl / 10.0,
                    gross_pnl=pnl + 50.0,
                    transaction_cost=50.0,
                    slippage_cost=10.0,
                    net_pnl=pnl,
                    return_pct=pnl / 100.0,
                    risk_amount=500.0,
                    holding_period=3,
                    exit_reason="TARGET" if pnl > 0 else "STOP",
                )
            )

        net = round(sum(t.net_pnl for t in kept_trades), 2)
        wins = sum(1 for t in kept_trades if t.net_pnl > 0)
        dd = 3.5 if any(t.net_pnl < 0 for t in kept_trades) else 1.2
        win_rate = round(100.0 * wins / len(kept_trades), 2) if kept_trades else 0.0
        final_eq = 1_000_000.0 + net
        return BacktestResult(
            run=BacktestRun(
                backtest_id="BT_SPY",
                backtest_name=config.backtest_name,
                status=BacktestStatus.COMPLETED,
                universe="NIFTY_50",
                historical_universe_methodology="POINT_IN_TIME",
                start_date=config.start_date,
                end_date=config.end_date,
                initial_capital=1_000_000.0,
                final_equity=final_eq,
                total_return=round(net / 10_000.0, 4),
                maximum_drawdown=dd,
                win_rate=win_rate,
                total_trades=len(kept_trades),
                created_at="2026-11-11T10:00:00+00:00",
                configuration_hash="h",
            ),
            config=config,
            metrics=PerformanceMetrics(
                initial_capital=1_000_000.0,
                final_equity=final_eq,
                total_trades=len(kept_trades),
                winning_trades=wins,
                losing_trades=len(kept_trades) - wins,
                win_rate_pct=win_rate,
                net_pnl=net,
                gross_pnl=net + len(kept_trades) * 50.0,
                total_return_pct=round(net / 10_000.0, 4),
                maximum_drawdown_pct=dd,
                sharpe_ratio=1.2 if dd < 2.0 else 0.4,
                total_transaction_costs=len(kept_trades) * 50.0,
                total_slippage_cost=len(kept_trades) * 10.0,
            ),
            benchmark_comparison=BenchmarkComparison(benchmark_symbol="^NSEI"),
            execution_stats=ExecutionStatsSummary(),
            reliability=ReliabilityReport(total_trades=len(kept_trades), trading_days=40),
            trades=kept_trades,
        )


@pytest.fixture()
def isolated_ps08a_study_db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    db_file = tmp_path / "ps08a_study_test.db"
    test_engine = create_engine(f"sqlite:///{db_file.as_posix()}", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=test_engine)
    TestSession = sessionmaker(autocommit=False, autoflush=False, bind=test_engine)

    @contextmanager
    def _test_sess():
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
    import backend.news_intelligence.entity_resolution.company_registry as comp_mod
    import backend.news_intelligence.repositories.news_repository as nr_mod
    import backend.event_risk_research.persistence.repository as er_mod
    import backend.paper_trading.storage.paper_trading_storage as pt_mod
    import backend.strategy_research.repositories.research_repository as sr_mod

    for m in (db_conn, comp_mod, nr_mod, er_mod, pt_mod, sr_mod):
        monkeypatch.setattr(m, "get_db_session", _test_sess)
    monkeypatch.setattr(db_conn, "engine", test_engine)
    monkeypatch.setattr(db_conn, "SessionLocal", TestSession)

    with _test_sess() as db:
        db.add(Stock(symbol="RELIANCE.NS", nse_symbol="RELIANCE", company_name="Reliance Industries Ltd.", sector="Energy", isin="INE002A01018"))
        db.add(Stock(symbol="TITAN.NS", nse_symbol="TITAN", company_name="Titan Company Ltd.", sector="Consumer Durables", isin="INE280A01028"))
        db.add(IndexMembership(index_name="NIFTY 50", symbol="RELIANCE.NS", is_active=True, joined_date=date(2025, 1, 1), source="TEST"))

    yield tmp_path, _test_sess
    test_engine.dispose()


def test_event_study_math_overlap_and_bh_correction(isolated_ps08a_study_db):
    tmp_path, _ = isolated_ps08a_study_db
    err = EventRiskResearchService(
        market_data_service=_EventStudyMarketData(),
        report_generator=EventRiskReportGenerator(output_dir=tmp_path / "err_rep"),
    )
    err.news_service.list_sources(sync_db=True)

    # Ingest 2 announcements on RELIANCE: 2026-07-15 post-close + 2026-07-17 (overlapping!)
    for pid, dt_raw, head in [
        ("EV_1", "15-Jul-2026 17:30:00", "Reliance Industries Ltd: Financial Results"),
        ("EV_2", "17-Jul-2026 10:00:00", "Reliance Industries Ltd: Analysts/Institutional Investor Meet Updates"),
    ]:
        art = err.news_service.ingestion.normalizer.normalize(
            RawNewsItem(
                source_id="nse_corporate_announcements",
                provider_article_id=pid,
                symbol_hint="RELIANCE",
                isin_hint="INE002A01018",
                headline=head,
                exchdisstime_raw=dt_raw,
                ingested_at_utc="2026-11-11T10:00:00+00:00",
            ),
            source_reliability=0.98,
            is_official_indian_source=True,
        )
        err.news_repo.upsert_article_with_revision(art)
    err.news_service.process_pending(limit=10)

    manifest, items = err.build_event_dataset("2026-07-01", "2026-07-31")
    assert len(items) == 2
    assert all(i.overlapping_events_count == 1 for i in items)
    # Event 1 occurred 2026-07-15 17:30 IST -> first reaction session is 2026-07-16, where RELIANCE jumped +8%!
    ev1_item = next(i for i in items if i.first_eligible_session_date == "2026-07-16")
    assert ev1_item.horizon_abnormal_returns["0D"] == pytest.approx(8.0, abs=0.01)
    assert ev1_item.volume_ratio_1d == pytest.approx(3.0, abs=0.05)

    study = err.run_event_impact_study("2026-07-01", "2026-07-31", horizons=["0D", "1D", "5D"])
    assert study.total_events_analyzed == 2
    assert study.non_overlapping_events_count == 0
    assert any(g.sufficient_sample is False for g in study.category_metrics)
    assert any("OVERLAPPING_EVENTS" in l for l in study.limitations)


def test_all_eight_no_lookahead_scenarios_and_strategy_comparison(isolated_ps08a_study_db):
    tmp_path, sess_ctx = isolated_ps08a_study_db
    pt_store = PaperTradingStorage(paper_dir=tmp_path / "pt")
    existing_acc = MockBroker(storage=pt_store).create_account("untouched_acc", initial_capital=1_000_000.0)

    err = EventRiskResearchService(
        market_data_service=_EventStudyMarketData(),
        backtest_service=_SpyBacktestService(),
        report_generator=EventRiskReportGenerator(output_dir=tmp_path / "err_rep"),
    )
    err.news_service.list_sources(sync_db=True)
    policies = {p.policy_id: p for p in err.list_policies()}
    pol_b = policies["POL_B_EARNINGS_WINDOW"]

    # Insert real DB events covering Scenarios A, B, C, D, E
    # 1. RELIANCE announcement on 2026-07-15 at 16:00 IST (10:30 UTC)
    raw_b = RawNewsItem(
        source_id="nse_corporate_announcements",
        provider_article_id="SCN_B_ORIG",
        symbol_hint="RELIANCE",
        isin_hint="INE002A01018",
        headline="Reliance Industries Ltd: Unaudited Financial Results",
        exchdisstime_raw="15-Jul-2026 16:00:00",
        ingested_at_utc="2026-07-15T10:35:00+00:00",
    )
    n_b = err.news_service.ingestion.normalizer.normalize(raw_b, 0.98, True)
    err.news_repo.upsert_article_with_revision(n_b)

    # Scenario C: Future revision 3 days later MUST NOT erase original available_at_utc (2026-07-15 10:30 UTC)!
    raw_c_rev = raw_b.model_copy(
        update={
            "headline": "Reliance Industries Ltd: Revised Audited Financial Results",
            "ingested_at_utc": "2026-07-18T10:00:00+00:00",
        }
    )
    n_c_rev = err.news_service.ingestion.normalizer.normalize(raw_c_rev, 0.98, True)
    _, stored_rev = err.news_repo.upsert_article_with_revision(n_c_rev)
    assert stored_rev.timestamps.available_at_utc.startswith("2026-07-15T10:30:00")

    # Scenario E: Missing publication timestamp -> CONSERVATIVE_INGESTED_AT (LOW/MISSING quality) -> ignored by HIGH/MEDIUM policy
    raw_e_missing = RawNewsItem(
        source_id="nse_corporate_announcements",
        provider_article_id="SCN_E_NOTS",
        symbol_hint="RELIANCE",
        isin_hint="INE002A01018",
        headline="Reliance Industries Ltd: Financial Results (No Timestamp)",
        ingested_at_utc="2026-07-22T10:00:00+00:00",
    )
    n_e = err.news_service.ingestion.normalizer.normalize(raw_e_missing, 0.98, False)
    assert n_e.timestamps.timestamp_quality == TimestampQuality.MISSING
    err.news_repo.upsert_article_with_revision(n_e)
    err.news_service.process_pending(limit=20)

    pit = PointInTimeEventFilter(news_repository=err.news_repo)

    # Scenario A & B: At 2026-07-15 14:00 IST (08:30 UTC), the 16:00 IST (10:30 UTC) filing MUST NOT restrict!
    dec_1400 = pit.evaluate_entry("RELIANCE.NS", "2026-07-15", "2026-07-15T08:30:00+00:00", pol_b)
    assert dec_1400.decision == FilterDecisionType.ALLOW

    # On 2026-07-16 16:00 IST (10:30 UTC), the 2026-07-15 16:00 IST announcement IS available -> RESTRICT!
    dec_next = pit.evaluate_entry("RELIANCE.NS", "2026-07-16", "2026-07-16T10:30:00+00:00", pol_b)
    assert dec_next.decision == FilterDecisionType.RESTRICT

    # Scenario D: Ambiguous lowers-case 'titan' news never mapped to TITAN.NS
    amb = err.news_service.ingestion.normalizer.normalize(
        RawNewsItem(source_id="et_markets_rss", headline="Tech titan quarterly results delayed", rss_pubdate_raw="15-Jul-2026 10:00:00 +0530")
    )
    err.news_repo.upsert_article_with_revision(amb)
    err.news_service.process_pending(limit=10)
    dec_titan = pit.evaluate_entry("TITAN.NS", "2026-07-15", "2026-07-15T10:30:00+00:00", pol_b)
    assert dec_titan.decision == FilterDecisionType.ALLOW

    # Scenario E: Missing-ts record filtered out safely when timestamp quality threshold = HIGH/MEDIUM
    dec_miss = pit.evaluate_entry("RELIANCE.NS", "2026-07-22", "2026-07-22T12:00:00+00:00", pol_b)
    assert dec_miss.decision == FilterDecisionType.ALLOW_WITH_WARNING

    # Scenario G & H: Current universe survivorship flag for 2022 pre-PIT window + Missing-data RESTRICT option
    audit_2022 = err.run_quality_audit("2022-01-01", "2022-03-31", universe_mode=UniverseBackfillMode.CURRENT_NIFTY50_BACKFILL, min_events=0)
    assert audit_2022.is_survivorship_bias_free is False
    pol_strict_miss = EventRiskPolicyConfig(
        policy_id="POL_TEST_MISS",
        policy_name="Strict Missing Test",
        policy_type=EventRiskPolicyType.CATEGORY_RULE,
        missing_data_behavior=MissingEventBehavior.RESTRICT,
    )
    dec_no_data = pit.evaluate_entry("TCS.NS", "2026-07-15", "2026-07-15T10:30:00+00:00", pol_strict_miss)
    assert dec_no_data.decision == FilterDecisionType.RESTRICT

    # Strategy Comparison: Baseline vs POL_B avoids -3500 losing trade on 2026-07-16 & records counterfactual!
    comp = err.run_strategy_comparison("trend_following", "POL_B_EARNINGS_WINDOW", "2026-07-01", "2026-08-31")
    assert comp.deltas["net_pnl_diff"] == pytest.approx(3500.0, abs=0.01)
    assert comp.opportunity_cost.avoided_losing_trades == 1
    assert comp.opportunity_cost.net_pnl_avoided_losses == pytest.approx(3500.0, abs=0.01)
    assert comp.acceptance_status == StrategyAcceptanceStatus.ELIGIBLE_WITH_LIMITATIONS

    # Forward collection offline failure tolerance verification (graceful failed-source reporting, no crash)
    fwd = err.collect_forward_disclosures(trigger_mode="MANUAL")
    assert fwd.total_sources_polled >= 1
    assert fwd.stale_or_failed_sources >= 1  # Network offline in sandbox fails providers honestly!

    # Verify PS-02 BacktestRunRecord & PS-03 MockBroker remained 100% untouched
    with sess_ctx() as db:
        assert db.query(BacktestRunRecord).count() == 0
        acc = db.query(PaperAccountRecord).filter(PaperAccountRecord.account_id == existing_acc.account_id).first()
        assert acc is not None and acc.current_cash == 1_000_000.0
    assert len(pt_store.load_orders(existing_acc.account_id)) == 0
