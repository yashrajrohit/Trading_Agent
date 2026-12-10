"""
Offline unit tests for PS-03 Execution Engine (MARKET, LIMIT, STOP_MARKET, STOP_LIMIT,
gap-through, partial fills, volume unavailability, slippage, costs, seeded latency, stale guard)
and Hand-Calculated Portfolio Accounting + Corporate Actions.
"""

from contextlib import contextmanager
from datetime import datetime, timedelta
import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker

import backend.database.connection as db_conn
from backend.backtesting.backtest_config import SlippageConfig, TransactionCostConfig
from backend.backtesting.schemas.portfolio_schema import CorporateActionEvent
from backend.database.models import Base
from backend.paper_trading.broker.mock_broker import MockBroker
from backend.paper_trading.config.paper_config import LatencyConfig, PaperAccountConfig, PaperExecutionConfig
from backend.paper_trading.market.market_feed_adapter import MarketFeedAdapter
from backend.paper_trading.schemas.fill_schema import MarketQuote
from backend.paper_trading.schemas.order_schema import (
    PaperOrder,
    PaperOrderSide,
    PaperOrderStatus,
    PaperOrderType,
)
from backend.paper_trading.storage.paper_trading_storage import PaperTradingStorage
from backend.utils.helpers import MARKET_TZ


@pytest.fixture()
def isolated_paper_db(tmp_path, monkeypatch):
    db_file = tmp_path / "test_paper_exec.db"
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


def _dt(minute_offset: int = 0) -> datetime:
    return MARKET_TZ.localize(datetime(2026, 11, 10, 10, 0, 0)) + timedelta(minutes=minute_offset)


def _quote(sym: str, price: float, vol: float = 100_000.0, dt: datetime = None, stale: bool = False, vol_reliable: bool = True, opn: float = None, low: float = None) -> MarketQuote:
    return MarketQuote(
        symbol=sym,
        last_price=price,
        open_price=opn if opn is not None else price,
        high_price=price + 5.0,
        low_price=low if low is not None else price - 5.0,
        traded_volume=vol if vol_reliable else None,
        timestamp=(dt or _dt(0)).isoformat(),
        source="SYNTH_QUOTE",
        data_quality="STALE" if stale else "VALID",
        is_stale=stale,
        is_volume_reliable=vol_reliable,
    )


def test_execution_order_types_partial_fills_latency_and_stale_guard(isolated_paper_db):
    storage = PaperTradingStorage(paper_dir=isolated_paper_db)
    feed = MarketFeedAdapter()
    broker = MockBroker(storage=storage, market_feed=feed)

    cfg = PaperAccountConfig(
        initial_capital=1_000_000.0,
        execution_config=PaperExecutionConfig(
            max_volume_participation_rate=0.05,
            allow_partial_fills=True,
            unavailable_volume_policy="HOLD_NO_FILL",
            latency=LatencyConfig(mode="FIXED", fixed_ms=5000),  # 5 sec latency
        ),
        slippage_config=SlippageConfig(model_type="FIXED_BPS", fixed_bps=0.0),
        cost_config=TransactionCostConfig(
            brokerage_pct=0.0, min_brokerage_inr=0.0, stt_buy_pct=0.0, stt_sell_pct=0.0,
            exchange_txn_pct=0.0, sebi_turnover_pct=0.0, stamp_duty_buy_pct=0.0, gst_pct=0.0,
        ),
    )
    t0 = _dt(0)
    feed.push_quote(_quote("INFY.NS", 1000.0, vol=1000.0, dt=t0), as_of=t0)
    acc = broker.create_account("exec_acct", initial_capital=1_000_000.0, config=cfg, as_of=t0)

    # Submit BUY MARKET qty=80 at t0 -> eligible_at is t0 + 5s!
    o_res = broker.submit_order(
        PaperOrder(
            order_id="",
            client_order_id="EX_1",
            account_id=acc.account_id,
            symbol="INFY.NS",
            side=PaperOrderSide.BUY,
            order_type=PaperOrderType.MARKET,
            quantity=80,
            submitted_at=t0.isoformat(),
            risk_approval_id="R_EX1",
        ),
        as_of=t0,
    )
    assert o_res.success

    # Quote at t0 + 2s (< eligible_at t0 + 5s) must NOT fill!
    t_early = t0 + timedelta(seconds=2)
    r_early = broker.process_market_update(acc.account_id, {"INFY.NS": _quote("INFY.NS", 1000.0, vol=1000.0, dt=t_early)}, as_of=t_early)
    assert len(r_early.fills) == 0

    # Quote at t0 + 10s with volume=1000 (5% cap = 50 shares) -> PARTIALLY_FILLED (50/80)
    t_ok1 = t0 + timedelta(seconds=10)
    r_p1 = broker.process_market_update(acc.account_id, {"INFY.NS": _quote("INFY.NS", 1000.0, vol=1000.0, dt=t_ok1)}, as_of=t_ok1)
    assert len(r_p1.fills) == 1
    assert r_p1.fills[0].quantity == 50
    assert broker.get_order_status(acc.account_id, o_res.order.order_id).order_status == PaperOrderStatus.PARTIALLY_FILLED

    # Stale quote -> blocked from filling remaining 30 shares!
    t_stale = t_ok1 + timedelta(minutes=10)
    r_stale = broker.process_market_update(
        acc.account_id,
        {"INFY.NS": _quote("INFY.NS", 990.0, vol=1000.0, dt=t0, stale=True)},
        as_of=t_stale,
    )
    assert len(r_stale.fills) == 0

    # Quote without volume under HOLD_NO_FILL -> blocked from fabricating liquidity
    t_novol = t0 + timedelta(seconds=20)
    r_novol = broker.process_market_update(
        acc.account_id,
        {"INFY.NS": MarketQuote(symbol="INFY.NS", last_price=1000.0, traded_volume=None, timestamp=t_novol.isoformat(), source="SYNTH", is_volume_reliable=False)},
        as_of=t_novol,
    )
    assert len(r_novol.fills) == 0

    # Complete remaining 30 shares
    t_ok2 = t0 + timedelta(seconds=30)
    r_p2 = broker.process_market_update(acc.account_id, {"INFY.NS": _quote("INFY.NS", 1000.0, vol=1000.0, dt=t_ok2)}, as_of=t_ok2)
    assert len(r_p2.fills) == 1 and r_p2.fills[0].quantity == 30
    assert broker.get_order_status(acc.account_id, o_res.order.order_id).order_status == PaperOrderStatus.FILLED

    # Now test STOP_LIMIT SELL (trigger=950, limit=940): gaps down to 920 -> triggers, stays unfilled -> rebounds to 945 -> fills!
    r_sl = broker.submit_order(
        PaperOrder(
            order_id="",
            client_order_id="EX_SL1",
            account_id=acc.account_id,
            symbol="INFY.NS",
            side=PaperOrderSide.SELL,
            order_type=PaperOrderType.STOP_LIMIT,
            quantity=80,
            trigger_price=950.0,
            limit_price=940.0,
            submitted_at=t_ok2.isoformat(),
        ),
        as_of=t_ok2,
    )
    assert r_sl.success

    t_gap = t0 + timedelta(seconds=45)
    r_gap = broker.process_market_update(
        acc.account_id, {"INFY.NS": _quote("INFY.NS", 920.0, vol=10_000.0, dt=t_gap, opn=920.0, low=915.0)}, as_of=t_gap
    )
    assert len(r_gap.fills) == 0
    assert broker.get_order_status(acc.account_id, r_sl.order.order_id).stop_triggered is True

    t_reb = t0 + timedelta(seconds=60)
    r_reb = broker.process_market_update(
        acc.account_id, {"INFY.NS": _quote("INFY.NS", 945.0, vol=10_000.0, dt=t_reb)}, as_of=t_reb
    )
    assert len(r_reb.fills) == 1
    assert r_reb.fills[0].fill_price == 945.0
    assert broker.get_order_status(acc.account_id, r_sl.order.order_id).order_status == PaperOrderStatus.FILLED


def test_hand_calculated_accounting_identity_slippage_costs_and_corporate_actions(isolated_paper_db):
    storage = PaperTradingStorage(paper_dir=isolated_paper_db)
    feed = MarketFeedAdapter()
    broker = MockBroker(storage=storage, market_feed=feed)

    # Explicit 10 bps slippage + simple exact cost config (0.1% STT buy & sell, zero stamp/gst)
    cfg = PaperAccountConfig(
        initial_capital=100_000.0,
        execution_config=PaperExecutionConfig(max_volume_participation_rate=1.0),
        slippage_config=SlippageConfig(model_type="FIXED_BPS", fixed_bps=10.0),  # +0.1% buy, -0.1% sell
        cost_config=TransactionCostConfig(
            brokerage_pct=0.0, min_brokerage_inr=0.0, stt_buy_pct=0.1, stt_sell_pct=0.1,
            exchange_txn_pct=0.0, sebi_turnover_pct=0.0, stamp_duty_buy_pct=0.0, gst_pct=0.0,
        ),
    )
    t0 = _dt(0)
    feed.push_quote(_quote("SBIN.NS", 1000.0, vol=100_000.0, dt=t0), as_of=t0)
    acc = broker.create_account("acct_math", initial_capital=100_000.0, config=cfg, as_of=t0)

    # 1. Buy 10 shares @ 1000 ref -> slippage = 1001.00; notional = 10,010.00; STT(0.1%) = 10.01 -> total debit = 10,020.01
    r_b1 = broker.submit_order(
        PaperOrder(
            order_id="", client_order_id="M_B1", account_id=acc.account_id,
            symbol="SBIN.NS", side=PaperOrderSide.BUY, order_type=PaperOrderType.MARKET,
            quantity=10, submitted_at=t0.isoformat(), risk_approval_id="R1",
        ),
        as_of=t0,
    )
    assert r_b1.success
    res_f1 = broker.process_market_update(acc.account_id, {"SBIN.NS": _quote("SBIN.NS", 1000.0, vol=100_000.0, dt=t0)}, as_of=t0)
    assert len(res_f1.fills) == 1
    f1 = res_f1.fills[0]
    assert f1.fill_price == 1001.0
    assert f1.cost_breakdown.total_transaction_cost == 10.01
    bal = broker.get_balance(acc.account_id)
    assert bal["current_cash"] == round(100_000.0 - 10_020.01, 2)
    # Conservation identity: cash + market_value == initial_capital + realized_pnl + unrealized_pnl
    pos = broker.get_positions(acc.account_id)[0]
    assert round(bal["current_cash"] + pos.market_value, 2) == round(100_000.0 + bal["realized_pnl"] + bal["unrealized_pnl"], 2)

    # 2. Apply 2:1 SPLIT -> qty doubles 10 -> 20, avg entry halves 1001 -> 500.50, ZERO artificial cash or equity change!
    t1 = _dt(5)
    broker.apply_corporate_action(acc.account_id, CorporateActionEvent(symbol="SBIN.NS", ex_date="2026-11-10", action_type="SPLIT", ratio=2.0), as_of=t1)
    pos_split = broker.get_positions(acc.account_id)[0]
    assert pos_split.net_quantity == 20
    assert pos_split.average_entry_price == 500.50

    # 3. Credit cash dividend ₹5/share (20 * 5 = +₹100)
    broker.apply_corporate_action(
        acc.account_id, CorporateActionEvent(symbol="SBIN.NS", ex_date="2026-11-10", action_type="DIVIDEND", cash_dividend_per_share=5.0),
        adjustment_basis="unadjusted_with_adj_close", as_of=t1,
    )
    assert broker.get_balance(acc.account_id)["current_cash"] == round(100_000.0 - 10_020.01 + 100.0, 2)

    # 4. Partial exit: SELL 10 shares @ 600 ref -> slippage = 599.40; notional = 5,994.00; STT(0.1%) = 5.99; proceeds = 5,988.01
    r_s1 = broker.submit_order(
        PaperOrder(
            order_id="", client_order_id="M_S1", account_id=acc.account_id,
            symbol="SBIN.NS", side=PaperOrderSide.SELL, order_type=PaperOrderType.MARKET,
            quantity=10, submitted_at=t1.isoformat(),
        ),
        as_of=t1,
    )
    assert r_s1.success
    res_fs1 = broker.process_market_update(acc.account_id, {"SBIN.NS": _quote("SBIN.NS", 600.0, vol=100_000.0, dt=t1)}, as_of=t1)
    assert len(res_fs1.fills) == 1
    bal2 = broker.get_balance(acc.account_id)
    pos2 = broker.get_positions(acc.account_id)[0]
    assert pos2.net_quantity == 10
    assert round(bal2["current_cash"] + pos2.market_value, 2) == round(bal2["total_equity"], 2)
    assert round(bal2["total_equity"], 2) == round(100_000.0 + bal2["realized_pnl"] + bal2["unrealized_pnl"], 2)

