"""
Integration, Determinism, Edge-Case, and Zero Look-Ahead Bias tests
for the PS-02 Pre-Market Watchlist Builder.
Uses controlled synthetic fixtures without touching external network APIs.
"""

from datetime import date, timedelta
from types import SimpleNamespace
import pandas as pd
import numpy as np
import pytest

from backend.watchlist.watchlist_config import WatchlistConfig
from backend.watchlist.watchlist_builder import WatchlistBuilder
from backend.watchlist.watchlist_storage import WatchlistStorage
from backend.watchlist.report_generator import WatchlistReportGenerator
from backend.stock_scanner.scanner_config import ScannerConfig
from backend.stock_scanner.schemas.scanner_schema import (
    UniverseScanOutput,
    StockScanResult,
    ScanSummary,
    ExplanationSummary,
    ScanVerdict,
)
from backend.watchlist.schemas.watchlist_schema import MarketRegimeType


def make_valid_price_and_ind(n=260, start_price=100.0, trend_step=0.2, end_date=date(2026, 11, 6)):
    dates = []
    cur = end_date
    while len(dates) < n:
        if cur.weekday() < 5:
            dates.append(cur.isoformat())
        cur -= timedelta(days=1)
    dates.reverse()

    closes = [start_price + i * trend_step for i in range(n)]
    price_df = pd.DataFrame({
        "date": dates,
        "symbol": ["TEST.NS"] * n,
        "open": [c * 0.998 for c in closes],
        "high": [c * 1.005 for c in closes],
        "low": [c * 0.995 for c in closes],
        "close": closes,
        "adj_close": closes,
        "volume": [1_000_000] * n,
    })

    ind_df = pd.DataFrame({
        "date": dates,
        "symbol": ["TEST.NS"] * n,
        "close": closes,
        "volume": [1_000_000] * n,
        "sma_20": [c * 0.98 for c in closes],
        "sma_50": [c * 0.95 for c in closes],
        "sma_200": [c * 0.90 for c in closes],
        "ema_20": [c * 0.985 for c in closes],
        "ema_50": [c * 0.96 for c in closes],
        "close_above_sma20": [True] * n,
        "close_above_sma50": [True] * n,
        "close_above_sma200": [True] * n,
        "sma20_above_sma50": [True] * n,
        "sma50_above_sma200": [True] * n,
        "ema20_above_ema50": [True] * n,
        "rsi_14": [58.0] * n,
        "macd": [2.5] * n,
        "macd_signal": [1.8] * n,
        "macd_histogram": [0.7] * n,
        "roc_10": [3.0] * n,
        "roc_20": [5.0] * n,
        "atr_14": [c * 0.02 for c in closes],
        "bollinger_upper": [c * 1.05 for c in closes],
        "bollinger_middle": [c * 0.98 for c in closes],
        "bollinger_lower": [c * 0.91 for c in closes],
        "bollinger_bandwidth": [0.14] * n,
        "bollinger_percent_b": [0.75] * n,
        "historical_volatility": [22.0] * n,
        "volume_sma_20": [900_000.0] * n,
        "relative_volume": [1.25] * n,
        "relative_strength_20d": [2.5] * n,
        "relative_strength_60d": [4.0] * n,
    })
    return price_df, ind_df


class MockMarketDataService:
    """In-memory deterministic MarketDataService fixture."""

    def __init__(self, constituents, price_map, benchmark_df):
        self._constituents = constituents
        self._price_map = price_map
        self._benchmark_df = benchmark_df

    def get_constituents(self, index_name=None):
        return self._constituents

    def get_benchmark_data(self, start_date=None, end_date=None):
        df = self._benchmark_df
        if end_date is not None and not df.empty:
            df = df[df["date"] <= end_date.isoformat()]
        return df.copy()

    def get_multiple_historical_prices(self, symbols=None, start_date=None, end_date=None):
        out = {}
        for s in (symbols or list(self._price_map.keys())):
            df = self._price_map.get(s, pd.DataFrame())
            if not df.empty and end_date is not None:
                df = df[df["date"] <= end_date.isoformat()]
            out[s] = df.copy()
        return out


class MockIndicatorService:
    """In-memory deterministic IndicatorService fixture."""

    def __init__(self, ind_map):
        self._ind_map = ind_map

    def get_historical_indicators(self, symbol, start_date=None, end_date=None):
        df = self._ind_map.get(symbol, pd.DataFrame())
        if not df.empty and end_date is not None:
            df = df[df["date"] <= end_date.isoformat()]
        return df.copy()


def _build_fixture(n=260, end_date=date(2026, 11, 6), mutate_after_date=None):
    syms = ["ALPHA.NS", "BETA.NS", "GAMMA.NS"]
    constituents = [
        SimpleNamespace(symbol="ALPHA.NS", company_name="Alpha Ltd", sector="IT", industry="IT"),
        SimpleNamespace(symbol="BETA.NS", company_name="Beta Bank", sector="Financials", industry="Banks"),
        SimpleNamespace(symbol="GAMMA.NS", company_name="Gamma Motors", sector="Auto", industry="Auto"),
    ]
    price_map, ind_map = {}, {}
    for idx, sym in enumerate(syms):
        p_df, i_df = make_valid_price_and_ind(n=n, start_price=100.0 + idx * 50, trend_step=0.4 - idx * 0.1, end_date=end_date)
        p_df["symbol"] = sym
        i_df["symbol"] = sym
        if mutate_after_date is not None:
            mask = p_df["date"] > mutate_after_date
            p_df.loc[mask, "close"] = p_df.loc[mask, "close"] * 0.50  # Future 50% crash!
            i_df.loc[mask, "rsi_14"] = 12.0
            i_df.loc[mask, "close_above_sma20"] = False
            i_df.loc[mask, "close_above_sma50"] = False
        price_map[sym] = p_df
        ind_map[sym] = i_df

    b_df, _ = make_valid_price_and_ind(n=n, start_price=20000.0, trend_step=10.0, end_date=end_date)
    b_df["symbol"] = "^NSEI"
    if mutate_after_date is not None:
        mask = b_df["date"] > mutate_after_date
        b_df.loc[mask, "close"] = b_df.loc[mask, "close"] * 0.70

    latest_str = str(b_df["date"].iloc[-1])
    cfg_scan = ScannerConfig()
    rankings = [
        StockScanResult(
            rank=i + 1,
            symbol=s,
            company_name=constituents[i].company_name,
            sector=constituents[i].sector,
            overall_score=85.0 - i * 5.0,
            overall_coverage=100.0,
            explanation=ExplanationSummary(verdict=ScanVerdict.STRONG_BUY_CANDIDATE, summary="Strong"),
        )
        for i, s in enumerate(syms)
    ]
    scan_out = UniverseScanOutput(
        scan_id="MOCK_SCAN_001",
        scan_date=latest_str,
        universe="NIFTY_50",
        config=cfg_scan,
        summary=ScanSummary(
            scan_id="MOCK_SCAN_001",
            scan_date=latest_str,
            universe="NIFTY_50",
            total_constituents=3,
            eligible_count=3,
            scored_count=3,
            excluded_count=0,
            shortlist_count=3,
            execution_time_sec=0.1,
            config_hash=cfg_scan.compute_hash(),
            average_overall_score=80.0,
            median_overall_score=80.0,
        ),
        rankings=rankings,
        shortlist=rankings,
        excluded_stocks=[],
    )
    return constituents, price_map, ind_map, b_df, scan_out


def test_full_pipeline_integration_and_determinism(tmp_path):
    consts, p_map, i_map, b_df, scan_out = _build_fixture()
    storage = WatchlistStorage(watchlists_dir=tmp_path / "watchlists")
    builder = WatchlistBuilder(
        market_data_service=MockMarketDataService(consts, p_map, b_df),
        indicator_service=MockIndicatorService(i_map),
        storage=storage,
    )

    cfg = WatchlistConfig(universe="NIFTY_50", max_watchlist_size=10)
    res1 = builder.generate_watchlist(trading_date="2026-11-09", config=cfg, scanner_output=scan_out, save=True, generate_report=True)
    res2 = builder.generate_watchlist(trading_date="2026-11-09", config=cfg, scanner_output=scan_out, save=False, generate_report=False)

    assert res1.selected_count == 3
    assert res1.market_regime == MarketRegimeType.BULLISH
    assert res1.scanner_run_id == "MOCK_SCAN_001"
    assert res1.configuration_hash == res2.configuration_hash

    # Strict determinism check across runs
    assert [c.symbol for c in res1.candidates] == [c.symbol for c in res2.candidates]
    assert [c.score for c in res1.candidates] == [c.score for c in res2.candidates]
    assert [c.hypothetical_entry for c in res1.candidates] == [c.hypothetical_entry for c in res2.candidates]
    assert [c.hypothetical_stop for c in res1.candidates] == [c.hypothetical_stop for c in res2.candidates]

    # Verify persistence & reporting
    reloaded = storage.load_by_id(res1.watchlist_id)
    assert reloaded is not None and reloaded.selected_count == 3
    md_text = WatchlistReportGenerator.to_markdown(res1)
    assert "Pre-Market Watchlist Report" in md_text
    assert "ALPHA.NS" in md_text


def test_edge_case_empty_scanner_and_all_rejected(tmp_path):
    consts, p_map, i_map, b_df, scan_out = _build_fixture()
    storage = WatchlistStorage(watchlists_dir=tmp_path / "watchlists")
    builder = WatchlistBuilder(
        market_data_service=MockMarketDataService(consts, p_map, b_df),
        indicator_service=MockIndicatorService(i_map),
        storage=storage,
    )

    # 1. Empty scanner output
    empty_scan = scan_out.model_copy(update={"rankings": [], "shortlist": [], "excluded_stocks": []})
    res_empty = builder.generate_watchlist(trading_date="2026-11-09", scanner_output=empty_scan, save=False)
    assert res_empty.selected_count == 0
    assert res_empty.candidates == []
    assert "COMPLETED_EMPTY" in res_empty.status

    # 2. All candidates rejected (min_candidate_score = 99.9)
    cfg_strict = WatchlistConfig(min_candidate_score=99.9)
    res_none = builder.generate_watchlist(trading_date="2026-11-09", config=cfg_strict, scanner_output=scan_out, save=False)
    assert res_none.selected_count == 0
    assert res_none.rejected_count == 3
    assert "COMPLETED_EMPTY" in res_none.status


def test_no_look_ahead_bias_strict_cutoff(tmp_path):
    """
    Generate historical watchlist for 2026-09-01 (cutoff 2026-08-31).
    Dataset A ends cleanly on 2026-08-31.
    Dataset B has identical history up to 2026-08-31, plus future bars through
    Nov 2026 with a massive 50% crash starting 2026-09-01.
    Outputs for trading_date=2026-09-01 MUST be completely identical.
    """
    consts_b, p_b, i_b, b_b, _ = _build_fixture(n=290, end_date=date(2026, 11, 6), mutate_after_date="2026-08-31")
    p_a = {sym: df[df["date"] <= "2026-08-31"].copy() for sym, df in p_b.items()}
    i_a = {sym: df[df["date"] <= "2026-08-31"].copy() for sym, df in i_b.items()}
    b_a = b_b[b_b["date"] <= "2026-08-31"].copy()

    storage = WatchlistStorage(watchlists_dir=tmp_path / "wl_nla")
    cfg = WatchlistConfig()

    builder_a = WatchlistBuilder(
        market_data_service=MockMarketDataService(consts_b, p_a, b_a),
        indicator_service=MockIndicatorService(i_a),
        storage=storage,
    )
    builder_b = WatchlistBuilder(
        market_data_service=MockMarketDataService(consts_b, p_b, b_b),
        indicator_service=MockIndicatorService(i_b),
        storage=storage,
    )

    wl_a = builder_a.generate_watchlist(trading_date="2026-09-01", config=cfg, save=False)
    wl_b = builder_b.generate_watchlist(trading_date="2026-09-01", config=cfg, save=False)

    assert wl_a.market_regime == wl_b.market_regime
    assert wl_a.data_snapshot_timestamp == wl_b.data_snapshot_timestamp == "2026-08-31"
    assert [c.symbol for c in wl_a.candidates] == [c.symbol for c in wl_b.candidates]
    assert [c.score for c in wl_a.candidates] == [c.score for c in wl_b.candidates]
    assert [c.hypothetical_entry for c in wl_a.candidates] == [c.hypothetical_entry for c in wl_b.candidates]
