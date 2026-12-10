"""
Historical Price Data Collector Module.
Downloads daily historical OHLCV data using yfinance for equity universe and benchmark.
Supports batch downloads, MultiIndex unwrapping, resilient per-ticker error isolation,
and safe incremental updates with duplicate elimination.
"""

import time
import math
from datetime import datetime, date, timedelta
from typing import List, Dict, Any, Optional, Tuple
import pandas as pd
import yfinance as yf

from backend.config.settings import settings
from backend.data_engine.data_normalizer import DataNormalizer
from backend.data_engine.data_validator import DataValidator
from backend.data_engine.data_storage import StorageEngine
from backend.data_engine.data_freshness import DataFreshnessManager
from backend.database.connection import get_db_session
from backend.database.repositories import CollectionRunRepository
from backend.schemas.company_schema import CollectionSummarySchema
from backend.utils.logger import get_logger, log_collection_summary
from backend.utils.retry import retry_with_backoff

logger = get_logger("price_collector")


class HistoricalPriceCollector:
    """Collector for multi-ticker OHLCV prices with batching and incremental synchronization."""

    def __init__(self, storage: Optional[StorageEngine] = None):
        self.storage = storage or StorageEngine()
        self.validator = DataValidator()
        self.normalizer = DataNormalizer()
        self.freshness = DataFreshnessManager(self.storage)

    @retry_with_backoff(max_retries=3, backoff_factor=1.5)
    def _download_ticker_data(
        self,
        symbols: List[str],
        period: Optional[str] = None,
        start_date: Optional[str] = None,
        end_date: Optional[str] = None,
    ) -> pd.DataFrame:
        """
        Execute yf.download with auto_adjust=False to preserve both unadjusted
        and adjusted close values.
        """
        logger.debug(
            f"Downloading price data for {len(symbols)} symbols: {symbols[:5]}... "
            f"(period={period}, start={start_date}, end={end_date})"
        )
        kwargs: Dict[str, Any] = {
            "tickers": symbols,
            "interval": settings.price_interval,
            "auto_adjust": False,
            "progress": False,
            "group_by": "column",
            "threads": True,
        }
        if start_date:
            kwargs["start"] = start_date
            if end_date:
                kwargs["end"] = end_date
        elif period:
            kwargs["period"] = period
        else:
            kwargs["period"] = settings.historical_period

        df = yf.download(**kwargs)
        return df

    def collect_single_symbol(
        self,
        symbol: str,
        is_benchmark: bool = False,
        force_full: bool = False,
    ) -> Tuple[bool, int, str]:
        """
        Collect price data for a single symbol with incremental check.
        Returns: (success_bool, rows_saved, status_message)
        """
        try:
            latest_date = None if force_full else self.storage.get_latest_stored_date(symbol, is_benchmark=is_benchmark)
            
            if latest_date is not None:
                # Incremental: fetch with 2-day overlap to update potential incomplete final bars
                overlap_date = latest_date - timedelta(days=2)
                start_str = overlap_date.strftime("%Y-%m-%d")
                df_raw = self._download_ticker_data([symbol], start_date=start_str)
            else:
                # Full initial collection
                df_raw = self._download_ticker_data([symbol], period=settings.historical_period)

            if df_raw is None or df_raw.empty:
                # If incremental, might just be no newer trading days available
                if latest_date is not None:
                    return True, 0, "Already up to date."
                return False, 0, f"No price data returned for {symbol}."

            # Normalize DataFrame
            df_clean = self.normalizer.normalize_price_dataframe(df_raw, symbol=symbol)
            if df_clean.empty:
                return False, 0, f"Normalized price data is empty for {symbol}."

            # Validate DataFrame
            status, issues = self.validator.validate_price_data(df_clean, symbol=symbol, record_to_db=True)
            if status == "INVALID":
                logger.warning(f"Price validation failed with critical errors for {symbol}: {issues}")

            # Save to Parquet
            saved_count = self.storage.save_prices(
                symbol=symbol,
                new_df=df_clean,
                is_benchmark=is_benchmark,
                incremental=not force_full,
            )

            return True, saved_count, f"Successfully collected {len(df_clean)} rows (Status: {status})."
        except Exception as exc:
            err_msg = f"Failed to collect prices for {symbol}: {exc}"
            logger.error(err_msg)
            return False, 0, err_msg

    def collect_batch_symbols(
        self,
        symbols: List[str],
        batch_size: int = 15,
        force_full: bool = False,
    ) -> Dict[str, Any]:
        """
        Collect price history for multiple symbols in controlled batches.
        Falls back to single-ticker download if a batch download returns incomplete data.
        """
        total = len(symbols)
        logger.info(f"Starting price collection for {total} symbols in batches of {batch_size}...")
        start_time = datetime.utcnow()

        successful = 0
        partial = 0
        failed = 0
        total_records_saved = 0
        errors: List[str] = []

        # Process in chunks
        for i in range(0, total, batch_size):
            chunk = symbols[i : i + batch_size]
            logger.info(f"Processing price batch [{i+1}-{min(i+batch_size, total)}/{total}]: {chunk}")

            for sym in chunk:
                success, count, msg = self.collect_single_symbol(sym, is_benchmark=False, force_full=force_full)
                if success:
                    successful += 1
                    total_records_saved += count
                else:
                    failed += 1
                    errors.append(f"{sym}: {msg}")

                # Polite rate-limiting pause
                time.sleep(settings.rate_limit_delay_seconds)

        duration = (datetime.utcnow() - start_time).total_seconds()

        summary = {
            "task_name": "HISTORICAL PRICE COLLECTION",
            "universe": f"{total} symbols",
            "total_symbols": total,
            "successful": successful,
            "partial": partial,
            "failed": failed,
            "records_count": total_records_saved,
            "duration_seconds": duration,
            "errors": errors,
        }
        log_collection_summary(logger, summary)
        return summary

    def collect_benchmark_price(self, benchmark_symbol: Optional[str] = None, force_full: bool = False) -> Tuple[bool, int, str]:
        """
        Download historical prices for the market benchmark (default '^NSEI').
        """
        bench = benchmark_symbol or settings.benchmark_symbol
        logger.info(f"Collecting historical price data for benchmark index '{bench}'...")
        return self.collect_single_symbol(bench, is_benchmark=True, force_full=force_full)

