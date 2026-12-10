"""
Fundamental Data Collector Module.
Retrieves company profiles, valuation multiples, profitability, financial health,
growth metrics, and dividend stats via yfinance Ticker interface.
Includes caching, exponential backoff, rate limiting, and raw response auditing.
"""

import json
import time
from datetime import datetime
from typing import List, Dict, Any, Optional, Tuple
import yfinance as yf

from backend.config.settings import settings
from backend.data_engine.data_normalizer import DataNormalizer
from backend.data_engine.data_validator import DataValidator
from backend.data_engine.data_storage import StorageEngine
from backend.data_engine.data_freshness import DataFreshnessManager
from backend.schemas.fundamental_schema import CompanyFundamentalSchema
from backend.utils.logger import get_logger, log_collection_summary
from backend.utils.retry import retry_with_backoff

logger = get_logger("fundamental_collector")


class FundamentalCollector:
    """Collector for company-level fundamental indicators and valuation ratios."""

    def __init__(self, storage: Optional[StorageEngine] = None):
        self.storage = storage or StorageEngine()
        self.validator = DataValidator()
        self.normalizer = DataNormalizer()
        self.freshness = DataFreshnessManager(self.storage)

    @retry_with_backoff(max_retries=3, backoff_factor=1.5)
    def _fetch_ticker_info(self, symbol: str) -> Dict[str, Any]:
        """Fetch raw info dictionary from yfinance Ticker."""
        ticker = yf.Ticker(symbol)
        info = ticker.info
        if not info or not isinstance(info, dict) or len(info) == 0:
            raise ValueError(f"Empty fundamental info returned by yfinance for {symbol}")
        return info

    def collect_single_fundamental(
        self,
        symbol: str,
        force: bool = False,
    ) -> Tuple[bool, Optional[CompanyFundamentalSchema], str]:
        """
        Collect fundamentals for a single ticker with freshness caching.
        Returns: (success_bool, schema_object_or_none, status_message)
        """
        if not force:
            freshness_info = self.freshness.check_fundamental_freshness(symbol)
            if freshness_info["is_fresh"]:
                logger.debug(f"Fundamentals for {symbol} are fresh ({freshness_info['age_days']} days old). Skipping fetch.")
                cached = self.storage.load_latest_fundamentals(symbol)
                return True, cached, "Data is fresh (cached)."

        try:
            raw_info = self._fetch_ticker_info(symbol)
            normalized = self.normalizer.normalize_fundamentals(raw_info, symbol=symbol)

            # Validate
            status, missing_fields, issues = self.validator.validate_fundamentals(normalized, record_to_db=True)
            if status in ["FAILED", "INVALID"]:
                logger.warning(f"Fundamental validation flagged {symbol} with status '{status}': {issues}")

            # Persist to SQLite
            raw_json_str = None
            try:
                # Store a clean serializable subset of raw info
                clean_raw = {k: v for k, v in raw_info.items() if isinstance(v, (str, int, float, bool, list, dict))}
                raw_json_str = json.dumps(clean_raw)
            except Exception:
                pass

            self.storage.save_fundamentals(symbol, normalized, raw_info_json=raw_json_str)

            return True, normalized, f"Successfully collected fundamentals (Status: {status})."
        except Exception as exc:
            err_msg = f"Failed to collect fundamentals for {symbol}: {exc}"
            logger.error(err_msg)
            return False, None, err_msg

    def collect_batch_fundamentals(
        self,
        symbols: List[str],
        force: bool = False,
    ) -> Dict[str, Any]:
        """
        Collect company fundamentals across a list of symbols with polite pacing.
        """
        total = len(symbols)
        logger.info(f"Starting fundamentals collection for {total} companies...")
        start_time = datetime.utcnow()

        successful = 0
        partial = 0
        failed = 0
        errors: List[str] = []

        for idx, sym in enumerate(symbols, 1):
            logger.info(f"Fetching fundamentals [{idx}/{total}]: {sym}")
            success, fund_obj, msg = self.collect_single_fundamental(sym, force=force)

            if success:
                successful += 1
            else:
                failed += 1
                errors.append(f"{sym}: {msg}")

            # Polite rate-limiting pause
            time.sleep(settings.rate_limit_delay_seconds)

        duration = (datetime.utcnow() - start_time).total_seconds()

        summary = {
            "task_name": "COMPANY FUNDAMENTALS COLLECTION",
            "universe": f"{total} symbols",
            "total_symbols": total,
            "successful": successful,
            "partial": partial,
            "failed": failed,
            "records_count": successful,
            "duration_seconds": duration,
            "errors": errors,
        }
        log_collection_summary(logger, summary)
        return summary

