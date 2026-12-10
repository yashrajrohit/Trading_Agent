"""
Data Freshness and Caching Manager.
Tracks data freshness against NSE market session hours, weekends, and holidays,
allowing downstream AI agents to determine data currency without redundant API calls.
"""

from datetime import datetime, date, timedelta
from typing import Dict, Any, Optional
import pandas as pd

from backend.config.settings import settings
from backend.data_engine.data_storage import StorageEngine
from backend.database.connection import get_db_session
from backend.database.repositories import FundamentalRepository, StockRepository
from backend.utils.helpers import (
    get_current_ist_time,
    is_trading_day,
    is_market_closed_now,
    MARKET_CLOSE_TIME,
)
from backend.utils.logger import get_logger

logger = get_logger("data_freshness")


class DataFreshnessManager:
    """Evaluates freshness status of stored market and fundamental data."""

    def __init__(self, storage: Optional[StorageEngine] = None):
        self.storage = storage or StorageEngine()

    @staticmethod
    def get_expected_latest_trading_date() -> date:
        """
        Calculate the most recent date for which a completed market session should exist.
        Takes into account current IST time, weekends, and holidays.
        """
        now = get_current_ist_time()
        today = now.date()
        current_time = now.time()

        # If today is a trading day and market has completed session (> 15:30 IST)
        if is_trading_day(today) and current_time >= MARKET_CLOSE_TIME:
            return today

        # Otherwise look back to the most recent completed trading session
        check_date = today - timedelta(days=1)
        while not is_trading_day(check_date):
            check_date -= timedelta(days=1)
        return check_date

    def check_price_freshness(self, symbol: str, is_benchmark: bool = False) -> Dict[str, Any]:
        """
        Check if stored Parquet price data for symbol is up to date with the exchange calendar.
        """
        latest_stored_date = self.storage.get_latest_stored_date(symbol, is_benchmark=is_benchmark)
        expected_date = self.get_expected_latest_trading_date()

        if latest_stored_date is None:
            return {
                "symbol": symbol,
                "status": "MISSING",
                "latest_stored_date": None,
                "expected_date": str(expected_date),
                "is_fresh": False,
                "days_behind": None,
            }

        days_diff = (expected_date - latest_stored_date).days

        if latest_stored_date >= expected_date:
            status = "FRESH"
            is_fresh = True
        elif days_diff <= 3:  # Within a couple of days (e.g. over weekend or holiday transition)
            status = "SLIGHTLY_BEHIND"
            is_fresh = False
        else:
            status = "STALE"
            is_fresh = False

        return {
            "symbol": symbol,
            "status": status,
            "latest_stored_date": str(latest_stored_date),
            "expected_date": str(expected_date),
            "is_fresh": is_fresh,
            "days_behind": days_diff,
        }

    def check_fundamental_freshness(self, symbol: str) -> Dict[str, Any]:
        """
        Check if SQLite fundamentals snapshot for symbol is within freshness threshold.
        """
        with get_db_session() as session:
            fund = FundamentalRepository.get_latest_fundamentals(session, symbol)
            retrieved_at = fund.retrieved_at if fund else None

        if not retrieved_at:
            return {
                "symbol": symbol,
                "status": "MISSING",
                "last_retrieved": None,
                "is_fresh": False,
                "age_days": None,
            }

        now = datetime.utcnow()
        age_days = (now - retrieved_at).total_seconds() / 86400.0
        max_age = settings.fundamental_freshness_days

        is_fresh = age_days <= max_age
        status = "FRESH" if is_fresh else "STALE"

        return {
            "symbol": symbol,
            "status": status,
            "last_retrieved": retrieved_at.isoformat(),
            "is_fresh": is_fresh,
            "age_days": round(age_days, 1),
        }

