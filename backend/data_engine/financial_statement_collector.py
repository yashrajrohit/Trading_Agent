"""
Financial Statement Collector Module.
Extracts annual and quarterly financial statements (Income Statement, Balance Sheet,
Cash Flow Statement) via yfinance Ticker properties and persists normalized line items.
"""

import time
from datetime import datetime
from typing import List, Dict, Any, Optional, Tuple
import pandas as pd
import yfinance as yf

from backend.config.settings import settings
from backend.data_engine.data_normalizer import DataNormalizer
from backend.data_engine.data_storage import StorageEngine
from backend.utils.logger import get_logger, log_collection_summary
from backend.utils.retry import retry_with_backoff

logger = get_logger("statement_collector")


class FinancialStatementCollector:
    """Collector for annual and quarterly corporate financial statements."""

    STATEMENT_TYPES = {
        "annual": [
            ("income_statement", "income_stmt"),
            ("balance_sheet", "balance_sheet"),
            ("cash_flow", "cashflow"),
        ],
        "quarterly": [
            ("income_statement", "quarterly_income_stmt"),
            ("balance_sheet", "quarterly_balance_sheet"),
            ("cash_flow", "quarterly_cashflow"),
        ],
    }

    def __init__(self, storage: Optional[StorageEngine] = None):
        self.storage = storage or StorageEngine()
        self.normalizer = DataNormalizer()

    @retry_with_backoff(max_retries=3, backoff_factor=1.5)
    def _fetch_statement_dataframe(self, ticker: yf.Ticker, prop_name: str) -> Optional[pd.DataFrame]:
        """Safely access yfinance statement property."""
        try:
            df = getattr(ticker, prop_name, None)
            if df is not None and isinstance(df, pd.DataFrame) and not df.empty:
                return df
            return None
        except Exception as e:
            logger.debug(f"Error accessing property {prop_name}: {e}")
            return None

    def collect_statements_for_symbol(
        self,
        symbol: str,
        collect_annual: bool = True,
        collect_quarterly: bool = True,
    ) -> Tuple[bool, int, str]:
        """
        Retrieve available annual and quarterly statements for a single stock.
        Returns: (success_bool, total_line_items_saved, message)
        """
        try:
            ticker = yf.Ticker(symbol)
            total_saved = 0

            # 1. Annual Statements
            if collect_annual:
                for stmt_type, prop in self.STATEMENT_TYPES["annual"]:
                    raw_df = self._fetch_statement_dataframe(ticker, prop)
                    if raw_df is not None:
                        records = self.normalizer.normalize_financial_statements(
                            statement_df=raw_df,
                            symbol=symbol,
                            statement_type=stmt_type,
                        )
                        count = self.storage.save_financial_statements(records, is_quarterly=False)
                        total_saved += count
                        logger.debug(f"Saved {count} annual {stmt_type} items for {symbol}")

            # 2. Quarterly Statements
            if collect_quarterly:
                for stmt_type, prop in self.STATEMENT_TYPES["quarterly"]:
                    raw_df = self._fetch_statement_dataframe(ticker, prop)
                    if raw_df is not None:
                        records = self.normalizer.normalize_financial_statements(
                            statement_df=raw_df,
                            symbol=symbol,
                            statement_type=stmt_type,
                        )
                        count = self.storage.save_financial_statements(records, is_quarterly=True)
                        total_saved += count
                        logger.debug(f"Saved {count} quarterly {stmt_type} items for {symbol}")

            if total_saved == 0:
                return False, 0, f"No financial statements found on Yahoo Finance for {symbol}"

            return True, total_saved, f"Saved {total_saved} statement items."
        except Exception as exc:
            err_msg = f"Failed to collect statements for {symbol}: {exc}"
            logger.error(err_msg)
            return False, 0, err_msg

    def collect_batch_statements(
        self,
        symbols: List[str],
        collect_annual: bool = True,
        collect_quarterly: bool = True,
    ) -> Dict[str, Any]:
        """Collect statements across an equity universe."""
        total = len(symbols)
        logger.info(f"Starting financial statement collection for {total} companies...")
        start_time = datetime.utcnow()

        successful = 0
        failed = 0
        total_items_saved = 0
        errors: List[str] = []

        for idx, sym in enumerate(symbols, 1):
            logger.info(f"Fetching statements [{idx}/{total}]: {sym}")
            success, count, msg = self.collect_statements_for_symbol(
                sym, collect_annual=collect_annual, collect_quarterly=collect_quarterly
            )
            if success:
                successful += 1
                total_items_saved += count
            else:
                failed += 1
                errors.append(f"{sym}: {msg}")

            time.sleep(settings.rate_limit_delay_seconds)

        duration = (datetime.utcnow() - start_time).total_seconds()

        summary = {
            "task_name": "FINANCIAL STATEMENT COLLECTION",
            "universe": f"{total} symbols",
            "total_symbols": total,
            "successful": successful,
            "partial": 0,
            "failed": failed,
            "records_count": total_items_saved,
            "duration_seconds": duration,
            "errors": errors,
        }
        log_collection_summary(logger, summary)
        return summary

