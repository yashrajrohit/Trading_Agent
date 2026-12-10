"""
Offline unit tests for PS-04 FeedCoordinator Polling, Retries/Backoff, Compatible Provider Failover,
ForwardDataRecorder Persistence & Deduplication, Analytics Denominator Policy, and Lifecycle Recovery.
"""

from contextlib import contextmanager
from datetime import datetime
from typing import Dict, List
import pandas as pd
import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker

import backend.database.connection as db_conn
from backend.database.models import Base
from backend.market_feed.analytics.feed_analytics import FeedAnalytics
from backend.market_feed.config.feed_config import BackoffConfig, DataMode, MarketFeedConfig, ProviderConfig
from backend.market_feed.core.feed_coordinator import FeedCoordinator
from backend.market_feed.core.feed_scheduler import FeedLifecycleManager
from backend.market_feed.core.symbol_resolver import SymbolResolver
from backend.market_feed.providers.base_provider import BaseMarketFeedProvider
from backend.market_feed.providers.provider_registry import ProviderRegistry
from backend.market_feed.schemas.quote_schema import ProviderCapabilities, RawProviderQuote
from backend.market_feed.storage.forward_data_recorder import ForwardDataRecorder
from backend.schemas.company_schema import StockSchema
from backend.utils.helpers import MARKET_TZ


@pytest.fixture()
def isolated_feed_db(tmp_path, monkeypatch):
    db_file = tmp_path / "test_feed.db"
    test_engine = create_engine(f"sqlite:///{db_file.as_posix()}", connect_args={"check_same_thread": False})

    @event.listens_for(test_engine, "connect")
    def _fk(dbapi_conn, _):
        cur = dbapi_conn.cursor()
        cur.execute("PRAGMA foreign_keys=ON")
        cur.close()

    Base.metadata.create_all(bind=test_engine)
    TestSession = sessionmaker(autocommit=False, autoflush=False, bind=test_engine)

    @contextmanager
    def _tmp_session():
        sess = TestSession()
        try:
            yield sess
            sess.commit()
        except Exception:
            sess.rollback()
            raise
        finally:
            sess.close()

    monkeypatch.setattr(db_conn, "SessionLocal", TestSession)
    monkeypatch.setattr("backend.market_feed.storage.forward_data_recorder.get_db_session", _tmp_session)
    return tmp_path


class _MockMDS:
    def get_constituents(self, index_name=None):
        return [
            StockSchema(symbol="RELIANCE.NS", nse_symbol="RELIANCE", company_name="Reliance", is_active=True),
            StockSchema(symbol="TCS.NS", nse_symbol="TCS", company_name="TCS", is_active=True),
        ]
    def get_active_symbols(self):
        return ["RELIANCE.NS", "TCS.NS"]


class _ProgrammableProvider(BaseMarketFeedProvider):
    def __init__(self, name: str, mode: DataMode, fail_times: int = 0, quotes_fn=None, backoff=None):
        super().__init__(ProviderConfig(provider_name=name), backoff_config=backoff)
        self._mode = mode
        self.fail_times = fail_times
        self.calls = 0
        self.quotes_fn = quotes_fn

    @property
    def capabilities(self) -> ProviderCapabilities:
        return ProviderCapabilities(provider_name=self.config.provider_name, data_mode=self._mode, supports_delayed_quote=True)

    def connect(self) -> bool:
        self._connected = True
        return True

    def disconnect(self) -> None:
        self._connected = False

    def get_supported_symbols(self) -> List[str]:
        return ["RELIANCE.NS", "TCS.NS"]

    def get_quotes(self, symbols: List[str]) -> Dict[str, RawProviderQuote]:
        self.calls += 1
        if self.calls <= self.fail_times:
            self.record_failure(f"Transient error #{self.calls}")
            raise RuntimeError(f"Transient failure #{self.calls}")
        self.record_success(12.5)
        return self.quotes_fn(symbols) if self.quotes_fn else {}

    def get_ohlcv(self, symbol: str, interval: str = "1d", start=None, end=None) -> pd.DataFrame:
        return pd.DataFrame()


def test_polling_retries_compatible_failover_dedupe_gaps_and_analytics(isolated_feed_db):
    now_dt = MARKET_TZ.localize(datetime(2026, 11, 10, 11, 15, 0))
    sleep_delays = []

    cfg = MarketFeedConfig(
        primary_provider="primary_delayed",
        fallback_providers=["secondary_delayed"],
        backoff=BackoffConfig(max_retries=2, base_delay_seconds=0.5, backoff_factor=2.0, max_jitter_seconds=0.0, circuit_breaker_failure_threshold=2),
    )
    mds = _MockMDS()
    resolver = SymbolResolver(market_data_service=mds)
    reg = ProviderRegistry(config=cfg, market_data_service=mds)

    # Primary always fails (3 calls -> exhausts retries & opens circuit breaker); Secondary returns only RELIANCE.NS (TCS missing -> gap!)
    p_prim = _ProgrammableProvider("primary_delayed", DataMode.DELAYED, fail_times=99, backoff=cfg.backoff)
    p_sec = _ProgrammableProvider(
        "secondary_delayed",
        DataMode.DELAYED,
        fail_times=0,
        quotes_fn=lambda syms: {
            "RELIANCE.NS": RawProviderQuote(
                provider_symbol="RELIANCE.NS", last_price=1405.0, open=1400.0, high=1410.0, low=1395.0,
                traded_volume=20000.0, event_timestamp=now_dt.isoformat(), received_timestamp=now_dt.isoformat(),
                provider="secondary_delayed", data_mode=DataMode.DELAYED,
            )
        },
        backoff=cfg.backoff,
    )
    reg.register(p_prim)
    reg.register(p_sec)

    recorder = ForwardDataRecorder(feed_dir=isolated_feed_db)
    coord = FeedCoordinator(
        config=cfg, registry=reg, symbol_resolver=resolver, recorder=recorder, sleep_fn=sleep_delays.append
    )

    quotes, summary = coord.poll_once(as_of=now_dt)
    assert summary.fallback_used is True and summary.provider == "secondary_delayed"
    assert sleep_delays == [0.5, 1.0]  # Exponential backoff verified!
    assert p_prim.health_check(as_of=now_dt).circuit_state == "OPEN"
    assert summary.expected_count == 2 and summary.received_count == 1 and summary.missing_symbols == ["TCS.NS"]
    assert summary.completion_pct == 50.0

    # Verify DB observation, gap & incident persistence + deduplication
    stored_obs = recorder.load_observations()
    assert len(stored_obs) == 1 and stored_obs[0].symbol == "RELIANCE.NS"
    gaps = recorder.load_gaps()
    assert any(g["symbol"] == "TCS.NS" for g in gaps)

    # Second identical poll -> deduplicated cleanly (observation count stays 1!)
    _, _ = coord.poll_once(as_of=now_dt)
    assert len(recorder.load_observations()) == 1

    # Market-closed poll (Sunday) sets expected_count=0 so availability denominator isn't distorted!
    closed_dt = MARKET_TZ.localize(datetime(2026, 11, 15, 12, 0, 0))
    q_closed, sum_closed = coord.poll_once(allow_when_market_closed=False, as_of=closed_dt)
    assert q_closed == [] and sum_closed.expected_count == 0

    snaps = recorder.load_quality_snapshots()
    avail = FeedAnalytics.analyze_poll_snapshots(snaps)
    assert avail["open_market_polls"] == 2
    assert avail["availability_pct"] == 50.0
    fresh_stats = FeedAnalytics.analyze_freshness(stored_obs)
    assert fresh_stats["count"] == 1 and fresh_stats["median_age_sec"] == 0.0


def test_feed_lifecycle_start_pause_resume_stop_and_restart_recovery(isolated_feed_db):
    now_dt = MARKET_TZ.localize(datetime(2026, 11, 10, 12, 0, 0))
    cfg = MarketFeedConfig(primary_provider="mock_delayed")
    mds = _MockMDS()
    resolver = SymbolResolver(market_data_service=mds)
    reg = ProviderRegistry(config=cfg, market_data_service=mds)
    reg.register(
        _ProgrammableProvider(
            "mock_delayed",
            DataMode.DELAYED,
            quotes_fn=lambda syms: {
                s: RawProviderQuote(
                    provider_symbol=s, last_price=1000.0, traded_volume=5000.0,
                    event_timestamp=now_dt.isoformat(), received_timestamp=now_dt.isoformat(),
                    provider="mock_delayed", data_mode=DataMode.DELAYED,
                )
                for s in syms
            },
        )
    )
    recorder = ForwardDataRecorder(feed_dir=isolated_feed_db)
    coord = FeedCoordinator(config=cfg, registry=reg, symbol_resolver=resolver, recorder=recorder)
    mgr = FeedLifecycleManager(coordinator=coord)

    sess = mgr.start(start_background_scheduler=False, as_of=now_dt)
    assert sess["status"] == "RUNNING"
    tick1 = mgr.run_scheduled_tick(as_of=now_dt)
    assert tick1["status"] == "COMPLETED" and tick1["quotes_count"] == 2

    mgr.pause(as_of=now_dt)
    assert mgr.run_scheduled_tick(as_of=now_dt)["status"] == "SKIPPED_PAUSED"

    mgr.resume(as_of=now_dt)
    assert mgr.run_scheduled_tick(as_of=now_dt)["status"] == "COMPLETED"

    # Simulated restart recovery recovers session metadata cleanly
    mgr_restarted = FeedLifecycleManager(coordinator=FeedCoordinator(config=cfg, registry=reg, symbol_resolver=resolver, recorder=ForwardDataRecorder(feed_dir=isolated_feed_db)))
    rec = mgr_restarted.recover_after_restart()
    assert rec is not None and rec["session_id"] == sess["session_id"] and rec["total_polls"] == 2
    stopped = mgr_restarted.stop(as_of=now_dt)
    assert stopped["status"] == "STOPPED"

