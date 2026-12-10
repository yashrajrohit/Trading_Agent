"""
Eligibility Engine for Stock Scanner.
Validates universe membership, historical price depth, data freshness,
liquidity thresholds, and indicator availability before scoring.
"""

from typing import Dict, Any, List, Optional, Tuple
from datetime import datetime, date, timedelta
import pandas as pd
import numpy as np

from backend.stock_scanner.scanner_config import ScannerConfig
from backend.stock_scanner.schemas.scanner_schema import EligibilityStatus, ExcludedStock
from backend.utils.logger import get_logger

logger = get_logger("eligibility_engine")


class EligibilityResult:
    """Encapsulates eligibility evaluation result for a constituent."""

    def __init__(
        self,
        is_eligible: bool,
        status: EligibilityStatus,
        reason: Optional[str] = None,
        missing_fields: Optional[List[str]] = None,
        data_quality_issues: Optional[List[str]] = None,
        average_daily_turnover_cr: Optional[float] = None,
        latest_date: Optional[str] = None,
        latest_close: Optional[float] = None,
        details: Optional[str] = None,
    ):
        self.is_eligible = is_eligible
        self.status = status
        self.reason = reason or "Eligible for scanning and ranking"
        self.missing_fields = missing_fields or []
        self.data_quality_issues = data_quality_issues or []
        self.average_daily_turnover_cr = average_daily_turnover_cr
        self.latest_date = latest_date
        self.latest_close = latest_close
        self.details = details

    def to_excluded_stock(self, symbol: str, company_name: Optional[str] = None) -> ExcludedStock:
        """Converts ineligibility into an ExcludedStock audit record."""
        return ExcludedStock(
            symbol=symbol,
            company_name=company_name,
            exclusion_reason=self.reason,
            missing_fields=self.missing_fields,
            data_quality_issues=self.data_quality_issues,
            details=self.details,
        )


class EligibilityEngine:
    """
    Evaluates individual stocks or universe constituents against strict
    data integrity and liquidity prerequisites.
    """

    def __init__(self, config: Optional[ScannerConfig] = None):
        self.config = config or ScannerConfig()

    def evaluate_stock(
        self,
        symbol: str,
        company_info: Optional[Dict[str, Any]],
        price_df: Optional[pd.DataFrame],
        latest_indicator_summary: Optional[Any],
        benchmark_latest_date: Optional[date] = None,
    ) -> EligibilityResult:
        """
        Runs comprehensive eligibility checks on a constituent.
        """
        # 1. Constituent metadata check
        if not company_info:
            return EligibilityResult(
                is_eligible=False,
                status=EligibilityStatus.INACTIVE_CONSTITUENT,
                reason="Stock metadata or constituent record not found in database",
                missing_fields=["company_info"],
            )

        is_active = company_info.get("is_active", True)
        if not is_active:
            return EligibilityResult(
                is_eligible=False,
                status=EligibilityStatus.INACTIVE_CONSTITUENT,
                reason=f"Constituent '{symbol}' is marked inactive in universe",
                details="Deactivated during index rebalancing",
            )

        # 2. Historical price data presence and depth
        if price_df is None or price_df.empty:
            return EligibilityResult(
                is_eligible=False,
                status=EligibilityStatus.MISSING_PRICE_DATA,
                reason=f"No historical price data found for '{symbol}'",
                missing_fields=["price_history"],
            )

        session_count = len(price_df)
        if session_count < self.config.min_historical_sessions:
            return EligibilityResult(
                is_eligible=False,
                status=EligibilityStatus.INSUFFICIENT_HISTORY,
                reason=f"Insufficient history: {session_count} sessions available, required {self.config.min_historical_sessions}",
                details=f"Available: {session_count}, Required: {self.config.min_historical_sessions}",
            )

        # 3. Essential OHLCV column checks
        required_cols = {"open", "high", "low", "close", "volume"}
        missing_cols = list(required_cols - set(price_df.columns))
        if missing_cols:
            return EligibilityResult(
                is_eligible=False,
                status=EligibilityStatus.MISSING_PRICE_DATA,
                reason=f"Missing essential price columns: {missing_cols}",
                missing_fields=missing_cols,
            )

        # 4. Price & Volume validity check on latest session
        latest_row = price_df.iloc[-1]
        latest_close = float(latest_row["close"])
        latest_volume = float(latest_row["volume"])

        if np.isnan(latest_close) or latest_close <= 0:
            return EligibilityResult(
                is_eligible=False,
                status=EligibilityStatus.MISSING_PRICE_DATA,
                reason=f"Invalid or non-positive latest closing price ({latest_close})",
                data_quality_issues=["non_positive_close"],
            )

        # 5. Data freshness check (relative to benchmark or calendar)
        latest_ts = latest_row["date"] if "date" in price_df.columns else price_df.index[-1]
        stock_latest_date: date
        if isinstance(latest_ts, (datetime, pd.Timestamp)):
            stock_latest_date = latest_ts.date()
        elif isinstance(latest_ts, date):
            stock_latest_date = latest_ts
        else:
            try:
                stock_latest_date = pd.to_datetime(latest_ts).date()
            except Exception:
                stock_latest_date = date.today()

        if benchmark_latest_date is not None:
            day_diff = (benchmark_latest_date - stock_latest_date).days
            # If stock is lagging benchmark by more than 7 calendar days
            if day_diff > 7:
                return EligibilityResult(
                    is_eligible=False,
                    status=EligibilityStatus.STALE_DATA,
                    reason=f"Price data is stale ({stock_latest_date} vs benchmark {benchmark_latest_date}, lag: {day_diff} days)",
                    data_quality_issues=[f"lag_{day_diff}_days"],
                    latest_date=stock_latest_date.isoformat(),
                    latest_close=latest_close,
                )

        # 6. Liquidity evaluation: 20-day Average Daily Turnover in ₹ Crores
        # Turnover = Close * Volume. 1 Crore = 10,000,000 INR
        lookback_window = min(20, len(price_df))
        recent_df = price_df.iloc[-lookback_window:]
        daily_turnover_inr = recent_df["close"] * recent_df["volume"]
        avg_turnover_cr = float(daily_turnover_inr.mean() / 1e7)

        if avg_turnover_cr < self.config.min_average_daily_turnover_cr:
            return EligibilityResult(
                is_eligible=False,
                status=EligibilityStatus.FAILED_LIQUIDITY_FILTER,
                reason=f"Average daily turnover ₹{avg_turnover_cr:.2f} Cr below threshold of ₹{self.config.min_average_daily_turnover_cr:.2f} Cr",
                average_daily_turnover_cr=round(avg_turnover_cr, 2),
                latest_date=stock_latest_date.isoformat(),
                latest_close=latest_close,
            )

        # 7. Technical Indicator availability check
        if latest_indicator_summary is None:
            return EligibilityResult(
                is_eligible=False,
                status=EligibilityStatus.MISSING_INDICATOR_DATA,
                reason=f"Technical indicators have not been calculated for '{symbol}'",
                missing_fields=["indicators"],
                average_daily_turnover_cr=round(avg_turnover_cr, 2),
                latest_date=stock_latest_date.isoformat(),
                latest_close=latest_close,
            )

        # Stock passed all primary eligibility gates
        return EligibilityResult(
            is_eligible=True,
            status=EligibilityStatus.ELIGIBLE,
            reason="Constituent meets all universe, data depth, freshness, and liquidity requirements",
            average_daily_turnover_cr=round(avg_turnover_cr, 2),
            latest_date=stock_latest_date.isoformat(),
            latest_close=latest_close,
        )
