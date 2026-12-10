"""
Unit tests for Central Data Service public interface.
"""

import pytest
import pandas as pd
from datetime import datetime, date
from unittest.mock import patch, MagicMock
from backend.data_engine.data_service import MarketDataService
from backend.schemas.fundamental_schema import CompanyFundamentalSchema
from backend.database.connection import init_db


@pytest.fixture(autouse=True)
def setup_db():
    init_db()


def test_data_service_reads_locally_without_api_calls():
    """Verify that querying data service reads strictly from storage and does NOT call Yahoo Finance."""
    service = MarketDataService(active_universe="NIFTY_50")

    # Mock storage return
    fake_df = pd.DataFrame({
        "date": ["2026-01-01"],
        "symbol": ["RELIANCE.NS"],
        "open": [100.0],
        "high": [105.0],
        "low": [98.0],
        "close": [102.0],
        "adj_close": [102.0],
        "volume": [10000],
        "adjustment_basis": ["unadjusted_with_adj_close"]
    })

    with patch.object(service.storage, "load_prices", return_value=fake_df) as mock_storage:
        with patch.object(service.price_collector, "collect_single_symbol") as mock_api:
            df = service.get_historical_prices("RELIANCE.NS")
            assert not df.empty
            assert len(df) == 1
            mock_storage.assert_called_once()
            mock_api.assert_not_called(), "Querying data service must NEVER trigger external API calls!"


def test_data_service_get_active_universe():
    """Verify active universe configuration getter."""
    service = MarketDataService(active_universe="NIFTY_50")
    u = service.get_active_universe()
    assert u["active_universe"] == "NIFTY_50"
    assert u["benchmark"] == "^NSEI"
    assert u["expected_constituents"] == 50


def test_data_service_get_latest_price():
    """Verify latest available price bar helper."""
    service = MarketDataService(active_universe="NIFTY_50")
    fake_df = pd.DataFrame({
        "date": ["2026-01-01", "2026-01-02"],
        "symbol": ["TCS.NS", "TCS.NS"],
        "open": [2000.0, 2020.0],
        "high": [2050.0, 2060.0],
        "low": [1990.0, 2010.0],
        "close": [2030.0, 2050.0],
        "adj_close": [2030.0, 2050.0],
        "volume": [5000, 6000],
        "adjustment_basis": ["unadjusted_with_adj_close"] * 2
    })
    with patch.object(service, "get_historical_prices", return_value=fake_df):
        latest = service.get_latest_available_price("TCS.NS")
        assert latest is not None
        assert latest["symbol"] == "TCS.NS"
        assert latest["date"] == "2026-01-02"
        assert latest["close"] == 2050.0

