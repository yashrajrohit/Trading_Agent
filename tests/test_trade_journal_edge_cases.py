"""
Edge-Case, Interleaved-Scaling, Multi-Fill, Orphan-Sell, Restart Recovery,
Stale-Reference-Rejection & Determinism Tests for PS-06 Trade Journal Engine.
"""

from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path
from typing import Optional

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from backend.database.models import Base, PaperFillRecord, PaperOrderRecord, Stock
from backend.market_feed.config.feed_config import DataMode, QualityStatus
from backend.market_feed.schemas.quote_schema import NormalizedQuote
from backend.market_feed.storage.forward_data_recorder import ForwardDataRecorder
from backend.paper_trading.broker.mock_broker import MockBroker
from backend.paper_trading.config.paper_config import PaperAccountConfig, PaperExecutionConfig
from backend.paper_trading.schemas.account_schema import AccountType
from backend.paper_trading.schemas.fill_schema import MarketQuote
from backend.paper_trading.schemas.order_schema import (
    PaperOrder,
    PaperOrderSide,
    PaperOrderType,
    PaperTimeInForce,
)
from backend.paper_trading.storage.paper_trading_storage import PaperTradingStorage
from backend.trade_journal import (
    JournalReconciliationStatus,
    TradeFilter,
    TradeJournalService,
    TradeLifecycleStatus,
)
from backend.utils.helpers import MARKET_TZ


class _LimitedVolFeed:
    """Delivers fixed price + capped market volume so MockBroker triggers partial fills across multiple ticks."""

    def __init__(self, px: float, vol: float, ts: datetime):
        self.px = px
        self.vol = vol
        self.ts = ts

    def get_quote(self, symbol: str, as_of: Optional[datetime] = None) -> MarketQuote:
        return MarketQuote(
            symbol=symbol,
            last_price=self.px,
            open_price=self.px,
            high_price=self.px * 1.01,
            low_price=self.px * 0.99,
            prev_close=self.px,
            traded_volume=self.vol,
            cumulative_volume=self.vol,
            timestamp=(as_of or self.ts).isoformat(),
            source="stub_partial",
            is_stale=False,
        )

    def push_batch_quotes(self, quotes, as_of=None):
        return None

    def get_all_quotes(self, as_of=None):
        return {"SBIN.NS": self.get_quote("SBIN.NS", as_of)}


@pytest.fixture()
def isolated_edge_tj(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    db_file = tmp_path / "tj_edge_test.db"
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
    import backend.trade_journal.repositories.journal_repository as tj_repo
    import backend.trade_journal.services.source_loader as tj_loader

    monkeypatch.setattr(db_conn, "engine", test_engine)
    monkeypatch.setattr(db_conn, "SessionLocal", TestSession)
    monkeypatch.setattr(db_conn, "get_db_session", _test_get_db_session)
    monkeypatch.setattr(pt_store, "get_db_session", _test_get_db_session)
    monkeypatch.setattr(mf_rec, "get_db_session", _test_get_db_session)
    monkeypatch.setattr(tj_repo, "get_db_session", _test_get_db_session)
    monkeypatch.setattr(tj_loader, "get_db_session", _test_get_db_session)

    with _test_get_db_session() as db:
        db.add(Stock(symbol="SBIN.NS", nse_symbol="SBIN", company_name="SBI", sector="Financials"))

    yield tmp_path, _test_get_db_session
    test_engine.dispose()


def test_interleaved_scaling_partial_fills_and_restart_recovery(isolated_edge_tj):
    tmp_path, _ = isolated_edge_tj
    t0 = MARKET_TZ.localize(datetime(2026, 11, 11, 10, 0))
    storage = PaperTradingStorage(paper_dir=tmp_path / "pt")
    # 5% max participation * 1000 vol = max 50 shares per tick -> 80 share order takes 2 fills!
    feed = _LimitedVolFeed(px=800.0, vol=1000.0, ts=t0)
    broker = MockBroker(storage=storage, market_feed=feed)
    acc = broker.create_account(
        "tj_partial_acc",
        initial_capital=1_000_000.0,
        account_type=AccountType.EXPERIMENTAL,
        config=PaperAccountConfig(
            initial_capital=1_000_000.0,
            execution_config=PaperExecutionConfig(max_volume_participation_rate=0.05, allow_partial_fills=True),
        ),
        as_of=t0,
    )

    # 1. Submit BUY 80 SBIN -> Tick 1 fills 50 @ ~800; Tick 2 (px=810) fills remaining 30 @ ~810!
    o1 = PaperOrder(
        order_id="",
        submitted_at=t0.isoformat(),
        client_order_id="P1",
        account_id=acc.account_id,
        symbol="SBIN.NS",
        side=PaperOrderSide.BUY,
        order_type=PaperOrderType.MARKET,
        quantity=80,
        time_in_force=PaperTimeInForce.DAY,
        risk_approval_id="R_P1",
        strategy_id="momentum",
        planned_stop_loss=760.0,
        planned_target_price=880.0,
    )
    assert broker.submit_order(o1, as_of=t0, valid_symbols={"SBIN.NS"}).success
    broker.process_market_update(acc.account_id, {"SBIN.NS": feed.get_quote("SBIN.NS", t0 + timedelta(seconds=10))}, as_of=t0 + timedelta(seconds=10))
    feed.px = 810.0
    broker.process_market_update(acc.account_id, {"SBIN.NS": feed.get_quote("SBIN.NS", t0 + timedelta(seconds=20))}, as_of=t0 + timedelta(seconds=20))

    # 2. Partial SELL 30 @ 830
    feed.px = 830.0
    o2 = PaperOrder(
        order_id="",
        submitted_at=(t0 + timedelta(seconds=30)).isoformat(),
        client_order_id="P2",
        account_id=acc.account_id,
        symbol="SBIN.NS",
        side=PaperOrderSide.SELL,
        order_type=PaperOrderType.MARKET,
        quantity=30,
        time_in_force=PaperTimeInForce.DAY,
        strategy_id="momentum",
    )
    assert broker.submit_order(o2, as_of=t0 + timedelta(seconds=30), valid_symbols={"SBIN.NS"}).success
    broker.process_market_update(acc.account_id, {"SBIN.NS": feed.get_quote("SBIN.NS", t0 + timedelta(seconds=35))}, as_of=t0 + timedelta(seconds=35))

    # 3. Interleaved add-on BUY 20 @ 820 while 50 remain held -> weighted-avg shifts!
    feed.px = 820.0
    o3 = PaperOrder(
        order_id="",
        submitted_at=(t0 + timedelta(seconds=40)).isoformat(),
        client_order_id="P3",
        account_id=acc.account_id,
        symbol="SBIN.NS",
        side=PaperOrderSide.BUY,
        order_type=PaperOrderType.MARKET,
        quantity=20,
        time_in_force=PaperTimeInForce.DAY,
        risk_approval_id="R_P3",
        strategy_id="momentum",
    )
    assert broker.submit_order(o3, as_of=t0 + timedelta(seconds=40), valid_symbols={"SBIN.NS"}).success
    broker.process_market_update(acc.account_id, {"SBIN.NS": feed.get_quote("SBIN.NS", t0 + timedelta(seconds=45))}, as_of=t0 + timedelta(seconds=45))

    # 4. Final exit SELL 70 @ 850 (2 fills: 50 + 20!) -> closes completely cleanly
    feed.px = 850.0
    o4 = PaperOrder(
        order_id="",
        submitted_at=(t0 + timedelta(seconds=50)).isoformat(),
        client_order_id="P4",
        account_id=acc.account_id,
        symbol="SBIN.NS",
        side=PaperOrderSide.SELL,
        order_type=PaperOrderType.MARKET,
        quantity=70,
        time_in_force=PaperTimeInForce.DAY,
        strategy_id="momentum",
    )
    assert broker.submit_order(o4, as_of=t0 + timedelta(seconds=50), valid_symbols={"SBIN.NS"}).success
    broker.process_market_update(acc.account_id, {"SBIN.NS": feed.get_quote("SBIN.NS", t0 + timedelta(seconds=55))}, as_of=t0 + timedelta(seconds=55))
    broker.process_market_update(acc.account_id, {"SBIN.NS": feed.get_quote("SBIN.NS", t0 + timedelta(seconds=65))}, as_of=t0 + timedelta(seconds=65))

    tj = TradeJournalService(paper_storage=storage)
    sync_res = tj.sync_trade_lifecycle(acc.account_id, as_of=(t0 + timedelta(seconds=70)).isoformat())

    assert sync_res.trades_discovered == 1
    assert sync_res.completed_trades_count == 1
    # Exact realized P&L reconciliation with PS-03 ledger across interleaved multi-fills!
    assert sync_res.reconciliation_status == JournalReconciliationStatus.CLEAN

    trade = tj.get_closed_trades(acc.account_id)[0]
    assert trade.total_entered_quantity == 100
    assert trade.closed_quantity == 100
    assert trade.remaining_quantity == 0
    assert trade.execution.fills_count == 6  # (50+30) + (30) + (20) + (50+20)
    ps03_acc = storage.load_account(acc.account_id)
    assert trade.pnl.net_realized_pnl == pytest.approx(ps03_acc.realized_pnl, abs=0.10)

    # Zero-loss Profit Factor must remain None (UNDEFINED_ZERO_LOSSES) rather than fabricated finite number
    ov = tj.get_overall_performance(acc.account_id)
    assert ov.profit_factor is None
    assert ov.profit_factor_status == "UNDEFINED_ZERO_LOSSES"

    # Restart recovery + determinism check
    tj_new = TradeJournalService(paper_storage=storage)
    loaded_trade = tj_new.get_trade(acc.account_id, trade.trade_id)
    assert loaded_trade is not None and loaded_trade.model_dump() == trade.model_dump()


def test_orphan_sell_requires_review_and_stale_reference_handling(isolated_edge_tj):
    tmp_path, session_ctx = isolated_edge_tj
    t0 = MARKET_TZ.localize(datetime(2026, 11, 11, 10, 0))
    storage = PaperTradingStorage(paper_dir=tmp_path / "pt")
    broker = MockBroker(storage=storage)
    recorder = ForwardDataRecorder(feed_dir=tmp_path / "mf")
    acc = broker.create_account("tj_anom_acc", initial_capital=500_000.0, as_of=t0)

    # Seed an old stale PS-04 observation (> 1h before t0)
    recorder.record_observations_batch(
        [
            NormalizedQuote(
                observation_id="Q_STALE",
                symbol="SBIN.NS",
                canonical_symbol="SBIN",
                original_provider_symbol="SBIN.NS",
                last_price=800.0,
                event_timestamp=(t0 - timedelta(hours=3)).isoformat(),
                provider_timestamp=(t0 - timedelta(hours=3)).isoformat(),
                received_timestamp=(t0 - timedelta(hours=3)).isoformat(),
                processed_timestamp=(t0 - timedelta(hours=3)).isoformat(),
                provider="test",
                data_mode=DataMode.DELAYED,
                quality_status=QualityStatus.STALE,
                is_fresh=False,
                is_stale=True,
            )
        ],
        write_parquet=False,
    )

    # Inject an orphan SELL order + fill directly into PS-03 DB without prior BUY
    with session_ctx() as db:
        ord_obj = PaperOrder(
            order_id="PORD_ORPHAN_1",
            client_order_id="CID_ORPHAN_1",
            account_id=acc.account_id,
            symbol="SBIN.NS",
            side=PaperOrderSide.SELL,
            order_type=PaperOrderType.MARKET,
            quantity=10,
            filled_quantity=10,
            remaining_quantity=0,
            submitted_at=t0.isoformat(),
            completed_at=t0.isoformat(),
        )
        db.add(
            PaperOrderRecord(
                order_id=ord_obj.order_id,
                client_order_id=ord_obj.client_order_id,
                account_id=acc.account_id,
                symbol="SBIN.NS",
                side="SELL",
                order_type="MARKET",
                quantity=10,
                filled_quantity=10,
                remaining_quantity=0,
                order_status="FILLED",
                submitted_at=t0.isoformat(),
                order_json=ord_obj.model_dump_json(),
                updated_at=t0.isoformat(),
            )
        )
        db.flush()
        from backend.paper_trading.schemas.fill_schema import PaperFill
        fill_obj = PaperFill(
            fill_id="PFILL_ORPHAN_1",
            execution_event_id="EXEC_ORPHAN_1",
            order_id="PORD_ORPHAN_1",
            account_id=acc.account_id,
            symbol="SBIN.NS",
            side=PaperOrderSide.SELL,
            quantity=10,
            reference_price=800.0,
            fill_price=799.0,
            market_source="STALE_FEED",
            market_timestamp=(t0 - timedelta(hours=3)).isoformat(),
            fill_timestamp=t0.isoformat(),
        )
        db.add(
            PaperFillRecord(
                fill_id=fill_obj.fill_id,
                execution_event_id=fill_obj.execution_event_id,
                order_id=fill_obj.order_id,
                account_id=acc.account_id,
                symbol="SBIN.NS",
                side="SELL",
                quantity=10,
                reference_price=800.0,
                fill_price=799.0,
                slippage_model="FIXED_BPS",
                market_source="STALE_FEED",
                market_timestamp=fill_obj.market_timestamp,
                fill_timestamp=fill_obj.fill_timestamp,
                fill_json=fill_obj.model_dump_json(),
            )
        )

    tj = TradeJournalService(paper_storage=storage)
    sync_res = tj.sync_trade_lifecycle(acc.account_id)
    assert sync_res.trades_discovered == 1
    trades = tj.get_trade_history(acc.account_id, TradeFilter())
    assert trades[0].trade_status == TradeLifecycleStatus.REQUIRES_REVIEW
    # Stale reference & STALE market_source MUST NOT produce fabricated valid slippage!
    assert trades[0].execution.orders[0].reference_valid is False
    assert trades[0].execution.orders[0].slippage_bps is None
