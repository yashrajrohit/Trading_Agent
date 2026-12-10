"""
Offline unit tests for PS-03 Risk Engine Integration, Isolated Kill Switch & Recovery,
MarketFeedAdapter Stale Data & Fallback, Reconciliation Discrepancy Detection,
Persistence Rollback Safety, and Restart State Recovery.
"""

from contextlib import contextmanager
from datetime import datetime, timedelta
import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker

import backend.database.connection as db_conn
from backend.database.models import Base, RiskKillSwitchState
from backend.paper_trading.broker.mock_broker import MockBroker
from backend.paper_trading.config.paper_config import PaperAccountConfig, PaperExecutionConfig
from backend.paper_trading.market.market_feed_adapter import MarketFeedAdapter
from backend.paper_trading.market.market_session_manager import MarketSessionManager, SessionPhase
from backend.paper_trading.orchestration.paper_trading_engine import PaperTradingEngine
from backend.paper_trading.risk.paper_risk_adapter import PaperRiskAdapter
from backend.paper_trading.schemas.account_schema import PaperKillSwitchStatus
from backend.paper_trading.schemas.fill_schema import MarketQuote
from backend.paper_trading.schemas.order_schema import (
    PaperOrder,
    PaperOrderSide,
    PaperOrderStatus,
    PaperOrderType,
)
from backend.paper_trading.storage.paper_trading_storage import PaperTradingStorage
from backend.risk.risk_config import RiskConfig
from backend.utils.helpers import MARKET_TZ


@pytest.fixture()
def isolated_paper_db(tmp_path, monkeypatch):
    db_file = tmp_path / "test_paper_risk_rec.db"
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
    monkeypatch.setattr("backend.paper_trading.storage.paper_trading_storage.get_db_session", _tmp_session)
    return tmp_path


def _open_dt(mins: int = 0) -> datetime:
    return MARKET_TZ.localize(datetime(2026, 11, 10, 11, 0, 0)) + timedelta(minutes=mins)


def _fresh_q(sym: str, price: float, dt: datetime) -> MarketQuote:
    return MarketQuote(
        symbol=sym, last_price=price, open_price=price, high_price=price + 5, low_price=price - 5,
        traded_volume=100_000.0, timestamp=dt.isoformat(), source="SYNTH_FEED", is_stale=False,
    )


def test_risk_integration_isolated_kill_switch_persistence_and_recovery(isolated_paper_db):
    storage = PaperTradingStorage(paper_dir=isolated_paper_db)
    feed = MarketFeedAdapter()
    broker = MockBroker(storage=storage, market_feed=feed)
    t0 = _open_dt()
    feed.push_quote(_fresh_q("HDFCBANK.NS", 1600.0, t0), as_of=t0)

    cfg = PaperAccountConfig(
        initial_capital=1_000_000.0,
        risk_config=RiskConfig.from_profile("CONSERVATIVE", starting_paper_capital=1_000_000.0),
    )
    acc_a = broker.create_account("ks_alpha", initial_capital=1_000_000.0, config=cfg, as_of=t0)
    acc_b = broker.create_account("ks_beta", initial_capital=1_000_000.0, config=cfg, as_of=t0)

    # Trip kill switch on Account A only
    risk_a = PaperRiskAdapter(acc_a)
    state = risk_a.evaluate_daily_loss_and_warning(-12_000.0, as_of=t0)  # Conservative limit is 1% = -10k
    assert state.status == PaperKillSwitchStatus.HALTED
    storage.save_account(acc_a)

    # Account A rejects new BUY orders
    r_halted = broker.submit_order(
        PaperOrder(
            order_id="", client_order_id="KS_1", account_id=acc_a.account_id,
            symbol="HDFCBANK.NS", side=PaperOrderSide.BUY, order_type=PaperOrderType.MARKET,
            quantity=10, submitted_at=t0.isoformat(), risk_approval_id="R1",
        ),
        as_of=t0,
    )
    assert not r_halted.success and "KILL_SWITCH_HALTED" in r_halted.message

    # Account B & GLOBAL_PAPER are completely unaffected
    r_ok_b = broker.submit_order(
        PaperOrder(
            order_id="", client_order_id="KS_B1", account_id=acc_b.account_id,
            symbol="HDFCBANK.NS", side=PaperOrderSide.BUY, order_type=PaperOrderType.MARKET,
            quantity=10, submitted_at=t0.isoformat(), risk_approval_id="R2",
        ),
        as_of=t0,
    )
    assert r_ok_b.success

    # Simulate full process restart -> Account A MUST remain HALTED (never auto-reset!)
    broker_restarted = MockBroker(storage=PaperTradingStorage(paper_dir=isolated_paper_db), market_feed=feed)
    acc_a_rec = broker_restarted.get_account(acc_a.account_id)
    assert acc_a_rec.kill_switch_state == PaperKillSwitchStatus.HALTED

    # Explicit operator recovery reactivates Account A cleanly
    PaperRiskAdapter(acc_a_rec).recover_kill_switch("UNIT_TEST_RESET", as_of=t0)
    broker_restarted.storage.save_account(acc_a_rec)
    assert broker_restarted.get_account(acc_a.account_id).kill_switch_state == PaperKillSwitchStatus.ACTIVE


def test_session_manager_phases_and_feed_staleness_and_fallback():
    sess = MarketSessionManager()
    assert sess.get_session_phase(MARKET_TZ.localize(datetime(2026, 11, 14, 12, 0))) == SessionPhase.WEEKEND
    assert sess.get_session_phase(MARKET_TZ.localize(datetime(2026, 11, 10, 9, 5))) == SessionPhase.PRE_MARKET
    assert sess.get_session_phase(MARKET_TZ.localize(datetime(2026, 11, 10, 11, 0))) == SessionPhase.REGULAR_OPEN
    assert sess.get_session_phase(MARKET_TZ.localize(datetime(2026, 11, 10, 16, 0))) == SessionPhase.POST_MARKET

    # Feed rejects malformed quote, detects staleness, and invokes fallback if primary fails
    fallback_called = {"flag": False}

    def _fb(syms):
        fallback_called["flag"] = True
        now_t = MARKET_TZ.localize(datetime(2026, 11, 10, 11, 0))
        return {"RELIANCE.NS": _fresh_q("RELIANCE.NS", 1410.0, now_t)}

    class BrokenMDS:
        def get_active_symbols(self):
            return ["RELIANCE.NS"]
        def get_latest_available_price(self, sym):
            raise RuntimeError("Simulated primary feed failure")

    feed = MarketFeedAdapter(market_data_service=BrokenMDS(), fallback_provider=_fb)
    feed.subscribe_universe(["RELIANCE.NS"])
    assert feed.push_quote(MarketQuote(symbol="RELIANCE.NS", last_price=100.0, high_price=90.0, low_price=95.0, timestamp="2026-11-10T11:00:00+05:30", source="BAD")) is False

    now_dt = MARKET_TZ.localize(datetime(2026, 11, 10, 11, 0))
    res = feed.refresh_from_stored_market_data(as_of=now_dt)
    assert fallback_called["flag"] is True
    assert "RELIANCE.NS" in res and res["RELIANCE.NS"].last_price == 1410.0
    assert feed.check_health(as_of=now_dt).fresh_symbols == 1


def test_reconciliation_restart_recovery_and_persistence_rollback(isolated_paper_db, monkeypatch):
    storage = PaperTradingStorage(paper_dir=isolated_paper_db)
    feed = MarketFeedAdapter()
    broker = MockBroker(storage=storage, market_feed=feed)
    t0 = _open_dt()
    feed.push_quote(_fresh_q("ITC.NS", 500.0, t0), as_of=t0)

    cfg = PaperAccountConfig(
        initial_capital=100_000.0,
        execution_config=PaperExecutionConfig(max_volume_participation_rate=0.5, allow_partial_fills=True),
    )
    acc = broker.create_account("rec_acct", initial_capital=100_000.0, config=cfg, as_of=t0)

    # Submit BUY 20 & execute fill, then submit open SELL LIMIT 10
    o1 = broker.submit_order(
        PaperOrder(
            order_id="", client_order_id="REC_B1", account_id=acc.account_id,
            symbol="ITC.NS", side=PaperOrderSide.BUY, order_type=PaperOrderType.MARKET,
            quantity=20, submitted_at=t0.isoformat(), risk_approval_id="R_REC1",
        ),
        as_of=t0,
    )
    assert o1.success
    broker.process_market_update(acc.account_id, {"ITC.NS": _fresh_q("ITC.NS", 500.0, t0)}, as_of=t0)

    o2 = broker.submit_order(
        PaperOrder(
            order_id="", client_order_id="REC_S1", account_id=acc.account_id,
            symbol="ITC.NS", side=PaperOrderSide.SELL, order_type=PaperOrderType.LIMIT,
            quantity=10, limit_price=550.0, submitted_at=t0.isoformat(),
        ),
        as_of=t0,
    )
    assert o2.success

    # Verify clean reconciliation
    rep = broker.reconcile_account(acc.account_id, as_of=t0)
    assert rep.status == "CLEAN" and rep.critical_count == 0

    # Full Restart Recovery with brand new MockBroker + Storage instance
    broker2 = MockBroker(storage=PaperTradingStorage(paper_dir=isolated_paper_db), market_feed=feed)
    acc2 = broker2.get_account(acc.account_id)
    assert acc2.current_cash == acc.current_cash
    pos2 = broker2.get_positions(acc.account_id)[0]
    assert pos2.net_quantity == 20 and pos2.unreserved_quantity == 10
    assert len(broker2.get_open_orders(acc.account_id)) == 1
    assert broker2.reconcile_account(acc.account_id, as_of=t0).status == "CLEAN"

    # Simulated persistence failure rolls back in-memory fill cleanly & halts risk!
    def _boom(*args, **kwargs):
        raise IOError("Simulated SQLite write error")

    monkeypatch.setattr(broker2.storage, "save_execution_atomically", _boom)
    t1 = _open_dt(5)
    # Trigger SELL LIMIT @ 550 with price 555 -> fails DB write and must roll back position/cash/order!
    cash_before = broker2.get_balance(acc.account_id)["current_cash"]
    fail_resp = broker2.process_market_update(acc.account_id, {"ITC.NS": _fresh_q("ITC.NS", 555.0, t1)}, as_of=t1)
    assert fail_resp.success is False
    assert "ROLLED_BACK" in fail_resp.message
    assert broker2.get_balance(acc.account_id)["current_cash"] == cash_before
    assert broker2.get_positions(acc.account_id)[0].net_quantity == 20
    assert broker2.get_order_status(acc.account_id, o2.order.order_id).order_status == PaperOrderStatus.ACCEPTED

    # Discrepancy detection test: corrupt cash artificially -> reconciler catches CASH_LEDGER_MISMATCH!
    ctx = broker2._get_or_recover_context(acc.account_id)
    ctx.account.current_cash += 5000.0
    bad_rep = broker2.reconcile_account(acc.account_id, as_of=t1)
    assert bad_rep.status == "CRITICAL_MISMATCH"
    assert any(d.code == "CASH_LEDGER_MISMATCH" for d in bad_rep.discrepancies)

