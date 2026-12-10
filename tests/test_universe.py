"""
Unit tests for Stock Universe Manager and symbol mapping.
"""

import pytest
from unittest.mock import patch
from backend.config.stock_universe import (
    nse_to_yahoo_symbol,
    yahoo_to_nse_symbol,
    BUNDLED_NIFTY50_CONSTITUENTS,
)
from backend.data_engine.universe_manager import StockUniverseManager


def test_nse_to_yahoo_symbol_conversion():
    """Verify conversion of standard and special NSE tickers."""
    assert nse_to_yahoo_symbol("RELIANCE") == "RELIANCE.NS"
    assert nse_to_yahoo_symbol("TCS") == "TCS.NS"
    assert nse_to_yahoo_symbol("M&M") == "M&M.NS"
    assert nse_to_yahoo_symbol("BAJAJ-AUTO") == "BAJAJ-AUTO.NS"
    # Should not double-append suffix
    assert nse_to_yahoo_symbol("INFY.NS") == "INFY.NS"


def test_yahoo_to_nse_symbol_conversion():
    """Verify reverse extraction of pure NSE symbol."""
    assert yahoo_to_nse_symbol("RELIANCE.NS") == "RELIANCE"
    assert yahoo_to_nse_symbol("M&M.NS") == "M&M"
    assert yahoo_to_nse_symbol("BAJAJ-AUTO.NS") == "BAJAJ-AUTO"


def test_nifty50_bundled_snapshot_integrity():
    """Verify bundled in-memory snapshot has 50 unique valid constituents."""
    assert len(BUNDLED_NIFTY50_CONSTITUENTS) == 50
    symbols = [c["symbol"] for c in BUNDLED_NIFTY50_CONSTITUENTS]
    assert len(symbols) == len(set(symbols)), "Constituent symbols must be unique"
    for c in BUNDLED_NIFTY50_CONSTITUENTS:
        assert c["symbol"], "Symbol must not be empty"
        assert c["company_name"], "Company name must not be empty"


def test_universe_manager_fallback():
    """Test that universe manager falls back to bundled snapshot when remote fails."""
    mgr = StockUniverseManager(active_universe="NIFTY_50")
    
    with patch.object(mgr, "_fetch_official_constituents", side_effect=Exception("Network error")):
        with patch.object(mgr, "_load_snapshot_file", return_value=None):
            constituents, source, timestamp = mgr.fetch_constituents()
            assert len(constituents) == 50
            assert "Bundled Authoritative Snapshot" in source
            assert timestamp is not None

