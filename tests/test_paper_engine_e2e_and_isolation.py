"""
Offline End-to-End Integration, Execution Modes (SIGNAL_ONLY default vs confirmed
AUTOMATED_PAPER), Idempotency, and Report Generation Tests for PS-03.
"""

from contextlib import contextmanager
from datetime import datetime, timedelta
import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker

import backend.database.connection as db_conn
from backend.database.models import Base
from backend.paper_trading.broker.mock_broker import MockBroker
from backend.paper_trading.config.paper_config import PaperAccountConfig, PaperExecutionConfig, PaperExecutionMode
from backend.paper_trading.market.market_feed_adapter import MarketFeedAdapter
from backend.paper_trading.orchestration.paper_trading_engine import PaperTradingEngine
from backend.paper_trading.schemas.account_schema import AccountType
from backend.paper_trading.schemas.fill_schema import MarketQuote
from backend.paper_trading.schemas.order_schema import PaperOrderSide, PaperOrderStatus, PaperOrderType
from backend.paper_trading.services.paper_trading_service import PaperTradingService
from backend.paper_trading.storage.paper_trading_storage import PaperTradingStorage
from backend.risk.risk_config import RiskConfig
from backend.risk.schemas.risk_schema import RiskDecision, RiskDecisionType
from backend.strategy.schemas.signal_schema import SignalType, StrategySignal, TradeDirection
from backend.strategy.schemas.strategy_schema import StrategyBatchOutput
from backend.strategy.schemas.trade_plan_schema import PlanStatus, TradePlan
from backend.trading.trading_schema import FinalTradeProposal, TradingPipelineResult
from backend.utils.helpers import MARKET_TZ
from backend.watchlist.schemas.watchlist_schema import MarketRegimeType


@pytest.fixture()
def isolated_paper_db(tmp_path, monkeypatch):
    db_file = tmp_path / "test_paper_e2e.db"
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
    return MARKET_TZ.localize(datetime(2026, 11, 10, 10, 30, 0)) + timedelta(minutes=mins)


def _fake_pipeline_result(t_date: str = "2026-11-10") -> TradingPipelineResult:
    plan = TradePlan(
        trade_plan_id="PLAN_SYNTH_RELIANCE",
        signal_id="SIG_SYNTH_RELIANCE",
        watchlist_id="WL_SYNTH_01",
        symbol="RELIANCE.NS",
        company_name="Reliance Industries",
        sector="Energy",
        strategy_id="pullback",
        strategy_name="Pullback",
        strategy_version="1.0",
        direction=TradeDirection.LONG,
        reference_price=1300.0,
        entry_price=1300.0,
        stop_loss=1250.0,
        target_price=1400.0,
        quantity=50,
        risk_per_share=50.0,
        potential_reward_per_share=100.0,
        reward_risk_ratio=2.0,
        capital_required=65_000.0,
        market_regime="BULLISH",
        created_at=f"{t_date}T09:00:00+05:30",
        trading_date=t_date,
        strategy_config_hash="STRAT_HASH",
        plan_status=PlanStatus.VALID,
    )
    dec = RiskDecision(
        risk_decision_id="RDEC_SYNTH_01",
        trade_plan_id=plan.trade_plan_id,
        symbol="RELIANCE.NS",
        decision=RiskDecisionType.APPROVED,
        approved_quantity=50,
        approved_capital=65_000.0,
        risk_amount=2_500.0,
        risk_percentage=0.25,
        portfolio_exposure=6.5,
        sector_exposure=6.5,
        evaluated_at=f"{t_date}T09:05:00+05:30",
        risk_config_version="v1.0",
        risk_config_hash="RISK_HASH",
        explanation="Approved inside limits",
    )
    sig = StrategySignal(
        signal_id="SIG_SYNTH_RELIANCE",
        watchlist_id="WL_SYNTH_01",
        symbol="RELIANCE.NS",
        strategy_id="pullback",
        strategy_name="Pullback",
        strategy_version="1.0",
        signal_type=SignalType.LONG_ENTRY,
        direction=TradeDirection.LONG,
        signal_strength=80.0,
        confidence=0.80,
        market_regime="BULLISH",
        reference_price=1300.0,
        signal_timestamp=f"{t_date}T09:00:00+05:30",
        evaluation_date=t_date,
    )
    batch = StrategyBatchOutput(
        run_id="TRD_SYNTH",
        watchlist_id="WL_SYNTH_01",
        trading_date=t_date,
        universe="NIFTY_50",
        market_regime=MarketRegimeType.BULLISH,
        strategy_config_hash="STRAT_HASH",
        evaluated_at=f"{t_date}T09:00:00+05:30",
        candidates_evaluated=1,
        strategy_qualified_count=1,
        valid_signals_count=1,
        valid_plans_count=1,
        valid_trade_plans=[plan],
    )
    from backend.risk.schemas.risk_schema import PortfolioState
    port = PortfolioState(account_equity=1_000_000.0, available_capital=1_000_000.0, trading_date=t_date)
    return TradingPipelineResult(
        run_id="TRD_SYNTH",
        watchlist_id="WL_SYNTH_01",
        trading_date=t_date,
        universe="NIFTY_50",
        market_regime=MarketRegimeType.BULLISH,
        strategy_config_hash="STRAT_HASH",
        risk_config_hash="RISK_HASH",
        risk_profile="BALANCED",
        evaluated_at=f"{t_date}T09:05:00+05:30",
        candidates_evaluated=1,
        strategy_qualified_count=1,
        valid_signals_count=1,
        valid_plans_count=1,
        approved_count=1,
        rejected_count=0,
        status="COMPLETED",
        strategy_batch=batch,
        final_proposals=[FinalTradeProposal(trade_plan=plan, risk_decision=dec, is_risk_approved=True)],
        initial_portfolio=port,
        projected_portfolio=port,
    )


def test_signal_only_default_automated_confirm_gate_idempotency_and_e2e_workflow(isolated_paper_db, monkeypatch):
    storage = PaperTradingStorage(paper_dir=isolated_paper_db)
    feed = MarketFeedAdapter()
    broker = MockBroker(storage=storage, market_feed=feed)
    engine = PaperTradingEngine(broker=broker)
    svc = PaperTradingService(broker=broker, engine=engine)

    t0 = _open_dt(0)
    feed.subscribe_universe(["RELIANCE.NS"])
    feed.push_quote(
        MarketQuote(
            symbol="RELIANCE.NS", last_price=1300.0, open_price=1300.0, high_price=1310.0, low_price=1295.0,
            traded_volume=600.0, timestamp=t0.isoformat(), source="SYNTH_E2E", is_stale=False,
        ),
        as_of=t0,
    )

    cfg = PaperAccountConfig(
        initial_capital=1_000_000.0,
        execution_config=PaperExecutionConfig(max_volume_participation_rate=0.05, allow_partial_fills=True),  # 5% * 600 = 30 shares max/tick
        risk_config=RiskConfig.from_profile("BALANCED", starting_paper_capital=1_000_000.0),
    )
    acc = broker.create_account("e2e_paper", initial_capital=1_000_000.0, account_type=AccountType.DEFAULT, config=cfg, as_of=t0)

    # Monkeypatch TradingOrchestrator.run_pipeline cleanly to return our deterministic TradePlan+RiskDecision
    monkeypatch.setattr("backend.trading.trading_orchestrator.TradingOrchestrator.run_pipeline", lambda *a, **k: _fake_pipeline_result("2026-11-10"))

    # 1. Default mode is SIGNAL_ONLY: records signal & risk decision, ZERO orders placed!
    assert engine.config.default_execution_mode == PaperExecutionMode.SIGNAL_ONLY
    s_sig = svc.start_trading(acc.account_id, mode=PaperExecutionMode.SIGNAL_ONLY, refresh_feed=False, as_of=t0)
    assert s_sig["execution_mode"] == "SIGNAL_ONLY"
    cyc_sig = svc.run_cycle(acc.account_id, trading_date="2026-11-10", mode=PaperExecutionMode.SIGNAL_ONLY, as_of=t0)
    assert cyc_sig["signals_saved"] == 1
    assert cyc_sig["orders_submitted"] == 0
    assert len(broker.get_order_history(acc.account_id)) == 0
    svc.stop_trading(acc.account_id)

    # 2. AUTOMATED_PAPER strictly requires confirm_automated=True
    with pytest.raises(PermissionError):
        svc.start_trading(acc.account_id, mode=PaperExecutionMode.AUTOMATED_PAPER, confirm_automated=False, refresh_feed=False, as_of=t0)

    # 3. Create fresh account for full AUTOMATED_PAPER E2E flow (partial fill -> final fill -> snapshot -> report)
    acc2 = broker.create_account("e2e_auto", initial_capital=1_000_000.0, config=cfg, as_of=t0)
    svc.start_trading(acc2.account_id, mode=PaperExecutionMode.AUTOMATED_PAPER, confirm_automated=True, refresh_feed=False, as_of=t0)
    cyc1 = svc.run_cycle(acc2.account_id, trading_date="2026-11-10", mode=PaperExecutionMode.AUTOMATED_PAPER, confirm_automated=True, as_of=t0)
    assert cyc1["orders_submitted"] == 1
    oid = cyc1["submitted_order_ids"][0]

    # Duplicate signal protection: running cycle again on same plan generates 0 duplicate orders!
    cyc2 = svc.run_cycle(acc2.account_id, trading_date="2026-11-10", mode=PaperExecutionMode.AUTOMATED_PAPER, confirm_automated=True, as_of=t0)
    assert cyc2["orders_submitted"] == 0 and cyc2["duplicates_skipped"] == 1

    # Partial Fill #1 (30 of 50 shares filled)
    t1 = _open_dt(2)
    tick1 = svc.process_quotes(
        acc2.account_id,
        {"RELIANCE.NS": MarketQuote(symbol="RELIANCE.NS", last_price=1300.0, traded_volume=600.0, timestamp=t1.isoformat(), source="SYNTH_E2E")},
        as_of=t1,
    )
    assert len(tick1.fills) == 1 and tick1.fills[0].quantity == 30
    assert broker.get_order_status(acc2.account_id, oid).order_status == PaperOrderStatus.PARTIALLY_FILLED

    # Final Fill #2 (remaining 20 shares filled)
    t2 = _open_dt(4)
    tick2 = svc.process_quotes(
        acc2.account_id,
        {"RELIANCE.NS": MarketQuote(symbol="RELIANCE.NS", last_price=1310.0, traded_volume=1000.0, timestamp=t2.isoformat(), source="SYNTH_E2E")},
        as_of=t2,
    )
    assert len(tick2.fills) == 1 and tick2.fills[0].quantity == 20
    assert broker.get_order_status(acc2.account_id, oid).order_status == PaperOrderStatus.FILLED
    pos = broker.get_positions(acc2.account_id)[0]
    assert pos.net_quantity == 50

    # Generate Markdown, JSON, CSV reports + Reconciliation
    md = svc.generate_daily_report(acc2.account_id, output_format="markdown")
    csv_txt = svc.generate_daily_report(acc2.account_id, output_format="csv")
    json_txt = svc.generate_daily_report(acc2.account_id, output_format="json")
    assert "e2e_auto" in md and "RELIANCE.NS" in md
    assert "RELIANCE.NS" in csv_txt
    assert "cumulative_return_pct" in json_txt
    assert svc.reconcile(acc2.account_id).status == "CLEAN"
