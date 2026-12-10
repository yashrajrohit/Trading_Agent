"""
Integration, Determinism, Risk-Authority Isolation, Next-Session Execution Timing,
and Future-Data Mutation Zero-Look-Ahead Tests for PS-02 Backtesting Engine.
"""

from datetime import date, timedelta
from typing import Dict, List, Optional
import numpy as np
import pandas as pd

from backend.backtesting.backtest_config import (
    BacktestConfig,
    ExecutionConfig,
    HistoricalUniverseMode,
    SlippageConfig,
)
from backend.backtesting.backtest_storage import BacktestStorage
from backend.backtesting.engine.backtest_engine import BacktestEngine
from backend.backtesting.reporting.backtest_report_generator import BacktestReportGenerator
from backend.backtesting.risk.historical_risk_adapter import HistoricalRiskAdapter
from backend.indicators.indicator_calculator import IndicatorCalculator
from backend.risk.drawdown_monitor import DrawdownMonitor
from backend.risk.risk_config import RiskConfig
from backend.risk.schemas.risk_schema import RiskStateStatus
from backend.schemas.company_schema import StockSchema
from backend.strategy.strategy_config import StrategyConfig
from backend.utils.helpers import is_trading_day
from backend.watchlist.watchlist_config import WatchlistConfig


def _generate_synthetic_trading_dates(n: int = 265) -> List[str]:
    dates: List[str] = []
    cur = date(2024, 1, 1)
    while len(dates) < n:
        if is_trading_day(cur):
            dates.append(cur.isoformat())
        cur += timedelta(days=1)
    return dates


def _build_synthetic_ohlcv_and_indicators(dates: List[str], rally_boost_end: bool = True):
    """Build deterministic synthetic uptrend + breakout data for zero-network tests."""
    n = len(dates)
    closes = np.linspace(1000.0, 1280.0, n)
    # Add gentle oscillation so RSI/ATR/ADX remain realistic and well-conditioned
    closes += np.sin(np.arange(n) * 0.3) * 8.0
    if rally_boost_end:
        # Consolidation then decisive breakout with volume surge in final 25 bars
        closes[-30:-20] = 1220.0
        for i in range(-20, 0):
            closes[i] = 1235.0 + (20 + i) * 14.0

    opens = np.roll(closes, 1)
    opens[0] = closes[0]
    highs = np.maximum(opens, closes) * 1.012
    lows = np.minimum(opens, closes) * 0.99
    vols = np.full(n, 2_000_000.0)
    vols[-20:] = 4_500_000.0

    df_p = pd.DataFrame({
        "date": dates,
        "symbol": "TESTCO.NS",
        "open": np.round(opens, 2),
        "high": np.round(highs, 2),
        "low": np.round(lows, 2),
        "close": np.round(closes, 2),
        "adj_close": np.round(closes, 2),
        "volume": vols,
    })

    # Benchmark ^NSEI bullish uptrend over same dates
    b_closes = np.linspace(21000.0, 24500.0, n)
    df_b = pd.DataFrame({
        "date": dates,
        "symbol": "^NSEI",
        "open": np.round(b_closes * 0.998, 2),
        "high": np.round(b_closes * 1.005, 2),
        "low": np.round(b_closes * 0.995, 2),
        "close": np.round(b_closes, 2),
        "adj_close": np.round(b_closes, 2),
        "volume": np.full(n, 0.0),
    })

    df_i = IndicatorCalculator().calculate_all(symbol="TESTCO.NS", price_df=df_p, benchmark_df=df_b)
    return df_p, df_i, df_b


class FakeMarketDataService:
    """Offline drop-in MarketDataService double for fast deterministic integration tests."""

    def __init__(self, price_df: pd.DataFrame, bench_df: pd.DataFrame, symbol: str = "TESTCO.NS"):
        self.active_universe = "NIFTY_50"
        self.price_df = price_df
        self.bench_df = bench_df
        self.symbol = symbol
        self._constituent = StockSchema(
            symbol=symbol,
            nse_symbol=symbol.replace(".NS", ""),
            company_name="Test Co Ltd",
            sector="Technology",
            industry="IT Services",
            is_active=True,
        )

    def get_constituents(self, index_name: Optional[str] = None) -> List[StockSchema]:
        return [self._constituent]

    def get_historical_prices(self, symbol: str, start_date: Optional[date] = None, end_date: Optional[date] = None) -> pd.DataFrame:
        df = self.price_df if symbol == self.symbol else pd.DataFrame()
        if df.empty:
            return df
        mask = pd.Series(True, index=df.index)
        if start_date:
            mask &= df["date"] >= start_date.isoformat()
        if end_date:
            mask &= df["date"] <= end_date.isoformat()
        return df[mask].reset_index(drop=True)

    def get_multiple_historical_prices(
        self, symbols: Optional[List[str]] = None, start_date: Optional[date] = None, end_date: Optional[date] = None
    ) -> Dict[str, pd.DataFrame]:
        targets = symbols if symbols is not None else [self.symbol]
        return {s: self.get_historical_prices(s, start_date=start_date, end_date=end_date) for s in targets}

    def get_benchmark_data(self, start_date: Optional[date] = None, end_date: Optional[date] = None) -> pd.DataFrame:
        df = self.bench_df
        mask = pd.Series(True, index=df.index)
        if start_date:
            mask &= df["date"] >= start_date.isoformat()
        if end_date:
            mask &= df["date"] <= end_date.isoformat()
        return df[mask].reset_index(drop=True)

    def get_multiple_historical_prices(
        self, symbols: Optional[List[str]] = None, start_date: Optional[date] = None, end_date: Optional[date] = None
    ) -> Dict[str, pd.DataFrame]:
        targets = symbols if symbols is not None else [self.symbol]
        return {s: self.get_historical_prices(s, start_date=start_date, end_date=end_date) for s in targets}


class FakeIndicatorService:
    def __init__(self, ind_df: pd.DataFrame, symbol: str = "TESTCO.NS"):
        self.ind_df = ind_df
        self.symbol = symbol

    def get_historical_indicators(
        self, symbol: str, start_date: Optional[date] = None, end_date: Optional[date] = None
    ) -> pd.DataFrame:
        if symbol != self.symbol or self.ind_df.empty:
            return pd.DataFrame()
        df = self.ind_df
        mask = pd.Series(True, index=df.index)
        if start_date:
            mask &= df["date"] >= start_date.isoformat()
        if end_date:
            mask &= df["date"] <= end_date.isoformat()
        return df[mask].reset_index(drop=True)


def test_full_integration_next_session_timing_determinism_and_no_lookahead(tmp_path):
    dates = _generate_synthetic_trading_dates(265)
    df_p, df_i, df_b = _build_synthetic_ohlcv_and_indicators(dates)
    sim_start = dates[220]
    sim_end = dates[-1]
    split_point = len(dates) - 8  # Future dates strictly after this index

    def _run_with_mutation(mutate_future: bool):
        p_copy = df_p.copy()
        i_copy = df_i.copy()
        if mutate_future:
            # Wildly distort future bars after split_point
            p_copy.loc[split_point:, "close"] = p_copy.loc[split_point:, "close"] * 3.0
            i_copy.loc[split_point:, "rsi_14"] = 99.0

        mds = FakeMarketDataService(p_copy, df_b)
        ind = FakeIndicatorService(i_copy)
        engine = BacktestEngine(market_data_service=mds, indicator_service=ind)
        cfg = BacktestConfig(
            backtest_name="SYNTH_INT_TEST",
            universe="NIFTY_50",
            start_date=sim_start,
            end_date=sim_end,
            initial_capital=1_000_000.0,
            enabled_strategies=["trend_following", "breakout", "momentum"],
            risk_profile="BALANCED",
            risk_config=RiskConfig.from_profile("BALANCED"),
            strategy_config=StrategyConfig(enabled_strategies=["trend_following", "breakout", "momentum"]),
            watchlist_config=WatchlistConfig(universe="NIFTY_50", min_avg_daily_volume=100_000, min_price=50.0),
            execution_config=ExecutionConfig(default_entry_order_type="MARKET"),
            slippage_config=SlippageConfig(model_type="FIXED_BPS", fixed_bps=5.0),
            historical_universe_mode=HistoricalUniverseMode.CUSTOM,
            custom_universe_symbols=["TESTCO.NS"],
            warmup_period=200,
        )
        return engine.run(cfg)

    res_a = _run_with_mutation(mutate_future=False)
    res_b = _run_with_mutation(mutate_future=False)
    res_mutated = _run_with_mutation(mutate_future=True)

    # 1. Pipeline actually generated trades & executed fills
    assert res_a.metrics.trading_sessions == len(dates) - 220
    assert res_a.execution_stats.total_orders >= 1
    assert len(res_a.trades) >= 1

    # 2. Next-session execution timing: every BUY order must have submitted_at[:10] < eligible_execution_date
    for o in res_a.orders:
        if o.side.value == "BUY":
            assert o.submitted_at[:10] < o.eligible_execution_date
    for f in res_a.fills:
        ord_obj = next(o for o in res_a.orders if o.order_id == f.order_id)
        if f.side.value == "BUY":
            assert f.fill_date >= ord_obj.eligible_execution_date
            assert f.fill_date > ord_obj.submitted_at[:10]

    # 3. Strict bit-for-bit Determinism (excluding duration/timestamps if any, run hash & equity curve identical)
    assert res_a.run.configuration_hash == res_b.run.configuration_hash
    assert res_a.metrics.final_equity == res_b.metrics.final_equity
    assert [t.net_pnl for t in res_a.trades] == [t.net_pnl for t in res_b.trades]
    assert [s.total_equity for s in res_a.snapshots] == [s.total_equity for s in res_b.snapshots]

    # 4. Zero Look-Ahead Mutation Proof: snapshots & orders BEFORE split_point must be identical!
    cutoff_date = dates[split_point - 1]
    pre_snaps_a = [(s.timestamp, s.total_equity, s.cash) for s in res_a.snapshots if s.timestamp <= cutoff_date]
    pre_snaps_m = [(s.timestamp, s.total_equity, s.cash) for s in res_mutated.snapshots if s.timestamp <= cutoff_date]
    assert pre_snaps_a == pre_snaps_m

    pre_orders_a = [(o.order_id, o.submitted_at, o.quantity) for o in res_a.orders if o.submitted_at <= cutoff_date]
    pre_orders_m = [(o.order_id, o.submitted_at, o.quantity) for o in res_mutated.orders if o.submitted_at <= cutoff_date]
    assert pre_orders_a == pre_orders_m

    # 5. JSON/Markdown report & disk round-trip (file-only so production DB stays clean)
    storage = BacktestStorage(backtests_dir=tmp_path, persist_to_db=False)
    assert storage.save_backtest(res_a) is True
    loaded = storage.load_by_id(res_a.run.backtest_id)
    assert loaded is not None
    assert loaded.metrics.final_equity == res_a.metrics.final_equity
    md = BacktestReportGenerator.to_markdown(res_a)
    assert "Statistical Reliability & Data Limitations" in md
    assert res_a.run.backtest_id in md


def test_historical_risk_adapter_isolates_kill_switch_from_global_paper():
    # Ensure paper DrawdownMonitor is checked cleanly without getting tripped by historical test
    paper_dm = DrawdownMonitor()
    before_status, _ = paper_dm.get_kill_switch_status("2026-11-10")

    adapter = HistoricalRiskAdapter(backtest_id="BT_ISO_TEST", risk_config=RiskConfig.from_profile("BALANCED"))
    assert adapter.risk_service.drawdown_monitor.persist_state is False

    # Simulate a severe historical loss tripping the in-memory historical kill switch
    adapter.risk_service.drawdown_monitor.trip_kill_switch("2024-06-01", "SIMULATED_HISTORICAL_LOSS")
    hist_status, _ = adapter.risk_service.drawdown_monitor.get_kill_switch_status("2024-06-01")
    assert hist_status == RiskStateStatus.HALTED

    # Global paper state must be completely untouched!
    after_status, _ = DrawdownMonitor().get_kill_switch_status("2026-11-10")
    assert after_status == before_status
