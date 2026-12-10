"""
Edge-case, Determinism, Persistence-Failure, Escalation, and Snapshot-Comparison tests for PS-05.
"""

from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from backend.database.models import Base, Stock
from backend.market_feed.config.feed_config import DataMode, QualityStatus
from backend.market_feed.schemas.quote_schema import NormalizedQuote
from backend.paper_trading.broker.mock_broker import MockBroker
from backend.paper_trading.config.paper_config import PaperAccountConfig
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
    AlertSeverity,
    AlertStatus,
    PortfolioMonitoringConfig,
    PortfolioMonitoringService,
    PositionMonitorStatus,
    SnapshotType,
    ValuationStatus,
)
from backend.portfolio_monitoring.services.snapshot_service import SnapshotService
from backend.utils.helpers import MARKET_TZ


class _StubFeed:
    def __init__(self, px: float, ts: datetime):
        self.px = px
        self.ts = ts

    def get_quote(self, symbol: str, as_of=None) -> MarketQuote:
        return MarketQuote(
            symbol=symbol,
            last_price=self.px,
            open_price=self.px,
            high_price=self.px,
            low_price=self.px,
            prev_close=self.px,
            traded_volume=50_000,
            cumulative_volume=50_000,
            timestamp=(as_of or self.ts).isoformat(),
            source="stub",
            is_stale=False,
        )

    def push_batch_quotes(self, quotes, as_of=None):
        return None

    def get_all_quotes(self, as_of=None):
        return {"SBIN.NS": self.get_quote("SBIN.NS", as_of)}


@pytest.fixture()
def isolated_edge_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    db_file = tmp_path / "pm_edge_test.db"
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
        db.add(Stock(symbol="SBIN.NS", nse_symbol="SBIN", company_name="SBI", sector="Financials", industry="Banks"))

    yield tmp_path
    test_engine.dispose()


def _q(sym: str, px: float, ts: datetime, qual: QualityStatus = QualityStatus.VALID) -> NormalizedQuote:
    return NormalizedQuote(
        observation_id=f"E_{sym}_{int(ts.timestamp())}",
        symbol=sym,
        canonical_symbol=sym.replace(".NS", ""),
        original_provider_symbol=sym,
        last_price=px,
        open=px,
        high=px,
        low=px,
        previous_close=px,
        traded_volume=1000,
        cumulative_volume=5000,
        volume_available=True,
        event_timestamp=ts.isoformat(),
        provider_timestamp=ts.isoformat(),
        received_timestamp=ts.isoformat(),
        processed_timestamp=ts.isoformat(),
        provider="edge_test",
        data_mode=DataMode.REALTIME,
        quality_status=qual,
        is_fresh=(qual == QualityStatus.VALID),
        is_delayed=False,
        is_stale=False,
        freshness_seconds=0.0,
    )


def test_invalid_price_determinism_escalation_and_snapshot_comparison(isolated_edge_env):
    tmp_path = isolated_edge_env
    t_fill = MARKET_TZ.localize(datetime(2026, 11, 11, 10, 0))
    storage = PaperTradingStorage(paper_dir=tmp_path / "pt")
    feed = _StubFeed(800.0, t_fill)
    broker = MockBroker(storage=storage, market_feed=feed)
    acc = broker.create_account(
        "pm_edge_acc",
        initial_capital=1_000_000.0,
        account_type=AccountType.EXPERIMENTAL,
        config=PaperAccountConfig(initial_capital=1_000_000.0),
        as_of=t_fill,
    )
    order = PaperOrder(
        order_id="",
        submitted_at=t_fill.isoformat(),
        client_order_id="E1",
        account_id=acc.account_id,
        symbol="SBIN.NS",
        side=PaperOrderSide.BUY,
        order_type=PaperOrderType.MARKET,
        quantity=100,
        time_in_force=PaperTimeInForce.DAY,
        expected_fill_price=800.0,
        risk_approval_id="RISK_E1",
        strategy_id="STRAT_EDGE",
        sector="Financials",
    )
    assert broker.submit_order(order, as_of=t_fill, valid_symbols={"SBIN.NS"}).success
    assert broker.process_market_update(acc.account_id, {"SBIN.NS": feed.get_quote("SBIN.NS", t_fill)}, as_of=t_fill).success

    pm = PortfolioMonitoringService(paper_storage=storage)

    # 1. Invalid quote rejected cleanly (never treated as 0 or valid equity)
    t1 = MARKET_TZ.localize(datetime(2026, 11, 11, 10, 30))
    r_inv = pm.run_monitoring_cycle(
        account_id_or_name=acc.account_id,
        quote_overrides={"SBIN.NS": _q("SBIN.NS", 0.0, t1, qual=QualityStatus.INVALID)},
        as_of=t1,
    )
    assert r_inv.valuation.valuation_status == ValuationStatus.UNAVAILABLE
    assert r_inv.valuation.total_equity is None
    assert r_inv.positions[0].status == PositionMonitorStatus.PRICE_INVALID

    # 2. Determinism check: identical call twice read-only at same as_of yields identical core metrics
    t2 = MARKET_TZ.localize(datetime(2026, 11, 11, 10, 35))
    q_good = {"SBIN.NS": _q("SBIN.NS", 820.0, t2)}
    d1 = pm.run_monitoring_cycle(acc.account_id, quote_overrides=q_good, as_of=t2, persist_snapshot=False, persist_alerts=False)
    d2 = pm.run_monitoring_cycle(acc.account_id, quote_overrides=q_good, as_of=t2, persist_snapshot=False, persist_alerts=False)
    assert d1.valuation.model_dump() == d2.valuation.model_dump()
    assert d1.pnl.model_dump() == d2.pnl.model_dump()
    assert d1.exposure.model_dump() == d2.exposure.model_dump()
    assert d1.concentration.model_dump() == d2.concentration.model_dump()

    # 3. Alert severity escalation (-4.5% WARNING -> acknowledged -> -8.0% CRITICAL resets ACK & escalates!)
    t3 = MARKET_TZ.localize(datetime(2026, 11, 11, 10, 40))
    r_warn = pm.run_monitoring_cycle(acc.account_id, quote_overrides={"SBIN.NS": _q("SBIN.NS", 760.0, t3)}, as_of=t3)
    loss_alerts = [a for a in r_warn.active_alerts if a.alert_type == "POSITION_UNREALIZED_LOSS"]
    assert len(loss_alerts) == 1 and loss_alerts[0].severity == AlertSeverity.WARNING
    pm.acknowledge_alert(loss_alerts[0].alert_id, acknowledged_by="ops")

    t4 = MARKET_TZ.localize(datetime(2026, 11, 11, 10, 45))
    r_crit = pm.run_monitoring_cycle(acc.account_id, quote_overrides={"SBIN.NS": _q("SBIN.NS", 730.0, t4)}, as_of=t4)
    loss_crit = [a for a in r_crit.active_alerts if a.alert_type == "POSITION_UNREALIZED_LOSS"]
    assert len(loss_crit) == 1
    assert loss_crit[0].severity == AlertSeverity.CRITICAL
    assert loss_crit[0].status == AlertStatus.ACTIVE
    assert loss_crit[0].occurrence_count == 2

    # Manual resolve check
    res_alert = pm.resolve_alert(loss_crit[0].alert_id)
    assert res_alert is not None and res_alert.status == AlertStatus.RESOLVED

    # 4. Snapshot delta comparison
    s1 = r_warn.snapshot
    s2 = r_crit.snapshot
    assert s1 is not None and s2 is not None
    cmp = SnapshotService.compare_snapshots(s1, s2)
    assert cmp["equity_change_inr"] == pytest.approx(-3000.0, abs=0.05)


def test_snapshot_persistence_failure_does_not_corrupt_ps03(isolated_edge_env, monkeypatch: pytest.MonkeyPatch):
    tmp_path = isolated_edge_env
    storage = PaperTradingStorage(paper_dir=tmp_path / "pt")
    broker = MockBroker(storage=storage)
    acc = broker.create_account("pm_fail_acc", initial_capital=500_000.0)
    pm = PortfolioMonitoringService(paper_storage=storage)

    def _boom(*args, **kwargs):
        raise RuntimeError("Simulated disk/DB failure on monitoring snapshot")

    monkeypatch.setattr(pm.repository, "save_snapshot", _boom)
    with pytest.raises(RuntimeError, match="Simulated disk/DB failure"):
        pm.run_monitoring_cycle(account_id_or_name=acc.account_id, persist_snapshot=True)

    # PS-03 account stays 100% intact
    acc_after = storage.load_account(acc.account_id)
    assert acc_after is not None
    assert acc_after.current_cash == pytest.approx(500_000.0, abs=0.01)

