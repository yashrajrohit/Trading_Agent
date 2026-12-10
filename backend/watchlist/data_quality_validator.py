"""
Data Quality Validator for PS-02 Pre-Market Watchlist Builder.
Performs strict OHLCV integrity, indicator warm-up (via INDICATOR_METADATA registry),
freshness, discontinuity, and symbol consistency checks prior to candidate scoring.
"""

from datetime import date, timedelta
from typing import Dict, Any, List, Optional, Set
import math
import pandas as pd
import numpy as np

from backend.indicators.indicator_registry import INDICATOR_METADATA
from backend.utils.helpers import is_trading_day, clean_numeric
from backend.watchlist.watchlist_config import WatchlistConfig
from backend.watchlist.schemas.watchlist_schema import (
    DataQualityStatus,
    DataQualityAssessment,
    RejectionReason,
)


CORE_REQUIRED_INDICATORS: List[str] = [
    "sma_20",
    "sma_50",
    "ema_20",
    "rsi_14",
    "atr_14",
    "volume_sma_20",
    "relative_volume",
]

OPTIONAL_INDICATORS: List[str] = [
    "sma_200",
    "ema_50",
    "macd",
    "macd_signal",
    "macd_histogram",
    "bollinger_upper",
    "bollinger_middle",
    "bollinger_lower",
    "bollinger_bandwidth",
    "bollinger_percent_b",
    "historical_volatility",
    "relative_strength_20d",
    "relative_strength_60d",
]


class DataQualityValidator:
    """Validates OHLCV and Technical Indicator datasets before screening & scoring."""

    def __init__(self, config: Optional[WatchlistConfig] = None):
        self.config = config or WatchlistConfig()

    def validate_candidate(
        self,
        symbol: str,
        price_df: Optional[pd.DataFrame],
        indicator_df: Optional[pd.DataFrame],
        expected_cutoff_date: Optional[date] = None,
    ) -> DataQualityAssessment:
        """
        Validate OHLCV and indicator history up to the cutoff date.
        Returns DataQualityAssessment with VALID, PARTIALLY_VALID, or INVALID status
        and machine-readable rejection reasons.
        """
        critical_reasons: List[RejectionReason] = []
        warning_reasons: List[RejectionReason] = []
        issues: List[str] = []
        missing_indicators: List[str] = []
        warmup_incomplete: List[str] = []

        # 1. Presence check
        if price_df is None or price_df.empty:
            return DataQualityAssessment(
                symbol=symbol,
                status=DataQualityStatus.INVALID,
                rejection_reasons=[RejectionReason.INSUFFICIENT_HISTORY],
                issue_details=[f"No OHLCV price history available for {symbol}"],
                observed_sessions=0,
            )

        req_ohlcv = ["date", "open", "high", "low", "close", "volume"]
        missing_cols = [c for c in req_ohlcv if c not in price_df.columns]
        if missing_cols:
            return DataQualityAssessment(
                symbol=symbol,
                status=DataQualityStatus.INVALID,
                rejection_reasons=[RejectionReason.INVALID_OHLC],
                issue_details=[f"Missing required OHLCV columns: {missing_cols}"],
                observed_sessions=len(price_df),
            )

        observed_sessions = len(price_df)

        # 2. Symbol consistency check
        if "symbol" in price_df.columns:
            unique_syms = set(price_df["symbol"].dropna().astype(str).unique())
            if unique_syms and (symbol not in unique_syms or len(unique_syms) > 1):
                critical_reasons.append(RejectionReason.SYMBOL_MISMATCH)
                issues.append(f"Price DataFrame symbol mismatch: expected {symbol}, found {unique_syms}")

        if indicator_df is not None and not indicator_df.empty and "symbol" in indicator_df.columns:
            ind_syms = set(indicator_df["symbol"].dropna().astype(str).unique())
            if ind_syms and (symbol not in ind_syms or len(ind_syms) > 1):
                critical_reasons.append(RejectionReason.SYMBOL_MISMATCH)
                issues.append(f"Indicator DataFrame symbol mismatch: expected {symbol}, found {ind_syms}")

        # 3. Minimum history check
        if observed_sessions < self.config.min_history_sessions:
            critical_reasons.append(RejectionReason.INSUFFICIENT_HISTORY)
            issues.append(
                f"Insufficient history: {observed_sessions} sessions observed, requires {self.config.min_history_sessions}"
            )

        # 4. Duplicate timestamps check
        dup_dates = int(price_df.duplicated(subset=["date"]).sum())
        if dup_dates > 0:
            critical_reasons.append(RejectionReason.DUPLICATE_TIMESTAMPS)
            issues.append(f"Found {dup_dates} duplicate timestamps in price series")

        # 5. Missing OHLCV nulls / NaNs / Infs (check recent 60 sessions and latest row strictly)
        recent_slice = price_df.tail(min(60, observed_sessions))
        for col in ["open", "high", "low", "close", "volume"]:
            col_vals = recent_slice[col]
            null_cnt = int(col_vals.isna().sum())
            inf_cnt = int(np.isinf(col_vals.astype(float)).sum()) if null_cnt == 0 else 0
            if null_cnt > 0 or inf_cnt > 0:
                critical_reasons.append(RejectionReason.INVALID_OHLC)
                issues.append(f"Invalid null/inf values in '{col}' across recent sessions")

        # 6. Zero or negative prices & negative volume
        for col in ["open", "high", "low", "close"]:
            if (recent_slice[col] <= 0).any():
                critical_reasons.append(RejectionReason.INVALID_PRICE)
                issues.append(f"Zero or negative prices detected in '{col}'")

        if (recent_slice["volume"] < 0).any():
            critical_reasons.append(RejectionReason.INVALID_OHLC)
            issues.append("Negative volume detected in recent sessions")

        latest_vol = clean_numeric(price_df["volume"].iloc[-1])
        if latest_vol is None or latest_vol <= 0:
            critical_reasons.append(RejectionReason.ZERO_VOLUME)
            issues.append(f"Latest session volume is zero or invalid ({latest_vol})")

        # 7. High < Low & OHLC envelope checks
        if (recent_slice["high"] < recent_slice["low"]).any():
            critical_reasons.append(RejectionReason.INVALID_OHLC)
            issues.append("OHLC invariant violated: High < Low detected")

        tol = 1.002
        inv_tol = 0.998
        open_out = ((recent_slice["open"] > recent_slice["high"] * tol) | (recent_slice["open"] < recent_slice["low"] * inv_tol)).any()
        close_out = ((recent_slice["close"] > recent_slice["high"] * tol) | (recent_slice["close"] < recent_slice["low"] * inv_tol)).any()
        if open_out or close_out:
            critical_reasons.append(RejectionReason.INVALID_OHLC)
            issues.append("Open or Close outside [Low, High] boundaries")

        # 8. Suspicious price discontinuities (> configured jump %)
        if len(recent_slice) > 1:
            pct_moves = recent_slice["close"].pct_change().abs() * 100.0
            max_move = clean_numeric(pct_moves.max())
            if max_move is not None and max_move > self.config.max_single_day_jump_pct:
                critical_reasons.append(RejectionReason.PRICE_DISCONTINUITY)
                issues.append(
                    f"Suspicious single-day price discontinuity ({max_move:.1f}% > {self.config.max_single_day_jump_pct}%)"
                )

        # 9. Abnormal date gap check in recent window
        latest_date_str = str(price_df["date"].iloc[-1])
        try:
            dates_series = pd.to_datetime(recent_slice["date"]).dt.date
            if len(dates_series) > 1:
                max_cal_gap = int((dates_series.diff().dropna().dt.days).max())
                if max_cal_gap > 12:
                    warning_reasons.append(RejectionReason.DATA_GAP)
                    issues.append(f"Abnormal calendar data gap of {max_cal_gap} days detected in recent history")
        except Exception:
            pass

        # 10. Stale market data check relative to cutoff date
        days_behind = None
        if expected_cutoff_date is not None:
            try:
                latest_dt = pd.to_datetime(latest_date_str).date()
                trading_gap = 0
                cur = latest_dt + timedelta(days=1)
                while cur <= expected_cutoff_date:
                    if is_trading_day(cur):
                        trading_gap += 1
                    cur += timedelta(days=1)
                days_behind = trading_gap
                if trading_gap > self.config.max_stale_trading_days:
                    critical_reasons.append(RejectionReason.STALE_DATA)
                    issues.append(
                        f"Stale market data: latest session {latest_dt} is {trading_gap} trading days behind cutoff {expected_cutoff_date}"
                    )
            except Exception:
                pass

        # 11. Indicator presence, warm-up registry alignment, and NaN/Inf validation
        if indicator_df is None or indicator_df.empty:
            critical_reasons.append(RejectionReason.MISSING_REQUIRED_INDICATOR)
            issues.append(f"No calculated technical indicators found for {symbol}")
            missing_indicators.extend(CORE_REQUIRED_INDICATORS)
        else:
            last_ind = indicator_df.iloc[-1]
            ind_date_str = str(last_ind["date"]) if "date" in indicator_df.columns else None
            if ind_date_str and ind_date_str != latest_date_str:
                warning_reasons.append(RejectionReason.STALE_DATA)
                issues.append(f"Latest indicator date ({ind_date_str}) lags price date ({latest_date_str})")

            # Check CORE required indicators against INDICATOR_METADATA warm-up rules
            for col in CORE_REQUIRED_INDICATORS:
                meta = INDICATOR_METADATA.get(col)
                if meta and observed_sessions < meta["min_observations"]:
                    warmup_incomplete.append(col)
                    critical_reasons.append(RejectionReason.INDICATOR_WARMUP_INCOMPLETE)
                    issues.append(
                        f"Warm-up incomplete for {col}: {observed_sessions} < {meta['min_observations']}"
                    )
                    continue

                if col not in indicator_df.columns:
                    missing_indicators.append(col)
                    critical_reasons.append(RejectionReason.MISSING_REQUIRED_INDICATOR)
                    issues.append(f"Required indicator '{col}' missing from indicator dataset")
                    continue

                val = clean_numeric(last_ind[col])
                if val is None:
                    missing_indicators.append(col)
                    critical_reasons.append(RejectionReason.MISSING_REQUIRED_INDICATOR)
                    issues.append(f"Required indicator '{col}' is NaN/Inf/None on latest bar")

            # Check OPTIONAL indicators (mark PARTIALLY_VALID rather than INVALID)
            for col in OPTIONAL_INDICATORS:
                meta = INDICATOR_METADATA.get(col)
                if meta and observed_sessions < meta["min_observations"]:
                    warmup_incomplete.append(col)
                    warning_reasons.append(RejectionReason.INDICATOR_WARMUP_INCOMPLETE)
                    continue
                if col not in indicator_df.columns or clean_numeric(last_ind[col]) is None:
                    missing_indicators.append(col)

        # Deduplicate preserving order
        all_reasons = list(dict.fromkeys(critical_reasons + warning_reasons))

        if critical_reasons:
            status = DataQualityStatus.INVALID
        elif warning_reasons or missing_indicators:
            status = DataQualityStatus.PARTIALLY_VALID
        else:
            status = DataQualityStatus.VALID

        return DataQualityAssessment(
            symbol=symbol,
            status=status,
            rejection_reasons=all_reasons,
            issue_details=issues,
            missing_indicators=list(dict.fromkeys(missing_indicators)),
            warmup_incomplete_indicators=list(dict.fromkeys(warmup_incomplete)),
            observed_sessions=observed_sessions,
            latest_date=latest_date_str,
            days_behind_cutoff=days_behind,
        )

