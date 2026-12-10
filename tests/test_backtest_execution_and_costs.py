"""
Unit tests for PS-02 Backtesting Calendar, Historical Universe Provider,
Slippage Model, Transaction Cost Model, and Execution Simulator.
"""

from backend.backtesting.backtest_config import (
    ExecutionConfig,
    SlippageConfig,
    TransactionCostConfig,
    HistoricalUniverseMode,
)
from backend.backtesting.data.historical_calendar import HistoricalCalendar
from backend.backtesting.data.historical_universe import HistoricalUniverseProvider
from backend.backtesting.execution.slippage_model import SlippageModel
from backend.backtesting.execution.transaction_cost_model import TransactionCostModel
from backend.backtesting.execution.execution_simulator import ExecutionSimulator
from backend.backtesting.schemas.execution_schema import (
    OrderType,
    OrderSide,
    OrderStatus,
    SimulatedOrder,
)


def _make_order(**kwargs) -> SimulatedOrder:
    defaults = {
        "order_id": "ORD_TEST_001",
        "backtest_id": "BT_TEST",
        "trade_plan_id": "TP_TEST_001",
        "signal_id": "SIG_TEST_001",
        "symbol": "RELIANCE.NS",
        "strategy_id": "trend_following",
        "order_type": OrderType.MARKET,
        "side": OrderSide.BUY,
        "quantity": 100,
        "submitted_at": "2025-01-02",
        "eligible_execution_date": "2025-01-03",
        "expiry_date": "2025-01-03",
        "planned_stop_loss": 950.0,
        "planned_target_price": 1100.0,
        "planned_risk_per_share": 50.0,
    }
    defaults.update(kwargs)
    return SimulatedOrder(**defaults)


def test_historical_calendar_skips_weekends_and_nse_holidays():
    # Jan 26, 2026 is Republic Day (holiday); Jan 24-25 weekend
    dates = HistoricalCalendar.build_trading_dates("2026-01-23", "2026-01-27")
    assert "2026-01-23" in dates
    assert "2026-01-24" not in dates
    assert "2026-01-25" not in dates
    assert "2026-01-26" not in dates
    assert "2026-01-27" in dates


def test_historical_universe_point_in_time_and_fallback_flag():
    pit_records = [
        {"symbol": "OLDCO.NS", "joined_date": "2020-01-01", "left_date": "2024-06-01", "is_active": False},
        {"symbol": "NEWCO.NS", "joined_date": "2024-06-01", "left_date": None, "is_active": True},
        {"symbol": "STAYCO.NS", "joined_date": "2020-01-01", "left_date": None, "is_active": True},
    ]
    provider = HistoricalUniverseProvider(
        universe="NIFTY_50",
        mode=HistoricalUniverseMode.POINT_IN_TIME,
        allow_current_universe_fallback=True,
        point_in_time_records=pit_records,
    )
    assert provider.get_constituents("2024-05-15") == ["OLDCO.NS", "STAYCO.NS"]
    assert provider.get_constituents("2024-06-15") == ["NEWCO.NS", "STAYCO.NS"]
    assert provider.is_survivorship_bias_free is True

    # Early date prior to any record -> triggers fallback and explicit survivorship flag
    early = provider.get_constituents("2018-01-10")
    assert provider.used_current_fallback is True
    assert provider.is_survivorship_bias_free is False
    assert isinstance(early, list)


def test_slippage_model_adverse_direction():
    sm = SlippageModel(SlippageConfig(model_type="FIXED_BPS", fixed_bps=10.0))  # 0.10%
    buy_px, buy_slip, buy_cost, eff_bps = sm.apply_slippage(1000.0, OrderSide.BUY, 50)
    assert buy_px == 1001.0
    assert buy_slip == 1.0
    assert buy_cost == 50.0
    assert eff_bps == 10.0

    sell_px, sell_slip, sell_cost, _ = sm.apply_slippage(1000.0, OrderSide.SELL, 50)
    assert sell_px == 999.0
    assert sell_slip == 1.0
    assert sell_cost == 50.0


def test_transaction_cost_model_nse_cash_equity_exact_and_no_double_counting():
    cfg = TransactionCostConfig(
        brokerage_pct=0.0,
        min_brokerage_inr=0.0,
        stt_buy_pct=0.1,
        stt_sell_pct=0.1,
        exchange_txn_pct=0.00297,
        sebi_turnover_pct=0.0001,
        stamp_duty_buy_pct=0.015,
        gst_pct=18.0,
    )
    model = TransactionCostModel(cfg)
    buy_bd = model.calculate_costs(fill_price=1000.0, quantity=100, side=OrderSide.BUY, slippage_cost=25.0)
    sell_bd = model.calculate_costs(fill_price=1000.0, quantity=100, side=OrderSide.SELL, slippage_cost=25.0)

    # Turnover = 100,000; STT = 100.0; Exchange = 2.97; SEBI = 0.10; Stamp (buy only) = 15.0; GST = 18%*(2.97+0.10)=0.55
    assert buy_bd.stt == 100.0
    assert buy_bd.stamp_duty == 15.0
    assert sell_bd.stamp_duty == 0.0
    assert buy_bd.total_transaction_cost == round(100.0 + 2.97 + 0.10 + 15.0 + 0.5526, 2)
    # Slippage cost tracked separately, NOT baked into total_transaction_cost
    assert buy_bd.slippage_cost == 25.0
    assert sell_bd.total_transaction_cost < buy_bd.total_transaction_cost


def test_execution_simulator_market_and_limit_orders():
    sim = ExecutionSimulator(
        execution_config=ExecutionConfig(max_volume_participation_rate=0.5, unfilled_order_expiry_days=1),
        slippage_config=SlippageConfig(model_type="FIXED_BPS", fixed_bps=0.0),
        cost_config=TransactionCostConfig(
            stt_buy_pct=0.0, stt_sell_pct=0.0, exchange_txn_pct=0.0,
            sebi_turnover_pct=0.0, stamp_duty_buy_pct=0.0, gst_pct=0.0,
        ),
    )

    # Order 1: MARKET eligible on 2025-01-03 -> must NOT fill on 2025-01-02
    o1 = sim.submit_order(_make_order(order_id="ORD_MKT", order_type=OrderType.MARKET, quantity=100))
    assert o1.order_status == OrderStatus.ACCEPTED

    bars_d0 = {"RELIANCE.NS": {"open": 1000.0, "high": 1020.0, "low": 990.0, "close": 1010.0, "volume": 10000}}
    fills_d0 = sim.process_market_event("2025-01-02", bars_d0)
    assert len(fills_d0) == 0  # Strictly zero same-session look-ahead execution!

    bars_d1 = {"RELIANCE.NS": {"open": 1015.0, "high": 1025.0, "low": 1005.0, "close": 1020.0, "volume": 10000}}
    fills_d1 = sim.process_market_event("2025-01-03", bars_d1)
    assert len(fills_d1) == 1
    assert fills_d1[0].fill_price == 1015.0
    assert sim.get_order_status("ORD_MKT") == OrderStatus.FILLED

    # Order 2: BUY LIMIT below day's low -> remains unfilled & expires cleanly
    o2 = sim.submit_order(
        _make_order(order_id="ORD_LMT", order_type=OrderType.LIMIT, limit_price=980.0, expiry_date="2025-01-03")
    )
    assert o2.order_status == OrderStatus.ACCEPTED
    fills_lmt = sim.process_market_event("2025-01-03", bars_d1)
    assert len(fills_lmt) == 0
    expired = sim.expire_stale_orders("2025-01-06")
    assert any(e.order_id == "ORD_LMT" and e.order_status == OrderStatus.EXPIRED for e in expired)


def test_execution_simulator_gap_through_stop_and_stop_limit_and_partial_fill():
    sim = ExecutionSimulator(
        execution_config=ExecutionConfig(max_volume_participation_rate=0.05, allow_partial_fills=True),
        slippage_config=SlippageConfig(model_type="FIXED_BPS", fixed_bps=0.0),
    )

    # 1. Partial fill via volume participation cap (5% of 1000 vol = max 50 shares)
    sim.submit_order(_make_order(order_id="ORD_PART", order_type=OrderType.MARKET, quantity=80))
    bar_low_vol = {"RELIANCE.NS": {"open": 1000.0, "high": 1010.0, "low": 995.0, "close": 1005.0, "volume": 1000}}
    f1 = sim.process_market_event("2025-01-03", bar_low_vol)
    assert len(f1) == 1
    assert f1[0].quantity == 50
    assert sim.get_order_status("ORD_PART") == OrderStatus.PARTIALLY_FILLED
    assert sim.orders["ORD_PART"].remaining_quantity == 30

    f2 = sim.process_market_event("2025-01-06", bar_low_vol)
    assert len(f2) == 1
    assert f2[0].quantity == 30
    assert sim.get_order_status("ORD_PART") == OrderStatus.FILLED

    # 2. Gap-through STOP_MARKET SELL: stop=950, next day opens at 900 -> fills at 900 (NOT phantom 950!)
    sim.submit_order(
        _make_order(
            order_id="ORD_GAP_STP",
            order_type=OrderType.STOP_MARKET,
            side=OrderSide.SELL,
            stop_price=950.0,
            quantity=10,
        )
    )
    bar_gap = {"RELIANCE.NS": {"open": 900.0, "high": 920.0, "low": 890.0, "close": 910.0, "volume": 10000}}
    f_gap = sim.process_market_event("2025-01-03", bar_gap)
    assert len(f_gap) == 1
    assert f_gap[0].fill_price == 900.0
    assert f_gap[0].is_gap_through is True

    # 3. STOP_LIMIT SELL: triggers on stop=950, limit=940, gaps down open=900, high=930 (< 940) -> triggered but unfilled
    sim.submit_order(
        _make_order(
            order_id="ORD_STPLMT",
            order_type=OrderType.STOP_LIMIT,
            side=OrderSide.SELL,
            stop_price=950.0,
            limit_price=940.0,
            quantity=10,
        )
    )
    bar_below_lmt = {"RELIANCE.NS": {"open": 900.0, "high": 930.0, "low": 890.0, "close": 920.0, "volume": 10000}}
    f_sl1 = sim.process_market_event("2025-01-03", bar_below_lmt)
    assert len(f_sl1) == 0
    assert sim.orders["ORD_STPLMT"].stop_triggered is True

    # Next day rebounds above 940 -> fills at 940
    bar_rebound = {"RELIANCE.NS": {"open": 925.0, "high": 945.0, "low": 920.0, "close": 942.0, "volume": 10000}}
    f_sl2 = sim.process_market_event("2025-01-06", bar_rebound)
    assert len(f_sl2) == 1
    assert f_sl2[0].fill_price == 940.0

