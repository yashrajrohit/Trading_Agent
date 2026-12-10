"""
Unit tests for SQLite database and Parquet storage engine.
"""

import pytest
import pandas as pd
from datetime import datetime, date
from backend.data_engine.data_storage import StorageEngine
from backend.database.connection import init_db, get_db_session
from backend.database.repositories import (
    StockRepository,
    FundamentalRepository,
    FinancialStatementRepository,
)
from backend.schemas.fundamental_schema import CompanyFundamentalSchema


@pytest.fixture(autouse=True)
def setup_test_db():
    """Ensure database schema is created."""
    init_db()


def test_stock_and_membership_history_retention():
    """Verify that updating index membership preserves historical records without silent overwrite."""
    with get_db_session() as session:
        # Initial stock creation
        StockRepository.upsert_stock(
            session=session,
            symbol="RELIANCE.NS",
            nse_symbol="RELIANCE",
            company_name="Reliance Industries Ltd.",
        )
        # Initial sync: RELIANCE.NS is active
        StockRepository.sync_index_membership(
            session=session,
            index_name="TEST_INDEX",
            constituent_symbols=["RELIANCE.NS"],
            source="Test Source",
            effective_date=date(2025, 1, 1),
        )

        # Later sync: RELIANCE.NS is no longer in list (simulating index rebalancing)
        StockRepository.sync_index_membership(
            session=session,
            index_name="TEST_INDEX",
            constituent_symbols=[],
            source="Rebalance Source",
            effective_date=date(2025, 6, 1),
        )

        active = StockRepository.get_active_constituents(session, "TEST_INDEX")
        assert len(active) == 0, "Stock should no longer be active in TEST_INDEX"

        # Check that stock still exists in master stocks table
        stock = StockRepository.get_stock(session, "RELIANCE.NS")
        assert stock is not None
        assert stock.company_name == "Reliance Industries Ltd."


def test_parquet_atomic_save_and_filter(tmp_path):
    """Test saving and loading Parquet data with date filtering."""
    storage = StorageEngine(prices_dir=tmp_path / "prices", benchmarks_dir=tmp_path / "benchmarks")

    df = pd.DataFrame({
        "date": ["2026-01-01", "2026-01-02", "2026-01-03", "2026-01-04"],
        "symbol": ["INFY.NS"] * 4,
        "open": [1500.0, 1510.0, 1520.0, 1530.0],
        "high": [1520.0, 1530.0, 1540.0, 1550.0],
        "low": [1490.0, 1500.0, 1510.0, 1520.0],
        "close": [1515.0, 1525.0, 1535.0, 1545.0],
        "adj_close": [1515.0, 1525.0, 1535.0, 1545.0],
        "volume": [50000, 60000, 55000, 58000],
        "adjustment_basis": ["unadjusted_with_adj_close"] * 4
    })
    storage.save_prices("INFY.NS", df)

    # Filter by date range
    loaded_filtered = storage.load_prices("INFY.NS", start_date=date(2026, 1, 2), end_date=date(2026, 1, 3))
    assert len(loaded_filtered) == 2
    assert list(loaded_filtered["date"]) == ["2026-01-02", "2026-01-03"]


def test_financial_statement_persistence():
    """Verify storing and loading annual statement line items."""
    test_symbol = "TEST_CORP.NS"
    records = [
        {
            "symbol": test_symbol,
            "statement_type": "income_statement",
            "period_ending": date(2025, 3, 31),
            "metric_name": "TotalRevenue",
            "metric_value": 240000000000.0,
            "currency": "INR",
            "retrieved_at": datetime.utcnow(),
        },
        {
            "symbol": test_symbol,
            "statement_type": "income_statement",
            "period_ending": date(2025, 3, 31),
            "metric_name": "NetIncome",
            "metric_value": 45000000000.0,
            "currency": "INR",
            "retrieved_at": datetime.utcnow(),
        }
    ]
    with get_db_session() as session:
        count = FinancialStatementRepository.save_statement_records(session, records, is_quarterly=False)
        assert count == 2

        loaded = FinancialStatementRepository.get_statements(session, test_symbol, "income_statement", is_quarterly=False)
        assert len(loaded) == 2
        metric_names = [m.metric_name for m in loaded]
        assert "TotalRevenue" in metric_names
        assert "NetIncome" in metric_names
