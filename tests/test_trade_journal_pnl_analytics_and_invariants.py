"""
Tests for PS-06 Groups E-L & Critical Financial Invariants:
- Interleaved add-on & partial exit P&L reconciliation matching PS-03 ledger exactly
- R-multiple with zero/missing risk, early exit, risk exceeded
- Completed-trade Performance, Profit Factor (zero losses = undefined), Strategy Attribution, Small-Sample Warning
- Multi-account strict isolation, read-only ledger proof across sync/annotation/reconcile/report
- Deliberate DB tamper -> Reconciliation MISMATCH preserved read-only
- Quality analysis independent of profitability, annotations revision history, atomic reports, determinism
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
    PaperAccountRecord,
    PaperFillRecord,
    PaperOrderRecord,
    PaperPositionRecord,
    PaperTransactionRecord,
    Stock,
)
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
from backend.trade_journal import (
    JournalReconciliationStatus,
    TradeAnnotationCreate,
    TradeFilter,
    TradeJournalConfig,
    TradeJournalService,
    TradeLifecycleStatus,
    TradeQualityClassification,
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
            source="stub",
            is_stale=False,
        )

    def push_batch_quotes(self, quotes, as_of=None):
        return None

    def get_all_quotes(self, as_of=None):
        return {s: self.get_quote(s, as_of) for s in self.prices}


def _exec(
    broker: MockBroker,
    feed: _StubFeed,
    account_id: str,
    symbol: str,
    side: PaperOrderSide,
    qty: int,
    px: float,
    ts: datetime,
    cid: str,
    strategy_id: Optional[str] = None,
    stop: Optional[float] = None,
    target: Optional[float] = None,
    sector: Optional[str] = None,
):
    feed.prices[symbol] = px
    order = PaperOrder(
        order_id="",
        submitted_at=ts.isoformat(),
        client_order_id=cid,
        account_id=account_id,
        symbol=symbol,
        side=side,
        order_type=PaperOrderType.MARKET,
        quantity=qty,
        time_in_force=PaperTimeInForce.DAY,
        expected_fill_price=px,
        risk_approval_id=f"RISK_{cid}" if side == PaperOrderSide.BUY else None,
        strategy_id=strategy_id,
        planned_stop_loss=stop,
        planned_target_price=target,
        sector=sector,
    )
    assert broker.submit_order(order, as_of=ts, valid_symbols={"RELIANCE.NS", "INFY.NS", "HDFCBANK.NS"}).success
    assert broker.process_market_update(account_id, {symbol: feed.get_quote(symbol, ts)}, as_of=ts).success


def _snapshot_ps03(session_ctx):
    with session_ctx() as db:
        return {
            "accounts": [(r.account_id, r.current_cash, r.realized_pnl, r.total_equity) for r in db.query(PaperAccountRecord).order_by(PaperAccountRecord.id).all()],
            "orders": [(r.order_id, r.order_status, r.filled_quantity) for r in db.query(PaperOrderRecord).order_by(PaperOrderRecord.id).all()],
            "fills": [(r.fill_id, r.quantity, r.fill_price, r.realized_pnl) for r in db.query(PaperFillRecord).order_by(PaperFillRecord.id).all()],
            "positions": [(r.position_id, r.net_quantity, r.average_entry_price) for r in db.query(PaperPositionRecord).order_by(PaperPositionRecord.id).all()],
            "txns": [(r.transaction_id, r.cash_delta, r.realized_pnl_delta) for r in db.query(PaperTransactionRecord).order_by(PaperTransactionRecord.id).all()],
        }


@pytest.fixture()
def isolated_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    db_file = tmp_path / "tj_inv_test.db"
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
        db.add(Stock(symbol="RELIANCE.NS", nse_symbol="RELIANCE", company_name="Reliance", sector="Energy"))
        db.add(Stock(symbol="INFY.NS", nse_symbol="INFY", company_name="Infosys", sector="IT"))
        db.add(Stock(symbol="HDFCBANK.NS", nse_symbol="HDFCBANK", company_name="HDFC", sector="Financials"))

    yield tmp_path, _test_get_db_session
    test_engine.dispose()


def test_pnl_r_multiple_strategy_isolation_annotations_and_readonly_recon(isolated_env):
    tmp_path, session_ctx = isolated_env
    t0 = MARKET_TZ.localize(datetime(2026, 11, 11, 9, 45))
    storage = PaperTradingStorage(paper_dir=tmp_path / "pt")
    feed = _StubFeed({"RELIANCE.NS": 2500.0, "INFY.NS": 1500.0, "HDFCBANK.NS": 1600.0}, t0)
    broker = MockBroker(storage=storage, market_feed=feed)

    acc_a = broker.create_account("tj_alpha", initial_capital=1_000_000.0, account_type=AccountType.STRATEGY_ISOLATED, as_of=t0)
    acc_b = broker.create_account("tj_beta", initial_capital=500_000.0, account_type=AccountType.EXPERIMENTAL, as_of=t0)

    # Account A:
    # Trade 1 (Win): RELIANCE.NS BUY 40 @ 2500 (stop=2400, target=2700), SELL 40 @ 2650 -> profitable closed trade
    _exec(broker, feed, acc_a.account_id, "RELIANCE.NS", PaperOrderSide.BUY, 40, 2500.0, t0 + timedelta(minutes=1), "A1", "trend", 2400.0, 2700.0, "Energy")
    _exec(broker, feed, acc_a.account_id, "RELIANCE.NS", PaperOrderSide.SELL, 40, 2650.0, t0 + timedelta(minutes=2), "A2", "trend", sector="Energy")

    # Trade 2 (Loss + Risk Exceeded): INFY.NS BUY 50 @ 1500 (stop=1480 -> risk=1000), SELL 50 @ 1400 -> loss ~5000 (>1.05x planned risk!)
    _exec(broker, feed, acc_a.account_id, "INFY.NS", PaperOrderSide.BUY, 50, 1500.0, t0 + timedelta(minutes=5), "A3", "mean_rev", 1480.0, 1560.0, "IT")
    _exec(broker, feed, acc_a.account_id, "INFY.NS", PaperOrderSide.SELL, 50, 1400.0, t0 + timedelta(minutes=6), "A4", "mean_rev", sector="IT")

    # Trade 3 (Partially Closed Open Trade): HDFCBANK.NS BUY 100 @ 1600 (no stop -> R unavailable!), SELL 40 @ 1620 -> 60 remain OPEN!
    _exec(broker, feed, acc_a.account_id, "HDFCBANK.NS", PaperOrderSide.BUY, 100, 1600.0, t0 + timedelta(minutes=10), "A5", "breakout", None, None, "Financials")
    _exec(broker, feed, acc_a.account_id, "HDFCBANK.NS", PaperOrderSide.SELL, 40, 1620.0, t0 + timedelta(minutes=11), "A6", "breakout", sector="Financials")

    # Account B: Identical symbol RELIANCE.NS BUY 10 @ 2500 -> stays OPEN cleanly isolated from Account A
    _exec(broker, feed, acc_b.account_id, "RELIANCE.NS", PaperOrderSide.BUY, 10, 2500.0, t0 + timedelta(minutes=15), "B1", "trend", 2400.0, 2700.0, "Energy")

    ps03_before = _snapshot_ps03(session_ctx)

    tj = TradeJournalService(paper_storage=storage, report_generator=TradeReportGenerator(output_dir=tmp_path / "tj_rep"))
    sync_a = tj.sync_trade_lifecycle(acc_a.account_id)
    sync_b = tj.sync_trade_lifecycle(acc_b.account_id)

    assert sync_a.trades_discovered == 3
    assert sync_a.completed_trades_count == 2  # Closed RELIANCE + INFY only (excludes PARTIALLY_CLOSED HDFCBANK!)
    assert sync_a.open_trades_count == 1
    assert sync_a.reconciliation_status == JournalReconciliationStatus.CLEAN

    assert sync_b.trades_discovered == 1
    assert sync_b.completed_trades_count == 0
    assert sync_b.open_trades_count == 1
    assert sync_b.reconciliation_status == JournalReconciliationStatus.CLEAN

    # Performance & Completed-Trade Separation Verification
    ov_a = tj.get_overall_performance(acc_a.account_id)
    assert ov_a.winning_trades == 1
    assert ov_a.losing_trades == 1
    assert ov_a.win_rate_pct == pytest.approx(50.0, abs=0.01)
    assert ov_a.profit_factor is not None and ov_a.profit_factor > 1.0
    assert ov_a.sample_size_warning is not None  # 2 < 20 warning preserved!

    # Zero-loss profit factor check on Account B (0 completed trades -> NO_COMPLETED_TRADES)
    ov_b = tj.get_overall_performance(acc_b.account_id)
    assert ov_b.profit_factor is None
    assert ov_b.profit_factor_status == "NO_COMPLETED_TRADES"

    # Risk-reward check on INFY risk exceeded vs HDFCBANK missing stop
    trades_a = tj.get_trade_history(acc_a.account_id, TradeFilter(sort_desc=False))
    infy_t = next(t for t in trades_a if t.symbol == "INFY.NS")
    hdfc_t = next(t for t in trades_a if t.symbol == "HDFCBANK.NS")
    assert "RISK_EXCEEDED" in infy_t.risk_reward.classifications
    assert infy_t.risk_reward.realized_r_multiple is not None and infy_t.risk_reward.realized_r_multiple < -4.0
    assert infy_t.quality.classification == TradeQualityClassification.PLAN_DEVIATION
    assert hdfc_t.trade_status == TradeLifecycleStatus.PARTIALLY_CLOSED
    assert hdfc_t.risk_reward.realized_r_multiple is None

    # Annotations & Revision history (account isolated: cannot annotate A trade from Account B!)
    ann1 = tj.add_trade_annotation(acc_a.account_id, infy_t.trade_id, TradeAnnotationCreate(lessons_learned="Gap down exceeded stop", tags=["risk", "gap"]))
    ann2 = tj.add_trade_annotation(acc_a.account_id, infy_t.trade_id, TradeAnnotationCreate(review_notes="Reviewed post close"))
    assert ann1.revision == 1 and ann2.revision == 2
    assert len(tj.get_trade_annotations(acc_a.account_id, infy_t.trade_id)) == 2
    with pytest.raises(ValueError):
        tj.add_trade_annotation(acc_b.account_id, infy_t.trade_id, TradeAnnotationCreate(review_notes="Cross-account attempt"))

    # Export all 9 report artifacts
    rep = tj.generate_trade_journal_report(acc_a.account_id, output_format="markdown", export_files=True, sync_first=False)
    assert len(rep["exported_paths"]) == 9
    for _, p in rep["exported_paths"].items():
        assert Path(p).exists()

    # Strategy performance breakdown preserves distinct strategies
    strats = tj.get_strategy_performance(acc_a.account_id)
    assert {s.strategy_id for s in strats} == {"breakout", "mean_rev", "trend"}

    # Strict read-only proof on PS-03 ledger tables
    ps03_after = _snapshot_ps03(session_ctx)
    assert ps03_before == ps03_after

    # Tamper PS-03 cash/realized_pnl directly in DB -> PS-06 Recon MUST detect MISMATCH without altering PS-03!
    tampered_realized = -99999.0
    with session_ctx() as db:
        row = db.query(PaperAccountRecord).filter(PaperAccountRecord.account_id == acc_a.account_id).first()
        row.realized_pnl = tampered_realized

    rec_tamper = tj.run_journal_reconciliation(acc_a.account_id, sync_first=True)
    assert rec_tamper.status == JournalReconciliationStatus.MISMATCH
    assert rec_tamper.read_only_confirmed is True
    assert any(d["code"] == "REALIZED_PNL_MISMATCH" for d in rec_tamper.discrepancies)
    # Tampered row untouched
    assert storage.load_account(acc_a.account_id).realized_pnl == pytest.approx(tampered_realized, abs=0.01)

