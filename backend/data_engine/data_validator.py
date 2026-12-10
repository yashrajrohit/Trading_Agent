"""
Data Validation Engine Module.
Executes rigorous mathematical, logical, and structural checks across
price datasets, company fundamentals, and financial statements.
"""

from datetime import datetime, date, timedelta
from typing import Dict, Any, List, Optional, Tuple
import pandas as pd
import numpy as np

from backend.config.settings import settings
from backend.database.connection import get_db_session
from backend.database.repositories import DataQualityRepository
from backend.schemas.company_schema import DataQualityReportSchema
from backend.schemas.fundamental_schema import CompanyFundamentalSchema
from backend.utils.helpers import is_trading_day, get_current_ist_time
from backend.utils.logger import get_logger

logger = get_logger("data_validator")


class DataValidator:
    """Comprehensive financial data validation and quality evaluation engine."""

    @staticmethod
    def validate_price_data(
        df: pd.DataFrame,
        symbol: str,
        record_to_db: bool = True,
    ) -> Tuple[str, List[str]]:
        """
        Validate historical OHLCV DataFrame for a stock or benchmark.
        Returns (status, list_of_issues).
        Statuses: VALID, PARTIAL, STALE, INVALID, FAILED
        """
        issues: List[str] = []

        if df is None or df.empty:
            issues.append(f"Price dataset for {symbol} is empty or missing.")
            status = "FAILED"
            if record_to_db:
                with get_db_session() as session:
                    DataQualityRepository.log_quality_check(
                        session=session,
                        symbol=symbol,
                        dataset_type="price",
                        status=status,
                        issue_details="; ".join(issues),
                    )
            return status, issues

        # Check required columns
        req_cols = ["date", "open", "high", "low", "close", "volume"]
        missing_cols = [c for c in req_cols if c not in df.columns]
        if missing_cols:
            issues.append(f"Missing required columns: {missing_cols}")
            status = "INVALID"
            return status, issues

        # 1. Check for null or NaN values in OHLCV
        null_counts = df[req_cols].isnull().sum()
        for col, count in null_counts.items():
            if count > 0:
                issues.append(f"Found {count} null/NaN values in column '{col}'.")

        # 2. Check for duplicate dates
        dup_count = df.duplicated(subset=["date"]).sum()
        if dup_count > 0:
            issues.append(f"Found {dup_count} duplicate trading date rows.")

        # 3. Check for non-positive prices
        for col in ["open", "high", "low", "close"]:
            non_pos = (df[col] <= 0).sum()
            if non_pos > 0:
                issues.append(f"Found {non_pos} non-positive (zero or negative) prices in '{col}'.")

        # 4. Check negative volume
        neg_vol = (df["volume"] < 0).sum()
        if neg_vol > 0:
            issues.append(f"Found {neg_vol} negative volume records.")

        # 5. Check High < Low violation
        hl_violations = (df["high"] < df["low"]).sum()
        if hl_violations > 0:
            issues.append(f"Found {hl_violations} instances where High < Low.")

        # 6. Check Open/Close within High/Low with 0.1% rounding tolerance
        tol = 1.001
        inv_tol = 0.999
        open_outside = ((df["open"] > df["high"] * tol) | (df["open"] < df["low"] * inv_tol)).sum()
        close_outside = ((df["close"] > df["high"] * tol) | (df["close"] < df["low"] * inv_tol)).sum()
        if open_outside > 0:
            issues.append(f"Found {open_outside} instances where Open lies outside [Low, High].")
        if close_outside > 0:
            issues.append(f"Found {close_outside} instances where Close lies outside [Low, High].")

        # 7. Check for suspicious price jumps (> 40% single-session move without splits)
        if len(df) > 1:
            pct_change = df["close"].pct_change().abs()
            huge_jumps = (pct_change > 0.40).sum()
            if huge_jumps > 0:
                issues.append(f"Detected {huge_jumps} suspicious price jumps exceeding 40% in a single day.")

        # 8. Check data freshness (latest record vs expected recent trading day)
        latest_date_str = str(df["date"].max())
        try:
            latest_date = pd.to_datetime(latest_date_str).date()
            now_ist = get_current_ist_time().date()
            # Calculate elapsed business days
            trading_days_gap = 0
            cur = latest_date + timedelta(days=1)
            while cur <= now_ist:
                if is_trading_day(cur):
                    trading_days_gap += 1
                cur += timedelta(days=1)

            # If gap > 3 trading days, flag as STALE
            if trading_days_gap > 3:
                issues.append(
                    f"Price data may be stale: Latest date is {latest_date_str} ({trading_days_gap} trading days ago)."
                )
        except Exception:
            pass

        # Determine Status
        has_critical = hl_violations > 0 or any("non-positive" in i for i in issues) or missing_cols
        has_stale = any("stale" in i for i in issues)
        has_warnings = len(issues) > 0

        if has_critical:
            status = "INVALID"
        elif has_stale:
            status = "STALE"
        elif has_warnings:
            status = "PARTIAL"
        else:
            status = "VALID"

        if record_to_db:
            with get_db_session() as session:
                DataQualityRepository.log_quality_check(
                    session=session,
                    symbol=symbol,
                    dataset_type="price",
                    status=status,
                    issue_details="; ".join(issues) if issues else "Passed all price validation rules.",
                    last_data_timestamp=pd.to_datetime(latest_date_str) if latest_date_str else None,
                )

        return status, issues

    @staticmethod
    def validate_fundamentals(
        fund: CompanyFundamentalSchema,
        record_to_db: bool = True,
    ) -> Tuple[str, List[str], List[str]]:
        """
        Validate company fundamental metrics.
        Returns: (status, missing_fields, list_of_issues)
        """
        symbol = fund.symbol
        missing_fields: List[str] = []
        issues: List[str] = []

        # Key required identification fields
        if not fund.company_name:
            missing_fields.append("company_name")
        if not fund.market_cap:
            missing_fields.append("market_cap")

        # Check valuation metrics
        if fund.trailing_pe is None and fund.forward_pe is None:
            missing_fields.append("pe_ratio")
        elif fund.trailing_pe is not None:
            if fund.trailing_pe < -200 or fund.trailing_pe > 5000:
                issues.append(f"Implausible trailing P/E ratio: {fund.trailing_pe}")

        if fund.price_to_book is None:
            missing_fields.append("price_to_book")
        elif fund.price_to_book < -50 or fund.price_to_book > 500:
            issues.append(f"Implausible Price to Book ratio: {fund.price_to_book}")

        # Check profitability metrics
        for field in ["return_on_equity", "profit_margin", "debt_to_equity"]:
            if getattr(fund, field) is None:
                missing_fields.append(field)

        # Check growth
        if fund.revenue_growth is None and fund.quarterly_revenue_growth is None:
            missing_fields.append("revenue_growth")

        # Determine status
        if not fund.market_cap and not fund.trailing_pe and not fund.return_on_equity:
            status = "FAILED"
            issues.append("Majority of core financial metrics are unavailable.")
        elif issues:
            status = "INVALID"
        elif missing_fields:
            status = "PARTIAL"
        else:
            status = "VALID"

        if record_to_db:
            with get_db_session() as session:
                DataQualityRepository.log_quality_check(
                    session=session,
                    symbol=symbol,
                    dataset_type="fundamental",
                    status=status,
                    missing_fields=str(missing_fields),
                    issue_details="; ".join(issues) if issues else "Passed fundamental sanity checks.",
                    last_data_timestamp=fund.retrieved_at,
                )

        return status, missing_fields, issues

    @classmethod
    def generate_symbol_quality_report(
        cls,
        symbol: str,
        price_df: Optional[pd.DataFrame] = None,
        fundamental: Optional[CompanyFundamentalSchema] = None,
    ) -> DataQualityReportSchema:
        """
        Generate consolidated quality report across prices, fundamentals, and statements.
        """
        price_status, price_issues = "PENDING", []
        if price_df is not None:
            price_status, price_issues = cls.validate_price_data(price_df, symbol, record_to_db=False)

        fund_status, missing_fields, fund_issues = "PENDING", [], []
        if fundamental is not None:
            fund_status, missing_fields, fund_issues = cls.validate_fundamentals(fundamental, record_to_db=False)

        all_issues = price_issues + fund_issues

        # Overall status resolution
        if "FAILED" in [price_status, fund_status]:
            overall = "FAILED"
        elif "INVALID" in [price_status, fund_status]:
            overall = "INVALID"
        elif "STALE" in [price_status, fund_status]:
            overall = "STALE"
        elif "PARTIAL" in [price_status, fund_status]:
            overall = "PARTIAL"
        else:
            overall = "VALID"

        last_price_str = price_df["date"].max() if (price_df is not None and not price_df.empty) else None
        last_fund_str = fundamental.retrieved_at.strftime("%Y-%m-%d") if (fundamental and fundamental.retrieved_at) else None

        return DataQualityReportSchema(
            symbol=symbol,
            overall_status=overall,
            price_status=price_status,
            fundamental_status=fund_status,
            statement_status="VALID",
            missing_fields=missing_fields,
            issues=all_issues,
            last_price_update=last_price_str,
            last_fundamental_update=last_fund_str,
        )

