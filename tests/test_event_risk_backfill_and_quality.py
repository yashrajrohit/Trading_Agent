"""
PS-08A Unit & Integration Tests (Phases 1-2):
- Backfill chronological date-window chunking
- Checkpoint creation, partial interrupt (`stop_after_windows`), resume skipping completed windows
- Idempotent re-runs & revision tracking
- Historical Disclosure Quality Audit: entity, timestamp quality, Asia/Kolkata session alignment
  (PRE_MARKET, DURING_MARKET, POST_MARKET, NON_TRADING_DAY), OHLCV checks & survivorship bias
"""

from contextlib import contextmanager
from datetime import date
from pathlib import Path
import pandas as pd
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from backend.database.models import Base, IndexMembership, Stock
from backend.event_risk_research import (
    BackfillJobStatus,
    CheckpointStatus,
    EventRiskResearchConfig,
    EventRiskResearchService,
    MarketSessionAlignment,
    UniverseBackfillMode,
)
from backend.event_risk_research.backfill.date_windows import generate_date_windows
from backend.event_risk_research.quality.historical_quality import HistoricalDisclosureQualityService
from backend.event_risk_research.reporting.report_generator import EventRiskReportGenerator
from backend.news_intelligence.enums import DatasetEligibilityStatus, IngestionStatus
from backend.news_intelligence.schemas import RawNewsItem


class _StubNSEProvider:
    provider_id = "nse_corporate_announcements"

    def __init__(self):
        self.calls = []
        self._last_success_at = None
        self._last_failure_at = None

    def get_provider_metadata(self):
        from backend.news_intelligence.ingestion.nse_provider import NSEAnnouncementsProvider
        return NSEAnnouncementsProvider().get_provider_metadata()

    def fetch_historical(self, start_date: str, end_date: str, symbol: str = None, limit: int = 200):
        self.calls.append((symbol, start_date, end_date))
        return [
            RawNewsItem(
                source_id="nse_corporate_announcements",
                provider_article_id=f"SEQ_{symbol}_{start_date}",
                symbol_hint=symbol,
                isin_hint="INE002A01018" if symbol == "RELIANCE" else "INE467B01029",
                headline=f"{symbol}: Financial Results for Q2",
                summary_text=f"{symbol} financial results approved.",
                exchdisstime_raw="15-Jul-2026 17:45:00",
                ingested_at_utc="2026-11-11T10:00:00+00:00",
            )
        ]

    def fetch_latest(self, symbol: str = None, limit: int = 50):
        return self.fetch_historical("2026-11-01", "2026-11-11", symbol=symbol, limit=limit)


class _StubMarketData:
    def __init__(self, include_ohlcv: bool = True):
        self.include_ohlcv = include_ohlcv
        dates = pd.bdate_range("2026-06-01", "2026-09-15")
        self.df = pd.DataFrame(
            {
                "date": [d.strftime("%Y-%m-%d") for d in dates],
                "open": [100.0] * len(dates),
                "high": [102.0] * len(dates),
                "low": [98.0] * len(dates),
                "close": [101.0 + i * 0.2 for i in range(len(dates))],
                "volume": [1_000_000] * len(dates),
            }
        )

    def get_active_symbols(self):
        return ["RELIANCE.NS", "TCS.NS"]

    def get_constituents(self, index_name=None):
        return []

    def get_historical_prices(self, symbol: str, start_date=None, end_date=None):
        return self.df.copy() if self.include_ohlcv else pd.DataFrame()

    def get_benchmark_data(self, start_date=None, end_date=None):
        return self.df.copy() if self.include_ohlcv else pd.DataFrame()


@pytest.fixture()
def isolated_ps08a_db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    db_file = tmp_path / "ps08a_bf_test.db"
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

    for m in (db_conn, comp_mod, nr_mod, er_mod):
        monkeypatch.setattr(m, "get_db_session", _test_sess)
    monkeypatch.setattr(db_conn, "engine", test_engine)
    monkeypatch.setattr(db_conn, "SessionLocal", TestSession)

    with _test_sess() as db:
        db.add(Stock(symbol="RELIANCE.NS", nse_symbol="RELIANCE", company_name="Reliance Industries Ltd.", sector="Energy", isin="INE002A01018"))
        db.add(Stock(symbol="TCS.NS", nse_symbol="TCS", company_name="Tata Consultancy Services Ltd.", sector="IT", isin="INE467B01029"))
        db.add(IndexMembership(index_name="NIFTY 50", symbol="RELIANCE.NS", is_active=True, joined_date=date(2025, 1, 1), source="TEST"))
        db.add(IndexMembership(index_name="NIFTY 50", symbol="TCS.NS", is_active=True, joined_date=date(2025, 1, 1), source="TEST"))

    yield tmp_path
    test_engine.dispose()


def test_backfill_window_chunking_pause_resume_and_idempotency(isolated_ps08a_db):
    wins = generate_date_windows("2026-01-01", "2026-07-01", window_days=90)
    assert len(wins) == 3
    assert wins[0][0] == "2026-01-01" and wins[-1][1] == "2026-07-01"

    cfg = EventRiskResearchConfig()
    cfg.backfill.min_delay_seconds = 0.0
    cfg.backfill.window_days = 100

    err = EventRiskResearchService(
        config=cfg,
        market_data_service=_StubMarketData(),
        report_generator=EventRiskReportGenerator(output_dir=isolated_ps08a_db / "err_rep"),
    )
    stub_nse = _StubNSEProvider()
    err.news_service.registry.register(stub_nse)

    # 1. Start multi-symbol backfill interrupted after 1 window (`stop_after_windows=1`)
    job1 = err.run_nse_backfill(
        start_date="2026-07-01",
        end_date="2026-08-31",
        symbols=["RELIANCE", "TCS"],
        universe_mode=UniverseBackfillMode.CURRENT_NIFTY50_BACKFILL,
        stop_after_windows=1,
    )
    assert job1.status == BackfillJobStatus.PAUSED
    assert job1.successful_windows == 1
    assert job1.total_windows == 2
    assert len(stub_nse.calls) == 1
    assert any("survivorship bias" in l.lower() for l in job1.limitations)

    # 2. Resume skips window 1 cleanly and finishes remaining window 2
    job2 = err.resume_nse_backfill(job1.job_id)
    assert job2.status == BackfillJobStatus.COMPLETED
    assert job2.successful_windows == 2
    assert len(stub_nse.calls) == 2
    assert job2.persisted_records == 2

    # 3. Repeat backfill on identical window is 100% idempotent (0 new duplicates created)
    job3 = err.run_nse_backfill(
        start_date="2026-07-01",
        end_date="2026-08-31",
        symbols=["RELIANCE", "TCS"],
    )
    assert job3.status == BackfillJobStatus.COMPLETED
    assert job3.persisted_records == 0
    assert job3.duplicate_records == 2


def test_session_alignment_and_historical_quality_eligibility(isolated_ps08a_db):
    trading_dates = ["2026-07-14", "2026-07-15", "2026-07-16", "2026-07-17", "2026-07-20"]

    # 08:30 IST = 03:00 UTC -> PRE_MARKET same day (2026-07-15)
    a_pre, s_pre = HistoricalDisclosureQualityService.classify_session_alignment("2026-07-15T03:00:00+00:00", trading_dates)
    assert a_pre == MarketSessionAlignment.PRE_MARKET and s_pre == "2026-07-15"

    # 11:30 IST = 06:00 UTC -> DURING_MARKET (2026-07-15, daily bar uncertainty flagged)
    a_mid, s_mid = HistoricalDisclosureQualityService.classify_session_alignment("2026-07-15T06:00:00+00:00", trading_dates)
    assert a_mid == MarketSessionAlignment.DURING_MARKET and s_mid == "2026-07-15"

    # 17:30 IST = 12:00 UTC -> POST_MARKET -> next session 2026-07-16
    a_post, s_post = HistoricalDisclosureQualityService.classify_session_alignment("2026-07-15T12:00:00+00:00", trading_dates)
    assert a_post == MarketSessionAlignment.POST_MARKET and s_post == "2026-07-16"

    # Saturday 2026-07-18 -> NON_TRADING_DAY -> Monday 2026-07-20
    a_wknd, s_wknd = HistoricalDisclosureQualityService.classify_session_alignment("2026-07-18T06:00:00+00:00", trading_dates)
    assert a_wknd == MarketSessionAlignment.NON_TRADING_DAY and s_wknd == "2026-07-20"

    # Quality Audit without OHLCV marks INELIGIBLE cleanly
    err_no_ohlcv = EventRiskResearchService(
        market_data_service=_StubMarketData(include_ohlcv=False),
        report_generator=EventRiskReportGenerator(output_dir=isolated_ps08a_db / "err_rep2"),
    )
    audit_fail = err_no_ohlcv.run_quality_audit("2026-07-01", "2026-08-31", min_events=1)
    assert audit_fail.eligibility_status == DatasetEligibilityStatus.INELIGIBLE
    assert "MISSING_BENCHMARK_OHLCV" in audit_fail.blocking_reasons
