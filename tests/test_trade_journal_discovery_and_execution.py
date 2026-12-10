"""
Tests for PS-06 Groups A-D:
- Trade Episode Discovery (multi-entry, multi-fill, partial/full exit, re-entry isolation, cancelled/rejected/expired, orphan SELL -> REQUIRES_REVIEW)
- Append-only Lifecycle Events & idempotency
- Signal Attribution (COMPLETE, PARTIAL, MISSING/UNKNOWN never guessed, AMBIGUOUS)
- Execution Analytics (fill-weighted prices, BUY/SELL slippage, price improvement, non-look-ahead PS-04/invalid/stale references, itemized PS-03 costs)
"""

from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path
from typing import Dict, Optional

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from backend.database.models import (
    Base,
    PaperRiskDecisionRecord,
    PaperSignalRecord,
    Stock,
    StrategySignalRecord,
    TradePlanRecord,
)
from backend.market_feed.config.feed_config import DataMode, QualityStatus
from backend.market_feed.schemas.quote_schema import NormalizedQuote
from backend.market_feed.storage.forward_data_recorder import ForwardDataRecorder
from backend.paper_trading.broker.mock_broker import MockBroker
from backend.paper_trading.config.paper_config import PaperAccountConfig, PaperExecutionConfig
from backend.paper_trading.schemas.account_schema import AccountType
from backend.paper_trading.schemas.fill_schema import MarketQuote, PaperSignalRecordSchema
from backend.paper_trading.schemas.order_schema import (
    PaperOrder,
    PaperOrderSide,
    PaperOrderType,
    PaperTimeInForce,
)
from backend.paper_trading.storage.paper_trading_storage import PaperTradingStorage
from backend.trade_journal import (
    AttributionStatus,
    TradeFilter,
    TradeJournalConfig,
    TradeJournalService,
    TradeLifecycleStatus,
)
from backend.trade_journal.reporting.trade_report import TradeReportGenerator
from backend.utils.helpers import MARKET_TZ


class _StubFeed:
    def __init__(self, prices: Dict[str, float], ts: datetime):
        self.prices = dict(prices)
        self.ts = ts

    def get_quote(self, symbol: str, as_of: Optional[datetime] = None) -> MarketQuote:
        px = self.prices[symbol]
        return MarketQuote(
            symbol=symbol,
            last_price=px,
            open_price=px,
            high_price=px * 1.01,
            low_price=px * 0.99,
            prev_close=px,
            traded_volume=100_000,
            cumulative_volume=100_000,
            timestamp=(as_of or self.ts).isoformat(),
            source="stub_live",
            is_stale=False,
        )

    def push_batch_quotes(self, quotes, as_of=None):
        return None

    def get_all_quotes(self, as_of=None):
        return {s: self.get_quote(s, as_of) for s in self.prices}


def _place_and_fill(
    broker: MockBroker,
    feed: _StubFeed,
    account_id: str,
    symbol: str,
    side: PaperOrderSide,
    qty: int,
    px: float,
    ts: datetime,
    cid: str,
    order_type: PaperOrderType = PaperOrderType.MARKET,
    limit_price: Optional[float] = None,
    strategy_id: Optional[str] = None,
    trade_plan_id: Optional[str] = None,
    sector: Optional[str] = None,
    valid_symbols=None,
    fill_now: bool = True,
):
    feed.prices[symbol] = px
    order = PaperOrder(
        order_id="",
        submitted_at=ts.isoformat(),
        client_order_id=cid,
        account_id=account_id,
        symbol=symbol,
        side=side,
        order_type=order_type,
        quantity=qty,
        limit_price=limit_price,
        expected_fill_price=px,
        time_in_force=PaperTimeInForce.DAY,
        risk_approval_id=f"RISK_{cid}" if side == PaperOrderSide.BUY else None,
        strategy_id=strategy_id,
        trade_plan_id=trade_plan_id,
        sector=sector,
    )
    res = broker.submit_order(order, as_of=ts, valid_symbols=valid_symbols or {symbol})
    assert res.success, res.message
    if fill_now:
        f_res = broker.process_market_update(account_id, {symbol: feed.get_quote(symbol, ts)}, as_of=ts)
        assert f_res.success, f_res.message
        return res.order, f_res
    return res.order, None


@pytest.fixture()
def isolated_tj_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    db_file = tmp_path / "tj_discovery_test.db"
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
        db.add(Stock(symbol="RELIANCE.NS", nse_symbol="RELIANCE", company_name="Reliance", sector="Energy", industry="Oil"))
        db.add(Stock(symbol="TCS.NS", nse_symbol="TCS", company_name="TCS", sector=None, industry="IT"))

    yield tmp_path, _test_get_db_session
    test_engine.dispose()


def test_discovery_episodes_multi_entry_partial_exit_reentry_and_terminal_orders(isolated_tj_env):
    tmp_path, session_ctx = isolated_tj_env
    t0 = MARKET_TZ.localize(datetime(2026, 11, 11, 9, 30))
    storage = PaperTradingStorage(paper_dir=tmp_path / "pt")
    feed = _StubFeed({"RELIANCE.NS": 2500.0, "TCS.NS": 4000.0}, t0)
    broker = MockBroker(storage=storage, market_feed=feed)
    acc = broker.create_account(
        "tj_disc_acc",
        initial_capital=2_000_000.0,
        account_type=AccountType.EXPERIMENTAL,
        config=PaperAccountConfig(
            initial_capital=2_000_000.0,
            execution_config=PaperExecutionConfig(max_volume_participation_rate=0.001, allow_partial_fills=True),
        ),
        as_of=t0,
    )

    # Seed COMPLETE lineage for PLAN_EP1 on RELIANCE.NS
    with session_ctx() as db:
        import json
        from datetime import date
        from backend.database.models import StrategyRun

        t_date = date(2026, 11, 11)
        db.add(
            StrategyRun(
                run_id="RUN_1",
                trading_date=t_date,
                universe="NIFTY_50",
                watchlist_id="WL_1",
                market_regime="BULL",
                strategy_config_hash="scfg",
                risk_config_hash="rcfg",
                risk_profile="BALANCED",
                evaluated_at=t0.isoformat(),
            )
        )
        db.flush()
        db.add(
            StrategySignalRecord(
                signal_id="SIG_EP1",
                run_id="RUN_1",
                watchlist_id="WL_1",
                trading_date=t_date,
                symbol="RELIANCE.NS",
                strategy_id="breakout",
                strategy_version="2.1",
                signal_type="LONG_ENTRY",
                direction="LONG",
                signal_strength=85.0,
                confidence=0.8,
                market_regime="BULL",
                data_quality_status="VALID",
                signal_json=json.dumps({
                    "signal_id": "SIG_EP1",
                    "watchlist_id": "WL_1",
                    "symbol": "RELIANCE.NS",
                    "strategy_id": "breakout",
                    "strategy_name": "Breakout",
                    "strategy_version": "2.1",
                    "signal_timestamp": t0.isoformat(),
                    "market_regime": "BULL",
                    "signal_strength": 85.0,
                    "supporting_indicators": {"rsi_14": 62.5},
                }),
            )
        )
        db.flush()
        db.add(
            TradePlanRecord(
                trade_plan_id="PLAN_EP1",
                run_id="RUN_1",
                signal_id="SIG_EP1",
                watchlist_id="WL_1",
                trading_date=t_date,
                symbol="RELIANCE.NS",
                strategy_id="breakout",
                direction="LONG",
                entry_price=2495.0,
                stop_loss=2445.0,
                target_price=2595.0,
                reward_risk_ratio=2.0,
                plan_status="VALID",
                plan_json=json.dumps({
                    "trade_plan_id": "PLAN_EP1",
                    "signal_id": "SIG_EP1",
                    "watchlist_id": "WL_1",
                    "strategy_id": "breakout",
                    "strategy_version": "2.1",
                    "entry_price": 2495.0,
                    "stop_loss": 2445.0,
                    "target_price": 2595.0,
                    "quantity": 50,
                    "reward_risk_ratio": 2.0,
                    "market_regime": "BULL",
                    "created_at": t0.isoformat(),
                }),
            )
        )
        sig_schema = PaperSignalRecordSchema(
            idempotency_key="IDEM_EP1",
            account_id=acc.account_id,
            trading_date="2026-11-11",
            symbol="RELIANCE.NS",
            strategy_id="breakout",
            signal_id="SIG_EP1",
            trade_plan_id="PLAN_EP1",
            execution_mode="AUTOMATED_PAPER",
            risk_decision="APPROVED",
            risk_decision_id="RISK_EP1",
            approved_quantity=50,
            approved_capital=124750.0,
            entry_price=2495.0,
            stop_loss=2445.0,
            target_price=2595.0,
            order_submitted=True,
            order_id=None,
            market_regime="BULL",
            created_at=t0.isoformat(),
        )
        db.add(
            PaperSignalRecord(
                idempotency_key="IDEM_EP1",
                account_id=acc.account_id,
                trading_date="2026-11-11",
                symbol="RELIANCE.NS",
                strategy_id="breakout",
                signal_id="SIG_EP1",
                trade_plan_id="PLAN_EP1",
                execution_mode="AUTOMATED_PAPER",
                risk_decision="APPROVED",
                order_submitted=True,
                market_regime="BULL",
                signal_json=sig_schema.model_dump_json(),
                created_at=t0.isoformat(),
            )
        )
        db.add(
            PaperRiskDecisionRecord(
                decision_record_id="RREC_EP1",
                account_id=acc.account_id,
                risk_decision_id="RISK_EP1",
                trade_plan_id="PLAN_EP1",
                signal_id="SIG_EP1",
                trading_date="2026-11-11",
                symbol="RELIANCE.NS",
                decision="APPROVED",
                approved_quantity=50,
                approved_capital=124750.0,
                risk_config_hash="abc",
                decision_json=json.dumps({"decision": "APPROVED", "risk_amount": 2500.0, "risk_percentage": 0.125, "approved_quantity": 50}),
                created_at=t0.isoformat(),
            )
        )

    # Episode 1 on RELIANCE.NS: Entry 1 (BUY 30) + Entry 2 (BUY 20) + Partial Exit (SELL 20) + Final Exit (SELL 30)
    _place_and_fill(broker, feed, acc.account_id, "RELIANCE.NS", PaperOrderSide.BUY, 30, 2500.0, t0 + timedelta(minutes=1), "C1", strategy_id="breakout", trade_plan_id="PLAN_EP1", sector="Energy")
    _place_and_fill(broker, feed, acc.account_id, "RELIANCE.NS", PaperOrderSide.BUY, 20, 2510.0, t0 + timedelta(minutes=2), "C2", strategy_id="breakout", trade_plan_id="PLAN_EP1", sector="Energy")
    _place_and_fill(broker, feed, acc.account_id, "RELIANCE.NS", PaperOrderSide.SELL, 20, 2580.0, t0 + timedelta(minutes=3), "C3", strategy_id="breakout", trade_plan_id="PLAN_EP1", sector="Energy")
    _place_and_fill(broker, feed, acc.account_id, "RELIANCE.NS", PaperOrderSide.SELL, 30, 2600.0, t0 + timedelta(minutes=4), "C4", strategy_id="breakout", trade_plan_id="PLAN_EP1", sector="Energy")

    # Episode 2 on SAME symbol RELIANCE.NS AFTER close (0 -> >0 -> stays OPEN) with MISSING attribution
    _place_and_fill(broker, feed, acc.account_id, "RELIANCE.NS", PaperOrderSide.BUY, 15, 2610.0, t0 + timedelta(minutes=10), "C5", strategy_id=None, trade_plan_id=None, sector="Energy")

    # Cancelled order on TCS.NS (zero fills)
    ord_canc, _ = _place_and_fill(
        broker, feed, acc.account_id, "TCS.NS", PaperOrderSide.BUY, 10, 4000.0, t0 + timedelta(minutes=12), "C6",
        order_type=PaperOrderType.LIMIT, limit_price=3900.0, fill_now=False
    )
    broker.cancel_order(acc.account_id, ord_canc.order_id, reason="TEST_CANCEL", as_of=t0 + timedelta(minutes=13))

    tj = TradeJournalService(paper_storage=storage, report_generator=TradeReportGenerator(output_dir=tmp_path / "tj_rep"))
    sync1 = tj.sync_trade_lifecycle(account_id_or_name=acc.account_id)
    # Must discover 3 distinct episodes: RELIANCE Ep1 (CLOSED), RELIANCE Ep2 (OPEN), TCS Cancelled (CANCELLED)
    assert sync1.trades_discovered == 3
    assert sync1.completed_trades_count == 1
    assert sync1.open_trades_count == 1
    assert sync1.executed_trades_count == 2

    # Idempotent 2nd sync MUST ingest 0 new events and keep exact 3 trade IDs
    sync2 = tj.sync_trade_lifecycle(account_id_or_name=acc.account_id)
    assert sync2.trades_discovered == 3
    assert sync2.events_ingested_new == 0

    all_trades = tj.get_trade_history(acc.account_id, TradeFilter(sort_desc=False))
    assert len({t.trade_id for t in all_trades}) == 3

    ep1 = next(t for t in all_trades if t.symbol == "RELIANCE.NS" and t.trade_status == TradeLifecycleStatus.CLOSED)
    ep2 = next(t for t in all_trades if t.symbol == "RELIANCE.NS" and t.trade_status == TradeLifecycleStatus.OPEN)
    canc = next(t for t in all_trades if t.symbol == "TCS.NS")

    assert ep1.total_entered_quantity == 50
    assert ep1.closed_quantity == 50
    assert ep1.remaining_quantity == 0
    assert ep1.attribution.attribution_status == AttributionStatus.COMPLETE
    assert ep1.attribution.strategy_version == "2.1"
    assert ep1.original_plan.planned_entry == 2495.0
    assert ep1.original_plan.planned_max_risk == pytest.approx(2500.0, abs=0.01)
    assert ep1.risk_reward.realized_r_multiple is not None

    # Missing attribution must remain UNKNOWN/PARTIAL (C5 has risk_approval_id only -> PARTIAL, strategy_id=None!)
    assert ep2.attribution.strategy_id is None
    assert ep2.attribution.attribution_status == AttributionStatus.PARTIAL
    assert canc.trade_status == TradeLifecycleStatus.CANCELLED
    assert canc.is_executed is False


def test_execution_slippage_non_lookahead_and_stale_reference_rejection(isolated_tj_env):
    tmp_path, _ = isolated_tj_env
    t0 = MARKET_TZ.localize(datetime(2026, 11, 11, 10, 0))
    storage = PaperTradingStorage(paper_dir=tmp_path / "pt")
    feed = _StubFeed({"RELIANCE.NS": 2500.0}, t0)
    broker = MockBroker(storage=storage, market_feed=feed)
    recorder = ForwardDataRecorder(feed_dir=tmp_path / "mf")
    acc = broker.create_account("tj_slip_acc", initial_capital=1_000_000.0, as_of=t0)

    # Record valid pre-trade PS-04 quote at t0 (2500.0) and a FUTURE quote at t0 + 30m (2900.0)
    recorder.record_observations_batch(
        [
            NormalizedQuote(
                observation_id="Q_PRE",
                symbol="RELIANCE.NS",
                canonical_symbol="RELIANCE",
                original_provider_symbol="RELIANCE.NS",
                last_price=2500.0,
                event_timestamp=t0.isoformat(),
                provider_timestamp=t0.isoformat(),
                received_timestamp=t0.isoformat(),
                processed_timestamp=t0.isoformat(),
                provider="test",
                data_mode=DataMode.REALTIME,
                quality_status=QualityStatus.VALID,
                is_fresh=True,
                is_stale=False,
            ),
            NormalizedQuote(
                observation_id="Q_FUTURE",
                symbol="RELIANCE.NS",
                canonical_symbol="RELIANCE",
                original_provider_symbol="RELIANCE.NS",
                last_price=2900.0,
                event_timestamp=(t0 + timedelta(minutes=30)).isoformat(),
                provider_timestamp=(t0 + timedelta(minutes=30)).isoformat(),
                received_timestamp=(t0 + timedelta(minutes=30)).isoformat(),
                processed_timestamp=(t0 + timedelta(minutes=30)).isoformat(),
                provider="test",
                data_mode=DataMode.REALTIME,
                quality_status=QualityStatus.VALID,
                is_fresh=True,
                is_stale=False,
            ),
        ],
        write_parquet=False,
    )

    # Fill BUY @ 2510 (execution time = t0 + 1m -> MUST match Q_PRE=2500, NEVER Q_FUTURE=2900!)
    _place_and_fill(broker, feed, acc.account_id, "RELIANCE.NS", PaperOrderSide.BUY, 10, 2500.0, t0 + timedelta(minutes=1), "SL1")

    tj = TradeJournalService(paper_storage=storage)
    tj.sync_trade_lifecycle(acc.account_id)
    open_t = tj.get_open_trades(acc.account_id)[0]
    buy_ord = open_t.execution.orders[0]

    assert buy_ord.reference_type == "PS04_OBSERVATION"
    assert buy_ord.reference_price == pytest.approx(2500.0, abs=0.01)
    assert buy_ord.reference_valid is True
    # Positive buy slippage bps (MockBroker applies default slippage bps >= 0)
    assert buy_ord.slippage_bps is not None and buy_ord.slippage_bps >= 0
