"""
Unit tests for PS-02 Backtesting Position Lifecycle (Ambiguity Policies, Max Hold,
Intraday Limit Protection), Portfolio Cash Ledger, Corporate Actions, and
Hand-Calculated Performance Analytics.
"""

import math
from backend.backtesting.analytics.performance_analyzer import PerformanceAnalyzer
from backend.backtesting.backtest_config import (
    AmbiguityPolicy,
    ExecutionConfig,
    SlippageConfig,
    TransactionCostConfig,
)
from backend.backtesting.execution.execution_simulator import ExecutionSimulator
from backend.backtesting.portfolio.corporate_action_handler import CorporateActionHandler
from backend.backtesting.portfolio.portfolio_manager import PortfolioManager
from backend.backtesting.portfolio.position_manager import PositionManager
from backend.backtesting.schemas.execution_schema import (
    ExecutionStatsSummary,
    OrderSide,
    OrderType,
    SimulatedOrder,
)
from backend.backtesting.schemas.portfolio_schema import (
    BacktestTrade,
    CorporateActionEvent,
    PortfolioSnapshot,
)


def _zero_cost_sim(policy: AmbiguityPolicy, max_hold: int = 30) -> ExecutionSimulator:
    return ExecutionSimulator(
        execution_config=ExecutionConfig(
            ambiguous_candle_policy=policy,
            max_volume_participation_rate=1.0,
            max_holding_period_days=max_hold,
        ),
        slippage_config=SlippageConfig(model_type="FIXED_BPS", fixed_bps=0.0),
        cost_config=TransactionCostConfig(
            stt_buy_pct=0.0, stt_sell_pct=0.0, exchange_txn_pct=0.0,
            sebi_turnover_pct=0.0, stamp_duty_buy_pct=0.0, gst_pct=0.0,
        ),
    )


def _open_one_position(pm: PositionManager, sim: ExecutionSimulator, entry_date: str = "2025-01-02", entry_px: float = 100.0):
    ord_obj = SimulatedOrder(
        order_id="ORD_1",
        backtest_id="BT_PM",
        trade_plan_id="TP_1",
        signal_id="SIG_1",
        symbol="INFY.NS",
        strategy_id="pullback",
        order_type=OrderType.MARKET,
        side=OrderSide.BUY,
        quantity=100,
        submitted_at="2025-01-01",
        eligible_execution_date=entry_date,
        planned_stop_loss=95.0,
        planned_target_price=110.0,
        planned_risk_per_share=5.0,
    )
    sim.submit_order(ord_obj)
    fills = sim.process_market_event(
        entry_date, {"INFY.NS": {"open": entry_px, "high": entry_px + 1, "low": entry_px - 1, "close": entry_px, "volume": 100000}}
    )
    pos = pm.open_or_add_from_fill(fills[0], sim.orders["ORD_1"], entry_regime="BULLISH")
    return pos


def test_ambiguous_candle_policies_and_same_day_limit_protection():
    ambig_bar = {"INFY.NS": {"open": 100.0, "high": 115.0, "low": 90.0, "close": 102.0, "volume": 100000}}

    # 1. CONSERVATIVE_STOP_FIRST -> exits at STOP_LOSS (95.0)
    sim_cons = _zero_cost_sim(AmbiguityPolicy.CONSERVATIVE_STOP_FIRST)
    pm_cons = PositionManager("BT_PM", sim_cons.exec_config)
    _open_one_position(pm_cons, sim_cons)
    fills_c, _ = pm_cons.process_session_exits("2025-01-03", ambig_bar, sim_cons)
    assert len(fills_c) == 1
    assert pm_cons.closed_trades[0].exit_reason == "STOP_LOSS"
    assert pm_cons.closed_trades[0].exit_price == 95.0

    # 2. OPTIMISTIC_TARGET_FIRST -> exits at TARGET_HIT (110.0)
    sim_opt = _zero_cost_sim(AmbiguityPolicy.OPTIMISTIC_TARGET_FIRST)
    pm_opt = PositionManager("BT_PM", sim_opt.exec_config)
    _open_one_position(pm_opt, sim_opt)
    fills_o, _ = pm_opt.process_session_exits("2025-01-03", ambig_bar, sim_opt)
    assert len(fills_o) == 1
    assert pm_opt.closed_trades[0].exit_reason == "TARGET_HIT"
    assert pm_opt.closed_trades[0].exit_price == 110.0

    # 3. SKIP_AMBIGUOUS_TRADE -> remains OPEN
    sim_skip = _zero_cost_sim(AmbiguityPolicy.SKIP_AMBIGUOUS_TRADE)
    pm_skip = PositionManager("BT_PM", sim_skip.exec_config)
    _open_one_position(pm_skip, sim_skip)
    fills_s, _ = pm_skip.process_session_exits("2025-01-03", ambig_bar, sim_skip)
    assert len(fills_s) == 0
    assert len(pm_skip.get_open_positions()) == 1

    # 4. Same-day intraday BUY LIMIT entry cannot trigger TARGET_HIT on entry candle
    sim_lmt = _zero_cost_sim(AmbiguityPolicy.CONSERVATIVE_STOP_FIRST)
    pm_lmt = PositionManager("BT_PM", sim_lmt.exec_config)
    pos = _open_one_position(pm_lmt, sim_lmt)
    fills_same, _ = pm_lmt.process_session_exits(
        "2025-01-02",
        {"INFY.NS": {"open": 100.0, "high": 120.0, "low": 98.0, "close": 115.0, "volume": 100000}},
        sim_lmt,
        entered_today_ids={pos.position_id},
    )
    assert len(fills_same) == 0
    assert len(pm_lmt.get_open_positions()) == 1


def test_portfolio_cash_reservation_ledger_and_stale_valuation():
    port = PortfolioManager("BT_CASH", initial_capital=100_000.0)
    pending_ord = SimulatedOrder(
        order_id="ORD_RES_1",
        backtest_id="BT_CASH",
        trade_plan_id="TP1",
        signal_id="S1",
        symbol="TCS.NS",
        strategy_id="momentum",
        order_type=OrderType.MARKET,
        side=OrderSide.BUY,
        quantity=60,
        submitted_at="2025-01-01",
        eligible_execution_date="2025-01-02",
        metadata={"planned_entry_price": 1000.0},
    )
    assert port.reserve_cash_for_order(pending_ord, est_cost_buffer_pct=0.0) is True
    assert port.total_reserved_cash == 60_000.0
    assert port.available_cash == 40_000.0

    # Second order needing 50,000 exceeds available 40,000 -> rejected reservation
    second_ord = pending_ord.model_copy(update={"order_id": "ORD_RES_2", "quantity": 50})
    assert port.reserve_cash_for_order(second_ord, est_cost_buffer_pct=0.0) is False

    # Stale valuation test when bar is missing close
    sim = _zero_cost_sim(AmbiguityPolicy.CONSERVATIVE_STOP_FIRST)
    pm = PositionManager("BT_CASH", sim.exec_config)
    pos = _open_one_position(pm, sim, entry_px=100.0)
    dq = []
    snap = port.mark_to_market_and_snapshot(
        date_str="2025-01-03",
        open_positions=[pos],
        market_bars={"INFY.NS": {"open": 100.0, "close": None}},
        dq_issues=dq,
    )
    assert "INFY.NS" in snap.stale_valuation_symbols
    assert pos.is_stale_valuation is True
    assert len(dq) == 1
    assert snap.market_value == 100.0 * 100


def test_corporate_actions_split_and_dividend_no_double_count():
    sim = _zero_cost_sim(AmbiguityPolicy.CONSERVATIVE_STOP_FIRST)
    pm = PositionManager("BT_CA", sim.exec_config)
    pos = _open_one_position(pm, sim, entry_px=200.0)  # 100 shares @ 200 = 20,000 cost basis

    handler = CorporateActionHandler(adjustment_basis="unadjusted_with_adj_close")
    events = [
        CorporateActionEvent(symbol="INFY.NS", ex_date="2025-01-05", action_type="SPLIT", ratio=2.0),
        CorporateActionEvent(symbol="INFY.NS", ex_date="2025-01-06", action_type="DIVIDEND", cash_dividend_per_share=5.0),
    ]
    cash1, _ = handler.apply_events_for_date("2025-01-05", events, [pos])
    assert cash1 == 0.0
    assert pos.quantity == 200
    assert pos.remaining_quantity == 200
    assert pos.entry_price == 100.0
    assert round(pos.entry_price * pos.remaining_quantity, 2) == 20_000.0  # Zero artificial split P&L!

    cash2, _ = handler.apply_events_for_date("2025-01-06", events, [pos])
    assert cash2 == 1000.0  # 200 shares * Rs 5

    # Under adjusted OHLCV basis, dividend cash must be skipped to prevent double-counting
    adj_handler = CorporateActionHandler(adjustment_basis="adjusted")
    cash_adj, _ = adj_handler.apply_events_for_date("2025-01-06", events, [pos])
    assert cash_adj == 0.0


def test_performance_analyzer_exact_formulas_and_zero_loss_safety():
    # Simple exact equity curve: 100,000 -> 110,000 (+10%) -> 99,000 (-10%, DD from peak 110k = -10.0%) -> 121,000 (+22.22%)
    snaps = [
        PortfolioSnapshot(
            snapshot_id="S1", backtest_id="BT1", timestamp="2025-01-02",
            cash=110000, invested_capital=0, market_value=0, realized_pnl=10000, unrealized_pnl=0,
            total_equity=110000.0, drawdown=0.0,
        ),
        PortfolioSnapshot(
            snapshot_id="S2", backtest_id="BT1", timestamp="2025-01-03",
            cash=99000, invested_capital=0, market_value=0, realized_pnl=-1000, unrealized_pnl=0,
            total_equity=99000.0, drawdown=-10.0,
        ),
        PortfolioSnapshot(
            snapshot_id="S3", backtest_id="BT1", timestamp="2025-01-06",
            cash=121000, invested_capital=0, market_value=0, realized_pnl=21000, unrealized_pnl=0,
            total_equity=121000.0, drawdown=0.0,
        ),
    ]
    # 2 winning trades, 0 losing trades -> profit_factor must safely be None (not Inf or NaN!)
    trades = [
        BacktestTrade(
            trade_id="T1", backtest_id="BT1", position_id="P1", symbol="TCS.NS", strategy_id="trend_following",
            entry_date="2025-01-01", exit_date="2025-01-02", entry_price=1000, exit_price=1100, quantity=100,
            gross_pnl=10100.0, transaction_cost=100.0, net_pnl=10000.0, return_pct=10.0, risk_amount=5000.0,
            realized_r_multiple=2.0, holding_period=1, exit_reason="TARGET_HIT",
        ),
        BacktestTrade(
            trade_id="T2", backtest_id="BT1", position_id="P2", symbol="INFY.NS", strategy_id="trend_following",
            entry_date="2025-01-03", exit_date="2025-01-06", entry_price=1000, exit_price=1110, quantity=100,
            gross_pnl=11100.0, transaction_cost=100.0, net_pnl=11000.0, return_pct=11.0, risk_amount=5500.0,
            realized_r_multiple=2.0, holding_period=2, exit_reason="TARGET_HIT",
        ),
    ]
    metrics = PerformanceAnalyzer.analyze(100_000.0, snaps, trades, ExecutionStatsSummary())
    assert metrics.final_equity == 121_000.0
    assert metrics.total_return_pct == 21.0
    assert metrics.maximum_drawdown_pct == 10.0
    assert metrics.win_rate_pct == 100.0
    assert metrics.profit_factor is None
    assert metrics.expectancy == 10500.0
    assert metrics.sharpe_ratio is not None and not math.isnan(metrics.sharpe_ratio) and not math.isinf(metrics.sharpe_ratio)

