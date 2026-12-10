"""
Core unit & financial-invariant tests for PS-05 Portfolio Monitoring Engine:
- Config validation & deterministic hashing
- Empty portfolio, fresh/delayed/stale/market-closed/missing-price valuation
- PS-03 fill/partial-sell accounting invariant parity (MockBroker + PnLService)
- Exposure, UNKNOWN sector handling, HHI & concentration breaches
- Drawdown tracking, risk utilization & read-only tamper reconciliation
"""

from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path
from typing import Dict, Optional

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from backend.database.models import Base, PaperAccountRecord, Stock
from backend.market_feed.config.feed_config import DataMode, QualityStatus
from backend.market_feed.schemas.quote_schema import NormalizedQuote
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
    AlertCategory,
    PortfolioMonitoringConfig,
    PortfolioMonitoringService,
    PositionMonitorStatus,
    ReconciliationStatus,
    RiskLevel,
    ValuationStatus,
)
from backend.portfolio_monitoring.reporting.portfolio_report import PortfolioReportGenerator
from backend.utils.helpers import MARKET_TZ


class _StubBrokerFeed:
    """Minimal offline quote provider for PS-03 MockBroker test fills."""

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


def _submit(
    broker: MockBroker,
    feed: _StubBrokerFeed,
    account_id: str,
    symbol: str,
    side: PaperOrderSide,
    qty: int,
    price: float,
    ts: datetime,
    client_id: str,
    strategy_id: Optional[str] = None,
    sector: Optional[str] = None,
):
    order = PaperOrder(
        order_id="",
        submitted_at=ts.isoformat(),
        client_order_id=client_id,
        account_id=account_id,
        symbol=symbol,
        side=side,
        order_type=PaperOrderType.MARKET,
        quantity=qty,
        time_in_force=PaperTimeInForce.DAY,
        expected_fill_price=price,
        risk_approval_id=f"RISK_{client_id}" if side == PaperOrderSide.BUY else None,
        strategy_id=strategy_id,
        sector=sector,
    )
    resp = broker.submit_order(order, as_of=ts, valid_symbols={"RELIANCE.NS", "TCS.NS", "INFY.NS"})
    assert resp.success, resp.message
    fill_resp = broker.process_market_update(account_id, {symbol: feed.get_quote(symbol, ts)}, as_of=ts)
    assert fill_resp.success, fill_resp.message
    return fill_resp


@pytest.fixture()
def isolated_pm_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    db_file = tmp_path / "pm_core_test.db"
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

    # Seed Stock rows: RELIANCE.NS with sector, TCS.NS with missing sector (None)
    with _test_get_db_session() as db:
        db.add(Stock(symbol="RELIANCE.NS", nse_symbol="RELIANCE", company_name="Reliance Industries", sector="Energy", industry="Oil & Gas"))
        db.add(Stock(symbol="TCS.NS", nse_symbol="TCS", company_name="TCS", sector=None, industry="IT Services"))
        db.add(Stock(symbol="INFY.NS", nse_symbol="INFY", company_name="Infosys", sector="IT", industry="IT Services"))

    yield tmp_path, _test_get_db_session
    test_engine.dispose()


def _make_quote(
    symbol: str,
    price: float,
    ts: datetime,
    prev_close: Optional[float] = None,
    mode: DataMode = DataMode.DELAYED,
    qual: QualityStatus = QualityStatus.VALID,
    is_stale: bool = False,
) -> NormalizedQuote:
    return NormalizedQuote(
        observation_id=f"OBS_{symbol}_{int(ts.timestamp())}",
        symbol=symbol,
        canonical_symbol=symbol.replace(".NS", ""),
        original_provider_symbol=symbol,
        last_price=price,
        open=price,
        high=price * 1.01,
        low=price * 0.99,
        previous_close=prev_close,
        traded_volume=10000,
        cumulative_volume=100000,
        volume_available=True,
        event_timestamp=ts.isoformat(),
        provider_timestamp=ts.isoformat(),
        received_timestamp=ts.isoformat(),
        processed_timestamp=ts.isoformat(),
        provider="mock_test_feed",
        data_mode=mode,
        quality_status=qual,
        is_fresh=(not is_stale and qual == QualityStatus.VALID and mode == DataMode.REALTIME),
        is_delayed=(mode == DataMode.DELAYED),
        is_stale=is_stale,
        freshness_seconds=0.0 if not is_stale else 7200.0,
    )


def test_config_validation_and_deterministic_hash():
    cfg1 = PortfolioMonitoringConfig(risk_profile="BALANCED")
    cfg2 = PortfolioMonitoringConfig(risk_profile="BALANCED")
    assert cfg1.compute_hash() == cfg2.compute_hash()

    with pytest.raises(ValueError):
        PortfolioMonitoringConfig.model_validate({"valuation": {"stale_warning_seconds": 600, "stale_critical_seconds": 100}})
    with pytest.raises(ValueError):
        PortfolioMonitoringConfig.model_validate({"concentration": {"min_cash_warning_pct": 5.0, "min_cash_critical_pct": 10.0}})


def test_empty_portfolio_and_accounting_invariant_with_trades(isolated_pm_env):
    tmp_path, _ = isolated_pm_env
    t0 = MARKET_TZ.localize(datetime(2026, 11, 11, 10, 30))
    storage = PaperTradingStorage(paper_dir=tmp_path / "pt")
    feed = _StubBrokerFeed({"RELIANCE.NS": 2500.0, "TCS.NS": 4000.0}, t0)
    broker = MockBroker(storage=storage, market_feed=feed)
    acc = broker.create_account(
        "pm_unit_acc",
        initial_capital=1_000_000.0,
        account_type=AccountType.EXPERIMENTAL,
        config=PaperAccountConfig(initial_capital=1_000_000.0),
        as_of=t0,
    )

    pm = PortfolioMonitoringService(
        paper_storage=storage,
        report_generator=PortfolioReportGenerator(output_dir=tmp_path / "pm_reports"),
    )

    # Empty cash-only portfolio
    empty_res = pm.run_monitoring_cycle(account_id_or_name=acc.account_id, as_of=t0)
    assert empty_res.valuation.valuation_status == ValuationStatus.EMPTY_PORTFOLIO
    assert empty_res.valuation.total_equity == pytest.approx(1_000_000.0, abs=0.01)
    assert empty_res.pnl.accounting_invariant_ok is True
    assert empty_res.reconciliation.status == ReconciliationStatus.CLEAN
    assert empty_res.concentration.cash_pct == pytest.approx(100.0, abs=0.01)

    # Execute BUY RELIANCE.NS x 100 @ 2500, BUY TCS.NS x 20 @ 4000, partial SELL 40 RELIANCE.NS @ 2600
    _submit(broker, feed, acc.account_id, "RELIANCE.NS", PaperOrderSide.BUY, 100, 2500.0, t0 + timedelta(seconds=10), "CID_1", "TREND_V1", "Energy")
    _submit(broker, feed, acc.account_id, "TCS.NS", PaperOrderSide.BUY, 20, 4000.0, t0 + timedelta(seconds=20), "CID_2", "MOMENTUM_V1", None)
    feed.prices["RELIANCE.NS"] = 2600.0
    _submit(broker, feed, acc.account_id, "RELIANCE.NS", PaperOrderSide.SELL, 40, 2600.0, t0 + timedelta(seconds=30), "CID_3", "TREND_V1", "Energy")

    t1 = MARKET_TZ.localize(datetime(2026, 11, 11, 11, 0))
    quotes = {
        "RELIANCE.NS": _make_quote("RELIANCE.NS", 2650.0, t1, prev_close=2550.0, mode=DataMode.REALTIME),
        "TCS.NS": _make_quote("TCS.NS", 3900.0, t1, prev_close=4000.0, mode=DataMode.REALTIME),
    }
    res = pm.run_monitoring_cycle(account_id_or_name=acc.account_id, quote_overrides=quotes, as_of=t1)

    assert res.valuation.valuation_status == ValuationStatus.COMPLETE_FRESH
    assert res.valuation.valuation_complete is True
    assert res.valuation.is_provisional is False
    assert res.pnl.accounting_invariant_ok is True
    assert res.pnl.accounting_invariant_diff_inr <= 0.05
    assert res.reconciliation.status == ReconciliationStatus.CLEAN
    assert res.reconciliation.read_only_confirmed is True

    # Exposure & missing sector verification (TCS.NS must map to UNKNOWN, NOT industry)
    sec_names = {s.sector for s in res.exposure.sectors}
    assert "Energy" in sec_names
    assert "UNKNOWN" in sec_names
    assert "IT Services" not in sec_names


def test_stale_market_closed_and_missing_price_integrity(isolated_pm_env):
    tmp_path, _ = isolated_pm_env
    t_fill = MARKET_TZ.localize(datetime(2026, 11, 11, 10, 0))
    storage = PaperTradingStorage(paper_dir=tmp_path / "pt")
    feed = _StubBrokerFeed({"RELIANCE.NS": 2500.0, "INFY.NS": 1500.0}, t_fill)
    broker = MockBroker(storage=storage, market_feed=feed)
    acc = broker.create_account(
        "pm_val_acc",
        initial_capital=500_000.0,
        config=PaperAccountConfig(initial_capital=500_000.0),
        as_of=t_fill,
    )
    _submit(broker, feed, acc.account_id, "RELIANCE.NS", PaperOrderSide.BUY, 50, 2500.0, t_fill + timedelta(seconds=5), "V1", "S1", "Energy")
    _submit(broker, feed, acc.account_id, "INFY.NS", PaperOrderSide.BUY, 50, 1500.0, t_fill + timedelta(seconds=10), "V2", "S1", "IT")
    pm = PortfolioMonitoringService(paper_storage=storage)

    # Case 1: Missing price for INFY.NS -> NEVER invent 0.0; total_equity MUST be None
    t_open = MARKET_TZ.localize(datetime(2026, 11, 11, 11, 15))
    res_missing = pm.run_monitoring_cycle(
        account_id_or_name=acc.account_id,
        quote_overrides={"RELIANCE.NS": _make_quote("RELIANCE.NS", 2520.0, t_open, mode=DataMode.REALTIME)},
        as_of=t_open,
    )
    assert res_missing.valuation.valuation_status == ValuationStatus.UNAVAILABLE
    assert res_missing.valuation.valuation_complete is False
    assert res_missing.valuation.total_equity is None
    assert res_missing.pnl.unrealized_pnl is None
    assert res_missing.pnl.total_pnl is None
    infy = [p for p in res_missing.positions if p.symbol == "INFY.NS"][0]
    assert infy.status == PositionMonitorStatus.PRICE_MISSING
    assert infy.current_price is None
    assert infy.market_value is None
    assert any(a.alert_type == "MISSING_OR_INVALID_POSITION_PRICE" for a in res_missing.active_alerts)

    # Case 2: Partially stale during live market hours
    t_old = MARKET_TZ.localize(datetime(2026, 11, 11, 9, 20))
    res_partial_stale = pm.run_monitoring_cycle(
        account_id_or_name=acc.account_id,
        quote_overrides={
            "RELIANCE.NS": _make_quote("RELIANCE.NS", 2520.0, t_open, mode=DataMode.REALTIME),
            "INFY.NS": _make_quote("INFY.NS", 1490.0, t_old, mode=DataMode.DELAYED, is_stale=True),
        },
        as_of=t_open,
    )
    assert res_partial_stale.valuation.valuation_status == ValuationStatus.PARTIALLY_STALE
    assert res_partial_stale.valuation.is_provisional is True
    assert res_partial_stale.valuation.stale_positions_count == 1
    assert any(a.alert_type == "STALE_MARKET_FEED" for a in res_partial_stale.active_alerts)

    # Case 3: Post-market closed NSE hours with today's 15:30 close -> MARKET_CLOSED, NOT feed outage alert
    t_close = MARKET_TZ.localize(datetime(2026, 11, 11, 15, 30))
    t_after = MARKET_TZ.localize(datetime(2026, 11, 11, 18, 0))
    res_closed = pm.run_monitoring_cycle(
        account_id_or_name=acc.account_id,
        quote_overrides={
            "RELIANCE.NS": _make_quote("RELIANCE.NS", 2520.0, t_close, mode=DataMode.END_OF_DAY),
            "INFY.NS": _make_quote("INFY.NS", 1510.0, t_close, mode=DataMode.END_OF_DAY),
        },
        as_of=t_after,
    )
    assert res_closed.valuation.valuation_status == ValuationStatus.MARKET_CLOSED
    assert res_closed.valuation.is_market_closed is True
    assert not any(a.alert_type == "STALE_MARKET_FEED" for a in res_closed.active_alerts)


def test_drawdown_concentration_risk_and_readonly_tamper_reconciliation(isolated_pm_env):
    tmp_path, session_ctx = isolated_pm_env
    t_fill = MARKET_TZ.localize(datetime(2026, 11, 11, 9, 45))
    storage = PaperTradingStorage(paper_dir=tmp_path / "pt")
    feed = _StubBrokerFeed({"RELIANCE.NS": 2500.0}, t_fill)
    broker = MockBroker(storage=storage, market_feed=feed)
    acc = broker.create_account(
        "pm_dd_acc",
        initial_capital=1_000_000.0,
        config=PaperAccountConfig(initial_capital=1_000_000.0),
        as_of=t_fill,
    )
    # Large single concentrated position (~25% of equity)
    _submit(broker, feed, acc.account_id, "RELIANCE.NS", PaperOrderSide.BUY, 100, 2500.0, t_fill, "D1", "BREAKOUT_V1", "Energy")

    pm = PortfolioMonitoringService(paper_storage=storage)

    # Peak snapshot at +₹30,000 gain
    t1 = MARKET_TZ.localize(datetime(2026, 11, 11, 10, 0))
    res1 = pm.run_monitoring_cycle(
        account_id_or_name=acc.account_id,
        quote_overrides={"RELIANCE.NS": _make_quote("RELIANCE.NS", 2800.0, t1, mode=DataMode.REALTIME)},
        as_of=t1,
    )
    assert res1.concentration.hhi_invested == pytest.approx(10000.0, abs=0.1)
    assert res1.concentration.largest_position_pct > 15.0
    assert res1.risk_utilization.overall_risk_level == RiskLevel.CRITICAL

    # Sharp drop causing > 5% drawdown from running peak
    t2 = MARKET_TZ.localize(datetime(2026, 11, 11, 11, 30))
    res2 = pm.run_monitoring_cycle(
        account_id_or_name=acc.account_id,
        quote_overrides={"RELIANCE.NS": _make_quote("RELIANCE.NS", 2000.0, t2, mode=DataMode.REALTIME)},
        as_of=t2,
    )
    assert res2.drawdown.current_drawdown_pct > 5.0
    assert res2.drawdown.risk_level == RiskLevel.CRITICAL
    assert any(a.category == AlertCategory.DRAWDOWN for a in res2.active_alerts)

    # Corrupt current_cash directly in DB -> verify PS-05 detects MISMATCH & DOES NOT auto-repair!
    tampered_cash = 123_456.78
    with session_ctx() as db:
        row = db.query(PaperAccountRecord).filter(PaperAccountRecord.account_id == acc.account_id).first()
        row.current_cash = tampered_cash

    t3 = MARKET_TZ.localize(datetime(2026, 11, 11, 12, 0))
    res3 = pm.run_monitoring_cycle(
        account_id_or_name=acc.account_id,
        quote_overrides={"RELIANCE.NS": _make_quote("RELIANCE.NS", 2000.0, t3, mode=DataMode.REALTIME)},
        as_of=t3,
    )
    assert res3.reconciliation.status == ReconciliationStatus.MISMATCH
    assert res3.reconciliation.read_only_confirmed is True
    assert any(a.category == AlertCategory.RECONCILIATION for a in res3.active_alerts)

    # Prove zero mutation to PS-03 ledger (tampered cash preserved intact as evidence!)
    reloaded = storage.load_account(acc.account_id)
    assert reloaded.current_cash == pytest.approx(tampered_cash, abs=0.001)
