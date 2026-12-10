"""
Unit tests for Fundamental Data Collector and normalizer.
"""

import pytest
from unittest.mock import patch, MagicMock
from backend.data_engine.data_normalizer import DataNormalizer
from backend.data_engine.fundamental_collector import FundamentalCollector


def test_fundamental_normalization_preserves_none():
    """Verify that missing fundamental metrics remain None, never replaced with zero."""
    raw_info = {
        "shortName": "Test Corp Ltd.",
        "sector": "Technology",
        "marketCap": 500000000,
        "trailingPE": 25.5,
        # forwardPE is omitted
        # returnOnEquity is None
        "returnOnEquity": None,
        # dividendYield is NaN
        "dividendYield": float("nan"),
    }
    schema = DataNormalizer.normalize_fundamentals(raw_info, symbol="TEST.NS")

    assert schema.symbol == "TEST.NS"
    assert schema.company_name == "Test Corp Ltd."
    assert schema.market_cap == 500000000.0
    assert schema.trailing_pe == 25.5
    assert schema.forward_pe is None, "Missing forwardPE must remain None, not 0"
    assert schema.return_on_equity is None, "None returnOnEquity must remain None"
    assert schema.dividend_yield is None, "NaN dividendYield must be cleaned to None"


def test_fundamental_collector_freshness_cache():
    """Verify that fresh fundamentals are not redundantly refetched from Yahoo."""
    collector = FundamentalCollector()

    with patch.object(collector.freshness, "check_fundamental_freshness") as mock_fresh:
        mock_fresh.return_value = {"is_fresh": True, "age_days": 1.5, "status": "FRESH"}
        with patch.object(collector.storage, "load_latest_fundamentals") as mock_load:
            mock_load.return_value = MagicMock(symbol="RELIANCE.NS")
            with patch.object(collector, "_fetch_ticker_info") as mock_fetch:
                success, obj, msg = collector.collect_single_fundamental("RELIANCE.NS", force=False)
                assert success is True
                assert "cached" in msg
                mock_fetch.assert_not_called()

