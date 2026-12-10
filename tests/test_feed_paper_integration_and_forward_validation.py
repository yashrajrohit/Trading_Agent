"""
Offline End-to-End Integration, PS-03 Paper Trading Bridge Safety, Duplicate/Out-of-Order
Protection, and No-Look-Ahead Forward Validation Tests for PS-04.
"""

from contextlib import contextmanager
from datetime import datetime, timedelta
from typing import Dict, List
import pandas as pd
import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker

import backend.database.connection as db_conn
from backend.database.models import Base
from backend.market_feed.analytics.feed_analytics import FeedAnalytics
from backend.market_feed.config.feed_config import DataMode, MarketFeedConfig, ProviderConfig
from backend.market_feed.core.feed_coordinator import FeedCoordinator
from backend.market_feed.core.symbol_resolver import SymbolResolver
from backend.market_feed.integration.paper_trading_adapter import PaperTradingFeedBridge
from backend.market_feed.providers.base_provider import BaseMarketFeedProvider
from backend.market_feed.providers.provider_registry import ProviderRegistry
from backend.market_feed.reporting.feed_report_generator import FeedReportGenerator
from backend.market_feed.schemas.quote_schema import ProviderCapabilities, RawProviderQuote
from backend.market_feed.services.forward_validation_service import ForwardValidationService
from backend.market_feed.storage.forward_data_recorder import ForwardDataRecorder
from backend.paper_trading.broker.mock_broker import MockBroker
from backend.paper_trading.market.market_feed_adapter import MarketFeedAdapter
from backend.paper_trading.orchestration.paper_trading_engine import PaperTradingEngine
from backend.paper_trading.services.paper_trading_service import PaperTradingService
from backend.paper_trading.storage.paper_trading_storage import PaperTradingStorage
from backend.risk.risk_config import RiskConfig
from backend.risk.schemas.risk_schema import PortfolioState, RiskDecision, RiskDecisionType
from backend.schemas.company_schema import StockSchema
from backend.strategy.schemas.signal_schema import SignalType, StrategySignal, TradeDirection
from backend.strategy.schemas.strategy_schema import StrategyBatchOutput
from backend.strategy.schemas.trade_plan_schema import PlanStatus, TradePlan
from backend.trading.trading_schema import FinalTradeProposal, TradingPipelineResult
from backend.utils.helpers import MARKET_TZ
from backend.watchlist.schemas.watchlist_schema import MarketRegimeType


@pytest.fixture()
def isolated_ps04_ps03_db(tmp_path, monkeypatch):
    db_file = tmp_path / "test_feed_e2e.db"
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
    monkeypatch.setattr("backend.market_feed.storage.forward_data_recorder.get_db_session", _tmp_session)
    monkeypatch.setattr("backend.paper_trading.storage.paper_trading_storage.get_db_session", _tmp_session)
    return tmp_path


class _MockMDS:
    def get_constituents(self, index_name=None):
        return [StockSchema(symbol="RELIANCE.NS", nse_symbol="RELIANCE", company_name="Reliance", is_active=True)]
    def get_active_symbols(self):
        return ["RELIANCE.NS"]


class _SyntheticFeedProvider(BaseMarketFeedProvider):
    def __init__(self, quote_map_fn):
        super().__init__(ProviderConfig(provider_name="synth_feed"))
        self._fn = quote_map_fn

    @property
    def capabilities(self) -> ProviderCapabilities:
        return ProviderCapabilities(provider_name="synth_feed", data_mode=DataMode.DELAYED, supports_delayed_quote=True)

    def connect(self) -> bool:
        self._connected = True
        return True

    def disconnect(self) -> None:
        self._connected = False

    def get_supported_symbols(self) -> List[str]:
        return ["RELIANCE.NS"]

    def get_quotes(self, symbols: List[str]) -> Dict[str, RawProviderQuote]:
        self.record_success(5.0)
        return self._fn(symbols)

    def get_ohlcv(self, symbol: str, interval: str = "1d", start=None, end=None) -> pd.DataFrame:
        return pd.DataFrame()


def _fake_pipe(t_date: str = "2026-11-10") -> TradingPipelineResult:
    plan = TradePlan(
        trade_plan_id="PLAN_E2E_REL", signal_id="SIG_E2E_REL", watchlist_id="WL_E2E",
        symbol="RELIANCE.NS", sector="Energy", strategy_id="pullback", strategy_name="Pullback",
        strategy_version="1.0", direction=TradeDirection.LONG, reference_price=1400.0,
        entry_price=1400.0, stop_loss=1350.0, target_price=1500.0, quantity=50,
        risk_per_share=50.0, potential_reward_per_share=100.0, reward_risk_ratio=2.0,
        capital_required=70_000.0, market_regime="BULLISH", created_at=f"{t_date}T10:30:00+05:30",
        trading_date=t_date, strategy_config_hash="CFG1", plan_status=PlanStatus.VALID,
    )
    dec = RiskDecision(
        risk_decision_id="RDEC_E2E_01", trade_plan_id=plan.trade_plan_id, symbol="RELIANCE.NS",
        decision=RiskDecisionType.APPROVED, approved_quantity=50, approved_capital=70_000.0,
        risk_amount=2500.0, risk_percentage=0.25, portfolio_exposure=7.0, sector_exposure=7.0,
        evaluated_at=f"{t_date}T10:30:00+05:30", risk_config_version="v1.0", risk_config_hash="RCFG1",
    )
    batch = StrategyBatchOutput(
        run_id="TRD_E2E", watchlist_id="WL_E2E", trading_date=t_date, universe="NIFTY_50",
        market_regime=MarketRegimeType.BULLISH, strategy_config_hash="CFG1",
        evaluated_at=f"{t_date}T10:30:00+05:30", candidates_evaluated=1, strategy_qualified_count=1,
        valid_signals_count=1, valid_plans_count=1, valid_trade_plans=[plan],
    )
    port = PortfolioState(account_equity=1_000_000.0, available_capital=1_000_000.0, trading_date=t_date)
    return TradingPipelineResult(
        run_id="TRD_E2E", watchlist_id="WL_E2E", trading_date=t_date, universe="NIFTY_50",
        market_regime=MarketRegimeType.BULLISH, strategy_config_hash="CFG1", risk_config_hash="RCFG1",
        risk_profile="BALANCED", evaluated_at=f"{t_date}T10:30:00+05:30",
        candidates_evaluated=1, strategy_qualified_count=1, valid_signals_count=1, valid_plans_count=1,
        approved_count=1, rejected_count=0, status="COMPLETED", strategy_batch=batch,
        final_proposals=[FinalTradeProposal(trade_plan=plan, risk_decision=dec, is_risk_approved=True)],
        initial_portfolio=port, projected_portfolio=port,
    )


def test_e2e_feed_to_signal_only_paper_and_forward_validation_no_lookahead(isolated_ps04_ps03_db, monkeypatch):
    t0 = MARKET_TZ.localize(datetime(2026, 11, 10, 10, 30, 0))
    step_state = {"ts": t0, "px": 1400.0, "hi": 1408.0, "lo": 1395.0, "vol": 10000.0}

    cfg = MarketFeedConfig(primary_provider="synth_feed")
    mds = _MockMDS()
    resolver = SymbolResolver(market_data_service=mds)
    reg = ProviderRegistry(config=cfg, market_data_service=mds)
    prov = _SyntheticFeedProvider(
        lambda syms: {
            "RELIANCE.NS": RawProviderQuote(
                provider_symbol="RELIANCE.NS",
                last_price=step_state["px"], open=step_state["px"], high=step_state["hi"], low=step_state["lo"],
                traded_volume=step_state["vol"],
                event_timestamp=step_state["ts"].isoformat(),
                received_timestamp=step_state["ts"].isoformat(),
                provider="synth_feed", data_mode=DataMode.DELAYED,
            )
        }
    )
    reg.register(prov)
    recorder = ForwardDataRecorder(feed_dir=isolated_ps04_ps03_db)
    coord = FeedCoordinator(config=cfg, registry=reg, symbol_resolver=resolver, recorder=recorder)

    # Setup PS-03 isolated paper account
    pt_storage = PaperTradingStorage(paper_dir=isolated_ps04_ps03_db)
    broker = MockBroker(storage=pt_storage, market_feed=MarketFeedAdapter(market_data_service=mds))
    from backend.trading.trading_orchestrator import TradingOrchestrator
    pt_engine = PaperTradingEngine(broker=broker, trading_orchestrator=TradingOrchestrator(market_data_service=mds))
    pt_svc = PaperTradingService(broker=broker, engine=pt_engine)
    acc = broker.create_account("ps04_paper", initial_capital=1_000_000.0, as_of=t0)
    pt_svc.start_trading(acc.account_id, refresh_feed=False, as_of=t0)

    monkeypatch.setattr("backend.trading.trading_orchestrator.TradingOrchestrator.run_pipeline", lambda *a, **k: _fake_pipe("2026-11-10"))

    bridge = PaperTradingFeedBridge(paper_service=pt_svc)
    fwd_val = ForwardValidationService(recorder=recorder)

    # 1. Poll @ T0 -> Validated -> Forward Recorded -> Signal-Only Paper Cycle -> ZERO orders placed!
    quotes0, sum0 = coord.poll_once(as_of=t0)
    cyc = bridge.run_signal_only_forward_cycle(acc.account_id, quotes0, sum0, trading_date="2026-11-10", as_of=t0)
    assert cyc["signals_saved"] == 1 and cyc["orders_submitted"] == 0
    assert len(broker.get_order_history(acc.account_id)) == 0

    # Duplicate delivery of same observation_id skipped idempotently!
    dup_push = bridge.push_validated_quotes(acc.account_id, quotes0, summary=sum0, as_of=t0)
    assert dup_push["skipped_duplicates"] == 1

    # Register signal snapshot at signal generation time (T0)
    stored_sigs = pt_storage.load_signals(acc.account_id)
    from backend.paper_trading.schemas.fill_schema import PaperSignalRecordSchema
    sig_schema = PaperSignalRecordSchema(**stored_sigs[0])
    sig_schema.created_at = t0.isoformat()  # Exact T0 signal timestamp
    val_rec = fwd_val.register_signal_snapshot(sig_schema, data_source="synth_feed", data_quality="VALID", horizon_sessions=2)

    # Before any future observations arrive -> strictly INCOMPLETE (no look-ahead or fabrication!)
    eval0 = fwd_val.evaluate_forward_outcomes(signal_id=val_rec.signal_id)[0]
    assert eval0.outcome_status == "INCOMPLETE" and eval0.observations_collected == 0 and eval0.forward_return_pct is None

    # 2. Poll future observations @ T0+1d (price=1450) and T0+2d (price=1510 hits target=1500!)
    t1 = t0 + timedelta(days=1)
    step_state.update({"ts": t1, "px": 1450.0, "hi": 1460.0, "lo": 1435.0})
    coord.poll_once(as_of=t1)
    eval1 = fwd_val.evaluate_forward_outcomes(signal_id=val_rec.signal_id)[0]
    assert eval1.observations_collected == 1 and eval1.outcome_status == "INCOMPLETE"  # < horizon 2!

    t2 = t0 + timedelta(days=2)
    step_state.update({"ts": t2, "px": 1510.0, "hi": 1515.0, "lo": 1490.0})
    coord.poll_once(as_of=t2)
    eval2 = fwd_val.evaluate_forward_outcomes(signal_id=val_rec.signal_id)[0]
    assert eval2.observations_collected == 2 and eval2.outcome_status == "EVALUATED"
    assert eval2.target_reached is True and eval2.stop_breached is False
    assert eval2.forward_return_pct == round(((1510.0 - 1400.0) / 1400.0) * 100.0, 2)

    # 3. Stale poll fails safely & blocks SIGNAL_ONLY cycle cleanly
    t_stale_poll = t2 + timedelta(hours=3)  # > 25m DELAYED threshold!
    step_state.update({"ts": t2, "px": 1510.0})  # old event_ts t2 with valid OHLC!
    quotes_s, sum_s = coord.poll_once(as_of=t_stale_poll)
    assert sum_s.stale_count == 1 and sum_s.critical_quality_freeze is True
    blocked_cyc = bridge.run_signal_only_forward_cycle(acc.account_id, quotes_s, sum_s, as_of=t_stale_poll)
    assert blocked_cyc["status"] == "SKIPPED_FEED_UNHEALTHY_OR_STALE"

    # 4. Generate Forward Validation & Feed Quality Markdown Reports cleanly
    comp = fwd_val.compare_with_backtest([eval2])
    md_fwd = FeedReportGenerator.forward_validation_to_markdown([eval2], comp)
    md_qual = FeedReportGenerator.quality_report_to_markdown(
        FeedAnalytics.analyze_poll_snapshots(recorder.load_quality_snapshots()),
        FeedAnalytics.analyze_freshness(recorder.load_observations()),
        FeedAnalytics.compare_providers([prov.health_check(as_of=t2)]),
    )
    assert "SIG_E2E_REL" in md_fwd and "EVALUATED" in md_fwd
    assert "synth_feed" in md_qual

