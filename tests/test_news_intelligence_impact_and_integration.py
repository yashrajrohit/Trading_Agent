"""
PS-08 Integration, Event Impact, PS-07 Dataset No-Look-Ahead, Review & Paper Safety Tests:
- Market-adjusted post-event abnormal returns & post-15:30 IST close boundary handling
- PS-07 dataset build: strict `available_at <= as_of`, dataset hash determinism, and INELIGIBLE
  classification when requesting unarchived historical media news
- Human review preservation (never overwrites original machine predictions)
- Non-mutation guarantee on PS-02 backtests and PS-03 MockBroker paper accounts
"""

from contextlib import contextmanager
from datetime import date
from pathlib import Path
import pandas as pd
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from backend.database.models import BacktestRunRecord, Base, IndexMembership, PaperAccountRecord, Stock
from backend.news_intelligence import (
    DatasetEligibilityStatus,
    EventType,
    NewsIntelligenceConfig,
    NewsIntelligenceService,
    RawNewsItem,
)
from backend.news_intelligence.reporting.news_report import NewsReportGenerator
from backend.paper_trading.broker.mock_broker import MockBroker
from backend.paper_trading.storage.paper_trading_storage import PaperTradingStorage


class _StubMarketData:
    """Offline synthetic OHLCV + ^NSEI benchmark avoiding any external network I/O."""

    def __init__(self):
        dates = pd.bdate_range("2026-07-01", "2026-08-25")
        closes = [100.0 + i * 0.5 for i in range(len(dates))]
        # Inject sharp +6% reaction on 2026-07-16 (day after a 2026-07-15 post-close event!)
        self.stock_df = pd.DataFrame(
            {
                "date": [d.strftime("%Y-%m-%d") for d in dates],
                "open": closes,
                "high": [c + 1.5 for c in closes],
                "low": [c - 1.5 for c in closes],
                "close": [c + (6.0 if d.strftime("%Y-%m-%d") >= "2026-07-16" else 0.0) for d, c in zip(dates, closes)],
                "volume": [2_500_000 if d.strftime("%Y-%m-%d") == "2026-07-16" else 1_000_000 for d in dates],
            }
        )
        self.bench_df = pd.DataFrame(
            {
                "date": [d.strftime("%Y-%m-%d") for d in dates],
                "open": [24000.0 + i * 10.0 for i in range(len(dates))],
                "high": [24050.0 + i * 10.0 for i in range(len(dates))],
                "low": [23950.0 + i * 10.0 for i in range(len(dates))],
                "close": [24000.0 + i * 10.0 for i in range(len(dates))],
                "volume": [10_000_000 for _ in dates],
            }
        )

    def get_historical_prices(self, symbol: str, start_date=None, end_date=None) -> pd.DataFrame:
        return self.stock_df.copy()

    def get_benchmark_data(self, start_date=None, end_date=None) -> pd.DataFrame:
        return self.bench_df.copy()


@pytest.fixture()
def isolated_ps08_integ_db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    db_file = tmp_path / "ps08_integ_test.db"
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
    import backend.paper_trading.storage.paper_trading_storage as pt_mod

    for m in (db_conn, comp_mod, nr_mod, pt_mod):
        monkeypatch.setattr(m, "get_db_session", _test_sess)
    monkeypatch.setattr(db_conn, "engine", test_engine)
    monkeypatch.setattr(db_conn, "SessionLocal", TestSession)

    with _test_sess() as db:
        db.add(Stock(symbol="RELIANCE.NS", nse_symbol="RELIANCE", company_name="Reliance Industries Ltd.", sector="Energy", isin="INE002A01018"))
        db.add(IndexMembership(index_name="NIFTY 50", symbol="RELIANCE.NS", is_active=True, joined_date=date(2025, 1, 1), source="TEST"))

    yield tmp_path, _test_sess
    test_engine.dispose()


def test_event_impact_no_lookahead_dataset_review_and_account_isolation(isolated_ps08_integ_db):
    tmp_path, sess_ctx = isolated_ps08_integ_db
    pt_store = PaperTradingStorage(paper_dir=tmp_path / "pt")
    broker = MockBroker(storage=pt_store)
    existing_acc = broker.create_account("untouched_paper_acc", initial_capital=1_000_000.0)

    ni = NewsIntelligenceService(
        config=NewsIntelligenceConfig(),
        market_data_service=_StubMarketData(),
        report_generator=NewsReportGenerator(output_dir=tmp_path / "rep"),
    )

    # Ingest two official NSE disclosures for RELIANCE:
    # Event 1: July 15 at 18:00 IST (post-close! 12:30 UTC) -> reacts on July 16!
    r1 = RawNewsItem(
        source_id="nse_corporate_announcements",
        provider_article_id="REL_EV1",
        symbol_hint="RELIANCE",
        isin_hint="INE002A01018",
        headline="Reliance Industries Ltd: Strong Results & Large Order Win",
        summary_text="Reliance bagged order worth Rs 1200 crore with strong growth.",
        exchdisstime_raw="15-Jul-2026 18:00:00",
        ingested_at_utc="2026-07-15T12:31:00+00:00",
    )
    # Event 2: July 25 at 10:00 IST (04:30 UTC) -> future relative to July 15 cutoff!
    r2 = RawNewsItem(
        source_id="nse_corporate_announcements",
        provider_article_id="REL_EV2",
        symbol_hint="RELIANCE",
        isin_hint="INE002A01018",
        headline="Reliance Industries Ltd: Interim Dividend Declared",
        exchdisstime_raw="25-Jul-2026 10:00:00",
        ingested_at_utc="2026-07-25T04:31:00+00:00",
    )
    for r in (r1, r2):
        norm = ni.ingestion.normalizer.normalize(r, source_reliability=0.98, is_official_indian_source=True)
        ni.repository.upsert_article_with_revision(norm)
    events = ni.process_pending(limit=10)
    assert len(events) == 2

    ev1 = next(e for e in events if e.available_at_utc.startswith("2026-07-15"))
    ev2 = next(e for e in events if e.available_at_utc.startswith("2026-07-25"))

    # 1. Event Impact Study: verifies post-close anchor = 2026-07-15, exit 1D = 2026-07-16 (+5% abnormal move!)
    impacts = ni.get_event_impact(ev1.event_id, windows=["1D", "5D"])
    imp_1d = next(i for i in impacts if i.window_label == "1D")
    assert imp_1d.entry_session_date == "2026-07-15"
    assert imp_1d.exit_session_date == "2026-07-16"
    assert imp_1d.abnormal_return_pct is not None and imp_1d.abnormal_return_pct > 4.0
    assert imp_1d.volume_change_ratio is not None and imp_1d.volume_change_ratio > 2.0

    # 2. Strict No-Look-Ahead Strategy Context & Snapshot
    # At 2026-07-15 10:00 UTC (15:30 IST, BEFORE 18:00 IST release): Event 1 MUST NOT be visible!
    ctx_before = ni.get_strategy_context("RELIANCE.NS", "2026-07-15T10:00:00+00:00")
    assert ctx_before.available_events_count == 0

    # At 2026-07-15 13:00 UTC (18:30 IST): Event 1 visible, Event 2 (July 25) MUST remain hidden!
    ctx_after = ni.get_strategy_context("RELIANCE.NS", "2026-07-15T13:00:00+00:00")
    assert ctx_after.available_events_count == 1
    assert ev1.event_id in ctx_after.event_ids
    assert ev2.event_id not in ctx_after.event_ids

    # 3. PS-07 Dataset Generation & Determinism + Honest INELIGIBLE when demanding historical media news
    m1, rows1 = ni.build_research_dataset("2026-07-01", "2026-07-31", require_official_only=True, include_impact_labels=True)
    m2, rows2 = ni.build_research_dataset("2026-07-01", "2026-07-31", require_official_only=True, include_impact_labels=True)
    assert m1.dataset_hash == m2.dataset_hash
    assert len(rows1) == 2
    assert m1.eligibility_status in {DatasetEligibilityStatus.ELIGIBLE, DatasetEligibilityStatus.ELIGIBLE_WITH_LIMITATIONS}

    # Requesting unarchived historical media news MUST mark dataset INELIGIBLE cleanly
    m_media, _ = ni.build_research_dataset("2022-01-01", "2022-12-31", require_official_only=False, require_media_news_history=True)
    assert m_media.eligibility_status == DatasetEligibilityStatus.INELIGIBLE
    assert any("HISTORICAL_MEDIA_UNAVAILABLE" in err for err in m_media.blocking_errors)

    # 4. Human review preserves original machine classification separately
    rev = ni.submit_review(ev1.event_id, reviewer="analyst_1", review_target="EVENT_TYPE", corrected_payload={"event_type": EventType.CONTRACT_WIN.value}, notes="Confirmed contract scope")
    assert rev["original_machine_output"]["event_type"] == ev1.event_type.value
    assert rev["corrected_payload"]["event_type"] == EventType.CONTRACT_WIN.value

    # 5. Pre-existing PS-02 / PS-03 state remains 100% untouched
    with sess_ctx() as db:
        assert db.query(BacktestRunRecord).count() == 0
        acc = db.query(PaperAccountRecord).filter(PaperAccountRecord.account_id == existing_acc.account_id).first()
        assert acc is not None and acc.current_cash == 1_000_000.0
    assert len(pt_store.load_orders(existing_acc.account_id)) == 0
