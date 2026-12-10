"""
Offline unit tests for PS-03 Isolated Paper Accounts, Order Validation,
and Order Lifecycle State Machine.
"""

from contextlib import contextmanager
from datetime import datetime
import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker

import backend.database.connection as db_conn
from backend.database.models import Base
from backend.paper_trading.broker.mock_broker import MockBroker
from backend.paper_trading.config.paper_config import PaperAccountConfig
from backend.paper_trading.market.market_feed_adapter import MarketFeedAdapter
from backend.paper_trading.market.market_session_manager import MarketSessionManager
from backend.paper_trading.orders.order_manager import OrderManager, OrderStateTransitionError
from backend.paper_trading.schemas.account_schema import AccountStatus, AccountType
from backend.paper_trading.schemas.fill_schema import MarketQuote
from backend.paper_trading.schemas.order_schema import (
    OrderModificationRequest,
    PaperOrder,
    PaperOrderSide,
    PaperOrderStatus,
    PaperOrderType,
    PaperTimeInForce,
)
from backend.paper_trading.storage.paper_trading_storage import PaperTradingStorage
from backend.utils.helpers import MARKET_TZ


@pytest.fixture()
def isolated_paper_db(tmp_path, monkeypatch):
    """Redirect DB SessionLocal to an isolated temporary SQLite file for each test."""
    db_file = tmp_path / "test_paper_accounts.db"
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


def _open_market_dt() -> datetime:
    # Tuesday 2026-11-10 10:30 IST (regular session open)
    return MARKET_TZ.localize(datetime(2026, 11, 10, 10, 30, 0))


def _fresh_quote(symbol: str = "RELIANCE.NS", price: float = 1400.0, vol: float = 100_000.0, dt: datetime = None) -> MarketQuote:
    ts = (dt or _open_market_dt()).isoformat()
    return MarketQuote(
        symbol=symbol,
        last_price=price,
        open_price=price,
        high_price=price + 10.0,
        low_price=price - 10.0,
        traded_volume=vol,
        cumulative_volume=vol,
        timestamp=ts,
        source="TEST_SYNTH_FEED",
        data_quality="VALID",
        is_stale=False,
    )


def test_account_creation_isolation_and_status_controls(isolated_paper_db):
    storage = PaperTradingStorage(paper_dir=isolated_paper_db)
    feed = MarketFeedAdapter()
    broker = MockBroker(storage=storage, market_feed=feed)
    now_dt = _open_market_dt()
    feed.push_quote(_fresh_quote("RELIANCE.NS", 1000.0, 500_000.0, now_dt), as_of=now_dt)

    acc_a = broker.create_account("acct_alpha", initial_capital=1_000_000.0, account_type=AccountType.DEFAULT, as_of=now_dt)
    acc_b = broker.create_account("acct_beta", initial_capital=500_000.0, account_type=AccountType.STRATEGY_ISOLATED, as_of=now_dt)

    assert acc_a.initial_capital == 1_000_000.0
    assert acc_b.initial_capital == 500_000.0
    assert acc_a.account_id != acc_b.account_id

    # Reserve capital in account A via BUY LIMIT
    resp_a = broker.submit_order(
        PaperOrder(
            order_id="",
            client_order_id="C_A1",
            account_id=acc_a.account_id,
            symbol="RELIANCE.NS",
            side=PaperOrderSide.BUY,
            order_type=PaperOrderType.LIMIT,
            quantity=100,
            limit_price=990.0,
            submitted_at=now_dt.isoformat(),
            risk_approval_id="RDEC_001",
        ),
        as_of=now_dt,
    )
    assert resp_a.success is True
    bal_a = broker.get_balance(acc_a.account_id)
    bal_b = broker.get_balance(acc_b.account_id)
    assert bal_a["reserved_cash"] > 99_000.0
    assert bal_a["available_cash"] < 901_000.0
    assert bal_b["reserved_cash"] == 0.0
    assert bal_b["available_cash"] == 500_000.0

    # Pause Account B -> rejects new orders
    broker.set_account_status(acc_b.account_id, AccountStatus.PAUSED, as_of=now_dt)
    resp_paused = broker.submit_order(
        PaperOrder(
            order_id="",
            client_order_id="C_B1",
            account_id=acc_b.account_id,
            symbol="RELIANCE.NS",
            side=PaperOrderSide.BUY,
            order_type=PaperOrderType.MARKET,
            quantity=10,
            submitted_at=now_dt.isoformat(),
            risk_approval_id="RDEC_002",
        ),
        as_of=now_dt,
    )
    assert resp_paused.success is False
    assert "ACCOUNT_NOT_ACTIVE" in resp_paused.message


def test_order_validation_tick_size_funds_short_dup_and_session(isolated_paper_db):
    storage = PaperTradingStorage(paper_dir=isolated_paper_db)
    feed = MarketFeedAdapter()
    broker = MockBroker(storage=storage, market_feed=feed)
    now_dt = _open_market_dt()
    feed.push_quote(_fresh_quote("TCS.NS", 3500.0, 100_000.0, now_dt), as_of=now_dt)
    acc = broker.create_account("val_test", initial_capital=100_000.0, as_of=now_dt)

    # 1. Invalid NSE tick size (0.03 step)
    r_tick = broker.submit_order(
        PaperOrder(
            order_id="",
            client_order_id="T1",
            account_id=acc.account_id,
            symbol="TCS.NS",
            side=PaperOrderSide.BUY,
            order_type=PaperOrderType.LIMIT,
            quantity=10,
            limit_price=3490.03,
            submitted_at=now_dt.isoformat(),
            risk_approval_id="R1",
        ),
        as_of=now_dt,
    )
    assert not r_tick.success and "tick size" in r_tick.message.lower()

    # 2. Invalid SELL STOP_LIMIT (limit > trigger)
    r_sl = broker.submit_order(
        PaperOrder(
            order_id="",
            client_order_id="T2",
            account_id=acc.account_id,
            symbol="TCS.NS",
            side=PaperOrderSide.SELL,
            order_type=PaperOrderType.STOP_LIMIT,
            quantity=5,
            trigger_price=3400.0,
            limit_price=3450.0,
            submitted_at=now_dt.isoformat(),
        ),
        as_of=now_dt,
    )
    assert not r_sl.success and "INVALID_STOP_LIMIT_RELATION" in r_sl.message

    # 3. Insufficient funds
    r_funds = broker.submit_order(
        PaperOrder(
            order_id="",
            client_order_id="T3",
            account_id=acc.account_id,
            symbol="TCS.NS",
            side=PaperOrderSide.BUY,
            order_type=PaperOrderType.MARKET,
            quantity=50,  # 50 * 3500 = 175k > 100k
            submitted_at=now_dt.isoformat(),
            risk_approval_id="R3",
        ),
        as_of=now_dt,
    )
    assert not r_funds.success and "INSUFFICIENT_FUNDS" in r_funds.message

    # 4. Short selling prohibited
    r_short = broker.submit_order(
        PaperOrder(
            order_id="",
            client_order_id="T4",
            account_id=acc.account_id,
            symbol="TCS.NS",
            side=PaperOrderSide.SELL,
            order_type=PaperOrderType.MARKET,
            quantity=1,
            submitted_at=now_dt.isoformat(),
        ),
        as_of=now_dt,
    )
    assert not r_short.success and "INSUFFICIENT_HOLDINGS" in r_short.message

    # 5. Market session closed (after 15:30 IST)
    closed_dt = MARKET_TZ.localize(datetime(2026, 11, 10, 16, 15, 0))
    feed.push_quote(_fresh_quote("TCS.NS", 3500.0, 100_000.0, closed_dt), as_of=closed_dt)
    r_closed = broker.submit_order(
        PaperOrder(
            order_id="",
            client_order_id="T5",
            account_id=acc.account_id,
            symbol="TCS.NS",
            side=PaperOrderSide.BUY,
            order_type=PaperOrderType.MARKET,
            quantity=5,
            submitted_at=closed_dt.isoformat(),
            risk_approval_id="R5",
        ),
        as_of=closed_dt,
    )
    assert not r_closed.success and "MARKET_SESSION_CLOSED" in r_closed.message

    # 6. Duplicate client_order_id protection
    r_ok = broker.submit_order(
        PaperOrder(
            order_id="",
            client_order_id="DUP_CID",
            account_id=acc.account_id,
            symbol="TCS.NS",
            side=PaperOrderSide.BUY,
            order_type=PaperOrderType.LIMIT,
            quantity=5,
            limit_price=3400.0,
            submitted_at=now_dt.isoformat(),
            risk_approval_id="R6",
        ),
        as_of=now_dt,
    )
    assert r_ok.success is True
    r_dup = broker.submit_order(
        PaperOrder(
            order_id="",
            client_order_id="DUP_CID",
            account_id=acc.account_id,
            symbol="TCS.NS",
            side=PaperOrderSide.BUY,
            order_type=PaperOrderType.LIMIT,
            quantity=5,
            limit_price=3400.0,
            submitted_at=now_dt.isoformat(),
            risk_approval_id="R6",
        ),
        as_of=now_dt,
    )
    assert r_dup.success is False and "Duplicate client_order_id" in r_dup.message


def test_order_lifecycle_transitions_modify_cancel_and_expiry(isolated_paper_db):
    storage = PaperTradingStorage(paper_dir=isolated_paper_db)
    feed = MarketFeedAdapter()
    broker = MockBroker(storage=storage, market_feed=feed)
    now_dt = _open_market_dt()
    feed.push_quote(_fresh_quote("INFY.NS", 1500.0, 200_000.0, now_dt), as_of=now_dt)
    acc = broker.create_account("oms_life", initial_capital=100_000.0, as_of=now_dt)

    # Submit BUY LIMIT -> ACCEPTED
    res = broker.submit_order(
        PaperOrder(
            order_id="",
            client_order_id="OM_1",
            account_id=acc.account_id,
            symbol="INFY.NS",
            side=PaperOrderSide.BUY,
            order_type=PaperOrderType.LIMIT,
            quantity=10,
            limit_price=1450.0,
            time_in_force=PaperTimeInForce.DAY,
            submitted_at=now_dt.isoformat(),
            risk_approval_id="R_OM1",
        ),
        as_of=now_dt,
    )
    assert res.success and res.order.order_status == PaperOrderStatus.ACCEPTED

    # Modify order atomically
    mod_res = broker.modify_order(
        acc.account_id,
        res.order.order_id,
        OrderModificationRequest(new_quantity=15, new_limit_price=1460.0),
        as_of=now_dt,
    )
    assert mod_res.success and mod_res.order.quantity == 15 and mod_res.order.limit_price == 1460.0

    # Modification exceeding available cash rolls back cleanly!
    fail_mod = broker.modify_order(
        acc.account_id,
        res.order.order_id,
        OrderModificationRequest(new_quantity=200),  # 200 * 1460 = 292k > 100k
        as_of=now_dt,
    )
    assert not fail_mod.success
    assert broker.get_order_status(acc.account_id, res.order.order_id).quantity == 15

    # Cancel order -> releases reservation; cannot cancel again or fill
    can_res = broker.cancel_order(acc.account_id, res.order.order_id, reason="TEST_CANCEL", as_of=now_dt)
    assert can_res.success and can_res.order.order_status == PaperOrderStatus.CANCELLED
    assert broker.get_balance(acc.account_id)["reserved_cash"] == 0.0
    assert not broker.cancel_order(acc.account_id, res.order.order_id).success

    with pytest.raises(OrderStateTransitionError):
        broker._get_or_recover_context(acc.account_id).order_mgr.record_fill(
            res.order.order_id, 1, 1460.0, now_dt.isoformat()
        )

    # DAY expiry check after 15:30 IST
    res2 = broker.submit_order(
        PaperOrder(
            order_id="",
            client_order_id="OM_2",
            account_id=acc.account_id,
            symbol="INFY.NS",
            side=PaperOrderSide.BUY,
            order_type=PaperOrderType.LIMIT,
            quantity=5,
            limit_price=1400.0,
            time_in_force=PaperTimeInForce.DAY,
            submitted_at=now_dt.isoformat(),
            risk_approval_id="R_OM2",
        ),
        as_of=now_dt,
    )
    assert res2.success
    after_close = MARKET_TZ.localize(datetime(2026, 11, 10, 15, 35, 0))
    expired = broker.expire_due_orders(acc.account_id, as_of=after_close)
    assert len(expired) == 1 and expired[0].order_id == res2.order.order_id
    assert broker.get_balance(acc.account_id)["reserved_cash"] == 0.0

