"""
PS-10 Tests: Execution Data Normalization (PS-03 + PS-06 Reuse), Cost Decomposition,
Buy/Sell Implementation Shortfall, VWAP Disabled Gate, Slippage & Fill Quality.
"""

from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from backend.database.models import Base
from backend.execution_research import (
    CostBenchmarkType,
    EvidenceSourceType,
    ExecutionDataQualityStatus,
    ExecutionResearchConfig,
    ExecutionResearchService,
)
from backend.execution_research.cost_analysis.tca_service import TransactionCostAnalyzer
from backend.paper_trading.broker.mock_broker import MockBroker
from backend.paper_trading.schemas.fill_schema import MarketQuote
from backend.paper_trading.schemas.order_schema import (
    PaperOrder,
    PaperOrderSide,
    PaperOrderType,
    PaperTimeInForce,
)
from backend.paper_trading.storage.paper_trading_storage import PaperTradingStorage


@pytest.fixture()
def isolated_ps10_norm_db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    db_file = tmp_path / "ps10_norm.db"
    test_engine = create_engine(f"sqlite:///{db_file.as_posix()}", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=test_engine)
    TestSession = sessionmaker(autocommit=False, autoflush=False, bind=test_engine)

    @contextmanager
    def _sess():
        s = TestSession()
        try:
            yield s
            s.commit()
        except Exception:
            s.rollback()
            raise
        finally:
            s.close()

    import backend.database.connection as db_conn
    import backend.execution_research.adapters.execution_data_normalizer as norm_mod
    import backend.execution_research.persistence.repository as repo_mod

    for m in (db_conn, norm_mod, repo_mod):
        if hasattr(m, "get_db_session"):
            monkeypatch.setattr(m, "get_db_session", _sess)
    monkeypatch.setattr(db_conn, "engine", test_engine)
    monkeypatch.setattr(db_conn, "SessionLocal", TestSession)
    yield tmp_path
    test_engine.dispose()


def test_ps03_ps06_reuse_normalization_tca_shortfall_and_fill_quality(isolated_ps10_norm_db):
    tmp_path = isolated_ps10_norm_db
    pt_store = PaperTradingStorage(paper_dir=tmp_path / "pt")

    t1 = datetime.fromisoformat("2026-11-11T10:10:00+05:30")
    t1_fill = datetime.fromisoformat("2026-11-11T10:15:00+05:30")
    t2 = datetime.fromisoformat("2026-11-11T10:18:00+05:30")
    t2_fill = datetime.fromisoformat("2026-11-11T10:20:00+05:30")
    t3 = datetime.fromisoformat("2026-11-11T10:25:00+05:30")

    broker = MockBroker(storage=pt_store)
    broker.market_feed.push_batch_quotes(
        [
            MarketQuote(
                symbol="RELIANCE.NS", last_price=1499.0, open_price=1498.0, traded_volume=1000.0, timestamp=t1.isoformat(), source="TEST_QUOTE"
            ),
            MarketQuote(
                symbol="TCS.NS", last_price=3495.0, traded_volume=100_000.0, timestamp=t2.isoformat(), source="TEST_QUOTE"
            ),
            MarketQuote(
                symbol="INFY.NS", last_price=1400.0, traded_volume=50_000.0, timestamp=t3.isoformat(), source="TEST_QUOTE"
            ),
        ],
        as_of=t1,
    )
    acc = broker.create_account("ps10_paper_acc", initial_capital=1_000_000.0)
    # Configure immediate fill simulation in test account config cleanly without live session check
    acc.config.feed_config.require_live_session_for_regular_orders = False
    acc.config.execution_config.max_volume_participation_rate = 0.05
    pt_store.save_account(acc)

    # Order 1: BUY 20 TCS.NS -> complete fill
    ord_tcs = PaperOrder(
        order_id="PORD_2",
        client_order_id="C_2",
        account_id=acc.account_id,
        symbol="TCS.NS",
        side=PaperOrderSide.BUY,
        order_type=PaperOrderType.MARKET,
        quantity=20,
        remaining_quantity=20,
        time_in_force=PaperTimeInForce.DAY,
        submitted_at=t2.isoformat(),
        strategy_id="momentum",
        trade_plan_id="TP_2",
        risk_approval_id="RSK_OK_2",
        execution_metadata={"reference_price": 3495.0},
    )
    r2 = broker.submit_order(ord_tcs, as_of=t2)
    assert r2.success, r2.message
    q_tcs = MarketQuote(
        symbol="TCS.NS",
        last_price=3500.0,
        traded_volume=100_000.0,
        timestamp=t2_fill.isoformat(),
        source="TEST_QUOTE",
    )
    broker.process_market_update(acc.account_id, {"TCS.NS": q_tcs}, as_of=t2_fill)

    # Order 2: Unfilled LIMIT cancelled
    ord_canc = PaperOrder(
        order_id="PORD_3",
        client_order_id="C_3",
        account_id=acc.account_id,
        symbol="INFY.NS",
        side=PaperOrderSide.BUY,
        order_type=PaperOrderType.LIMIT,
        quantity=40,
        remaining_quantity=40,
        limit_price=1000.0,
        time_in_force=PaperTimeInForce.DAY,
        submitted_at=t3.isoformat(),
        strategy_id="trend_following",
        trade_plan_id="TP_3",
        risk_approval_id="RSK_OK_3",
    )
    r3 = broker.submit_order(ord_canc, as_of=t3)
    assert r3.success, r3.message
    rc = broker.cancel_order(acc.account_id, ord_canc.order_id, reason="TEST_CANCEL", as_of=t3)
    assert rc.success, rc.message

    # Order 3: BUY 100 RELIANCE.NS -> partial fill on 1,000 ADV cap (50 sh), no further update
    t_buy = datetime.fromisoformat("2026-11-11T10:30:00+05:30")
    t_buy_fill = datetime.fromisoformat("2026-11-11T10:32:00+05:30")
    broker.market_feed.push_batch_quotes(
        [
            MarketQuote(
                symbol="RELIANCE.NS", last_price=1499.0, open_price=1498.0, traded_volume=1000.0, timestamp=t_buy.isoformat(), source="TEST_QUOTE"
            )
        ],
        as_of=t_buy,
    )
    ord_buy = PaperOrder(
        order_id="PORD_1",
        client_order_id="C_1",
        account_id=acc.account_id,
        symbol="RELIANCE.NS",
        side=PaperOrderSide.BUY,
        order_type=PaperOrderType.MARKET,
        quantity=100,
        remaining_quantity=100,
        time_in_force=PaperTimeInForce.DAY,
        submitted_at=t_buy.isoformat(),
        strategy_id="trend_following",
        trade_plan_id="TP_1",
        risk_approval_id="RSK_OK_1",
        execution_metadata={"reference_price": 1499.0},
    )
    r1 = broker.submit_order(ord_buy, as_of=t_buy)
    assert r1.success, r1.message
    q_buy = MarketQuote(
        symbol="RELIANCE.NS",
        last_price=1500.0,
        open_price=1498.0,
        traded_volume=1000.0,  # 5% ADV = 50 shares -> forces PARTIAL FILL!
        timestamp=t_buy_fill.isoformat(),
        source="TEST_QUOTE",
    )
    broker.process_market_update(acc.account_id, {"RELIANCE.NS": q_buy}, as_of=t_buy_fill)

    ex = ExecutionResearchService(
        config=ExecutionResearchConfig(),
        paper_storage=pt_store,
    )
    dq, fq, norm_orders = ex.run_execution_quality_audit(
        account_id_or_name=acc.account_id,
        include_simulated_backtests=False,
        persist=True,
        export=False,
    )
    assert dq.observed_paper_orders_count == 3
    assert dq.simulated_backtest_orders_count == 0
    assert dq.valid_count >= 2
    assert fq.total_orders == 3
    assert fq.filled_orders == 1
    assert fq.partially_filled_orders == 1
    assert fq.cancelled_orders == 1
    assert fq.mean_fill_ratio == pytest.approx((50 + 20) / (100 + 20 + 40), abs=0.01)
    assert fq.provenance == EvidenceSourceType.OBSERVED_PAPER_EXECUTION
    assert fq.real_exchange_latency_status == EvidenceSourceType.UNAVAILABLE

    # Check TCA & sign-correct Implementation Shortfall
    tca_rep, decomp = ex.tca.analyze_orders(norm_orders)
    assert tca_rep.total_orders_analyzed == 2
    assert tca_rep.spread_provenance == EvidenceSourceType.UNAVAILABLE
    assert tca_rep.total_execution_cost_inr > 0

    buy_norm = next(o for o in norm_orders if o.order_id == ord_buy.order_id)
    is_buy = TransactionCostAnalyzer.compute_implementation_shortfall(
        buy_norm, CostBenchmarkType.DECISION_PRICE, benchmark_price=1500.0, terminal_price=1510.0
    )
    assert is_buy.is_bps > 0  # Adverse slippage on BUY > 0 bps
    assert is_buy.unfilled_opportunity_cost_inr == pytest.approx(50 * 10.0, abs=0.1)

    # SELL adverse price below decision benchmark -> positive cost bps
    sell_mock = buy_norm.model_copy(update={"side": "SELL", "average_fill_price": 1495.0, "requested_quantity": 50, "filled_quantity": 50})
    is_sell = TransactionCostAnalyzer.compute_implementation_shortfall(sell_mock, CostBenchmarkType.DECISION_PRICE, benchmark_price=1500.0)
    assert is_sell.is_bps > 0

    # VWAP disabled cleanly -> UNAVAILABLE
    is_vwap = TransactionCostAnalyzer.compute_implementation_shortfall(buy_norm, CostBenchmarkType.VWAP)
    assert is_vwap.provenance == EvidenceSourceType.UNAVAILABLE
