"""
Optional Live Integration Tests for Market Data Engine.
Runs live queries against Yahoo Finance for a minimal sample of NSE stocks.
Run with: pytest -m integration
"""

import pytest
import os
from backend.data_engine.universe_manager import StockUniverseManager
from backend.data_engine.price_collector import HistoricalPriceCollector
from backend.data_engine.fundamental_collector import FundamentalCollector
from backend.data_engine.financial_statement_collector import FinancialStatementCollector
from backend.data_engine.data_service import MarketDataService
from backend.database.connection import init_db


@pytest.mark.integration
def test_live_nifty_constituent_sync():
    """Verify live fetch or fallback of Nifty 50 constituents."""
    init_db()
    mgr = StockUniverseManager(active_universe="NIFTY_50")
    result = mgr.sync_universe_to_database()
    assert result["constituents_count"] == 50
    symbols = mgr.get_active_symbols()
    assert len(symbols) == 50
    assert "RELIANCE.NS" in symbols
    assert "TCS.NS" in symbols


@pytest.mark.integration
def test_live_price_download_sample():
    """Verify downloading 5-day prices for RELIANCE.NS and ^NSEI."""
    init_db()
    collector = HistoricalPriceCollector()
    # Test benchmark
    b_success, b_count, b_msg = collector.collect_benchmark_price()
    assert b_success is True
    assert b_count > 0

    # Test single stock
    s_success, s_count, s_msg = collector.collect_single_symbol("RELIANCE.NS")
    assert s_success is True
    assert s_count > 0


@pytest.mark.integration
def test_live_fundamentals_sample():
    """Verify downloading fundamentals for RELIANCE.NS."""
    init_db()
    collector = FundamentalCollector()
    success, fund, msg = collector.collect_single_fundamental("RELIANCE.NS", force=True)
    assert success is True
    assert fund is not None
    assert fund.symbol == "RELIANCE.NS"
    assert fund.market_cap is not None
    assert fund.market_cap > 0


@pytest.mark.integration
def test_live_statements_sample():
    """Verify downloading financial statements for RELIANCE.NS."""
    init_db()
    collector = FinancialStatementCollector()
    success, count, msg = collector.collect_statements_for_symbol("RELIANCE.NS")
    assert success is True
    assert count > 0

