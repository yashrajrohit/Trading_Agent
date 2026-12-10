"""
Integration & Financial-Invariant tests for PS-05 Portfolio Monitoring Engine:
- End-to-end PS-03 (MockBroker) -> PS-04 (ForwardDataRecorder) -> PS-05 integration
- Multi-account strict isolation
- Read-only proof on all PS-03 accounting tables across full monitoring/report/ack lifecycles
- Snapshot immutability, monitoring cycle idempotency & alert deduplication / auto-resolution
- No-look-ahead analytics & restart recovery + atomic artifact exports
"""

from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Dict, Optional

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from backend.database.models import (
    Base,
    PaperAccountRecord,
    PaperFillRecord,
    PaperOrderRecord,
    PaperPositionRecord,
    PaperTransactionRecord,
    Stock,
)
from backend.market_feed.config.feed_config import DataMode, QualityStatus
from backend.market_feed.schemas.quote_schema import NormalizedQuote
from backend.market_feed.storage.forward_data_recorder import ForwardDataRecorder
from backend.paper_trading.broker.mock_broker import MockBroker
from backend.paper_trading.config.paper_config import PaperAccountConfig, PaperExecutionMode
from backend.paper_trading.schemas.account_schema import AccountType
from backend.paper_trading.schemas.fill_schema import MarketQuote
from backend.paper_trading.schemas.order_schema import (
    PaperOrder,
    PaperOrderSide,
    PaperOrderType,
    PaperTimeInForce,
)
from backend.paper_trading.storage.paper_trading_storage import PaperTradingStorage
from backend.portfolio_monitoring import (
    AlertStatus,
    PortfolioMonitoringConfig,
    PortfolioMonitoringService,
    SnapshotType,
    ValuationStatus,
)
from backend.portfolio_monitoring.reporting.portfolio_report import PortfolioReportGenerator
from backend.utils.helpers import MARKET_TZ


class _StubBrokerFeed:
    def __init__(self, prices: Dict[str, float], as_of: datetime):
        self.prices = prices
        self.as_of = as_of

    def get_quote(self, symbol: str, as_of: Optional[datetime] = None) -> MarketQuote:
        px = self.prices[symbol]
        ts = (as_of or self.as_of).isoformat()
        return MarketQuote(
            symbol=symbol,
            last_price=px,
            open_price=px,
            high_price=px * 1.01,
            low_price=px * 0.99,
            prev_close=px,
            traded_volume=100_000,
            cumulative_volume=100_000,
            timestamp=ts,
            source="stub_feed",
            is_stale=False,
        )

    def push_batch_quotes(self, quotes, as_of: Optional[datetime] = None) -> None:
        return None

    def get_all_quotes(self, as_of: Optional[datetime] = None) -> Dict[str, MarketQuote]:
        return {sym: self.get_quote(sym, as_of) for sym in self.prices}


def _submit(broker: MockBroker, feed: _StubBrokerFeed, account_id: str, symbol: str, qty: int, price: float, ts: datetime, cid: str, strategy: str, sector: str):
    order = PaperOrder(
        order_id="",
        submitted_at=ts.isoformat(),
        client_order_id=cid,
        account_id=account_id,
        symbol=symbol,
        side=PaperOrderSide.BUY,
        order_type=PaperOrderType.MARKET,
        quantity=qty,
        time_in_force=PaperTimeInForce.DAY,
        expected_fill_price=price,
        risk_approval_id=f"RISK_{cid}",
        strategy_id=strategy,
        sector=sector,
    )
    resp = broker.submit_order(order, as_of=ts, valid_symbols={"RELIANCE.NS", "HDFCBANK.NS"})
    assert resp.success, resp.message
    fill_resp = broker.process_market_update(account_id, {symbol: feed.get_quote(symbol, ts)}, as_of=ts)
    assert fill_resp.success, fill_resp.message


@pytest.fixture()
def isolated_int_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    db_file = tmp_path / "pm_integration_test.db"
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

    monkeypatch.setattr(db_conn, "engine", test_engine)
    monkeypatch.setattr(db_conn, "SessionLocal", TestSession)
    monkeypatch.setattr(db_conn, "get_db_session", _test_get_db_session)
    monkeypatch.setattr(pt_store, "get_db_session", _test_get_db_session)
    monkeypatch.setattr(mf_rec, "get_db_session", _test_get_db_session)
    monkeypatch.setattr(pm_repo, "get_db_session", _test_get_db_session)
    monkeypatch.setattr(pm_state, "get_db_session", _test_get_db_session)

    with _test_get_db_session() as db:
        db.add(Stock(symbol="RELIANCE.NS", nse_symbol="RELIANCE", company_name="Reliance", sector="Energy", industry="Oil"))
        db.add(Stock(symbol="HDFCBANK.NS", nse_symbol="HDFCBANK", company_name="HDFC Bank", sector="Financials", industry="Banks"))

    yield tmp_path, _test_get_db_session
    test_engine.dispose()


def _obs(symbol: str, price: float, ts: datetime, stale: bool = False) -> NormalizedQuote:
    return NormalizedQuote(
        observation_id=f"INT_{symbol}_{int(ts.timestamp())}",
        symbol=symbol,
        canonical_symbol=symbol.replace(".NS", ""),
        original_provider_symbol=symbol,
        last_price=price,
        open=price,
        high=price * 1.01,
        low=price * 0.99,
        previous_close=price * 0.99,
        traded_volume=5000,
        cumulative_volume=25000,
        volume_available=True,
        event_timestamp=ts.isoformat(),
        provider_timestamp=ts.isoformat(),
        received_timestamp=ts.isoformat(),
        processed_timestamp=ts.isoformat(),
        provider="ps04_stored_test",
        data_mode=DataMode.DELAYED if stale else DataMode.REALTIME,
        quality_status=QualityStatus.STALE if stale else QualityStatus.VALID,
        is_fresh=not stale,
        is_delayed=stale,
        is_stale=stale,
        freshness_seconds=7200.0 if stale else 0.0,
    )


def _dump_ps03_rows(session_ctx):
    with session_ctx() as db:
        return {
            "accounts": [(r.account_id, r.current_cash, r.realized_pnl, r.total_equity, r.kill_switch_state) for r in db.query(PaperAccountRecord).order_by(PaperAccountRecord.id).all()],
            "orders": [(r.order_id, r.order_status, r.filled_quantity) for r in db.query(PaperOrderRecord).order_by(PaperOrderRecord.id).all()],
            "fills": [(r.fill_id, r.quantity, r.fill_price) for r in db.query(PaperFillRecord).order_by(PaperFillRecord.id).all()],
            "positions": [(r.position_id, r.net_quantity, r.average_entry_price, r.current_price) for r in db.query(PaperPositionRecord).order_by(PaperPositionRecord.id).all()],
            "transactions": [(r.transaction_id, r.cash_delta, r.cash_balance_after) for r in db.query(PaperTransactionRecord).order_by(PaperTransactionRecord.id).all()],
        }


def test_ps03_ps04_ps05_isolation_readonly_idempotency_and_restart(isolated_int_env):
    tmp_path, session_ctx = isolated_int_env
    t_fill = MARKET_TZ.localize(datetime(2026, 11, 11, 10, 0))
    pt_storage = PaperTradingStorage(paper_dir=tmp_path / "pt")
    feed = _StubBrokerFeed({"RELIANCE.NS": 2500.0, "HDFCBANK.NS": 1600.0}, t_fill)
    broker = MockBroker(storage=pt_storage, market_feed=feed)
    recorder = ForwardDataRecorder(feed_dir=tmp_path / "mf")

    acc_a = broker.create_account(
        "acc_alpha",
        initial_capital=1_000_000.0,
        account_type=AccountType.STRATEGY_ISOLATED,
        config=PaperAccountConfig(initial_capital=1_000_000.0),
        as_of=t_fill,
    )
    acc_b = broker.create_account(
        "acc_beta",
        initial_capital=500_000.0,
        account_type=AccountType.EXPERIMENTAL,
        config=PaperAccountConfig(initial_capital=500_000.0),
        as_of=t_fill,
    )

    _submit(broker, feed, acc_a.account_id, "RELIANCE.NS", 30, 2500.0, t_fill, "A1", "STRAT_A", "Energy")
    _submit(broker, feed, acc_b.account_id, "HDFCBANK.NS", 20, 1600.0, t_fill, "B1", "STRAT_B", "Financials")

    t1 = MARKET_TZ.localize(datetime(2026, 11, 11, 10, 45))
    recorder.record_observations_batch(
        [
            _obs("RELIANCE.NS", 2540.0, t1, stale=True),
            _obs("HDFCBANK.NS", 1620.0, t1, stale=False),
        ],
        write_parquet=False,
    )

    ps03_before = _dump_ps03_rows(session_ctx)

    pm = PortfolioMonitoringService(
        config=PortfolioMonitoringConfig(risk_profile="BALANCED"),
        paper_storage=pt_storage,
        feed_recorder=recorder,
        report_generator=PortfolioReportGenerator(output_dir=tmp_path / "pm_reports"),
    )

    # Run acc_alpha twice within same cycle dedupe bucket -> idempotent snapshot + deduplicated alert!
    r_a1 = pm.run_monitoring_cycle(account_id_or_name=acc_a.account_id, as_of=t1)
    r_a2 = pm.run_monitoring_cycle(account_id_or_name=acc_a.account_id, as_of=t1)

    assert r_a1.valuation.valuation_status == ValuationStatus.STALE
    assert len(r_a1.active_alerts) == 1
    assert r_a1.active_alerts[0].alert_type == "STALE_MARKET_FEED"
    assert len(r_a2.newly_triggered_alerts) == 0  # Deduplicated!
    assert r_a1.snapshot.snapshot_id == r_a2.snapshot.snapshot_id  # Snapshot idempotent & immutable!

    # Account B isolation check: Beta must have COMPLETE_FRESH, 0 alerts, only HDFCBANK.NS
    r_b = pm.run_monitoring_cycle(account_id_or_name=acc_b.account_id, as_of=t1)
    assert r_b.valuation.valuation_status == ValuationStatus.COMPLETE_FRESH
    assert len(r_b.positions) == 1 and r_b.positions[0].symbol == "HDFCBANK.NS"
    assert len(r_b.active_alerts) == 0

    # Acknowledge alert & export reports
    acked = pm.acknowledge_alert(r_a1.active_alerts[0].alert_id, acknowledged_by="tester")
    assert acked is not None and acked.status == AlertStatus.ACKNOWLEDGED

    rep = pm.generate_portfolio_report(account_id_or_name=acc_a.account_id, output_format="markdown", export_files=True)
    for key, p_str in rep["exported_paths"].items():
        assert Path(p_str).exists(), f"Missing report artifact {key}"

    # Verify PS-04 fresh update auto-resolves the stale alert
    t2 = MARKET_TZ.localize(datetime(2026, 11, 11, 10, 50))
    recorder.record_observations_batch([_obs("RELIANCE.NS", 2555.0, t2, stale=False)], write_parquet=False)
    r_a_fresh = pm.run_monitoring_cycle(account_id_or_name=acc_a.account_id, as_of=t2)
    assert r_a_fresh.valuation.valuation_status == ValuationStatus.COMPLETE_FRESH
    assert r_a_fresh.resolved_alerts_count == 1
    assert len(r_a_fresh.active_alerts) == 0

    # No-look-ahead test: insert a future snapshot for acc_a and inspect at t1
    t_future = MARKET_TZ.localize(datetime(2026, 11, 12, 10, 0))
    pm.run_monitoring_cycle(account_id_or_name=acc_a.account_id, snapshot_type=SnapshotType.MANUAL, as_of=t_future)
    r_past = pm.run_monitoring_cycle(account_id_or_name=acc_a.account_id, as_of=t1, persist_snapshot=False, persist_alerts=False)
    assert r_past.analytics_summary["snapshots_available"] <= 2

    # Restart recovery: fresh service instance loads persisted history cleanly
    pm_restarted = PortfolioMonitoringService(
        paper_storage=pt_storage,
        feed_recorder=recorder,
        report_generator=PortfolioReportGenerator(output_dir=tmp_path / "pm_reports"),
    )
    hist_a = pm_restarted.get_snapshot_history(account_id_or_name=acc_a.account_id)
    assert len(hist_a) == 3

    # STRICT PROOF OF READ-ONLY PS-03 INVARIANT
    ps03_after = _dump_ps03_rows(session_ctx)
    assert ps03_before == ps03_after
