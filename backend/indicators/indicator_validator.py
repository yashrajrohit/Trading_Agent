"""
Technical Indicator Validation Engine.
Performs rigorous mathematical sanity checks, boundary validation, and consistency audits
across calculated technical indicators to guarantee numerical reliability and backtesting safety.
"""

from typing import List, Dict, Any, Tuple, Optional
import pandas as pd
import numpy as np

from backend.schemas.indicator_schema import IndicatorValidationReport
from backend.utils.logger import get_logger

logger = get_logger("indicator_validator")


class IndicatorValidator:
    """Validates mathematical integrity and structural correctness of technical indicator datasets."""

    @staticmethod
    def validate_indicator_dataframe(
        df: pd.DataFrame,
        symbol: str,
    ) -> IndicatorValidationReport:
        """
        Validate full time-series DataFrame of calculated indicators for a symbol.
        Checks RSI bounds, Bollinger relationships, ATR non-negativity, MACD identity, and absence of Infs.
        """
        issues: List[str] = []
        invalid_cols: List[str] = []
        missing_cols: List[str] = []

        if df is None or df.empty:
            return IndicatorValidationReport(
                symbol=symbol,
                indicator_status="FAILED",
                total_calculated_bars=0,
                calculated_indicators=0,
                issues=["Indicator dataset is empty or None."],
            )

        total_bars = len(df)
        last_date = str(df["date"].max()) if "date" in df.columns else None

        # 1. Check for infinite values across all numeric columns
        numeric_cols = df.select_dtypes(include=[np.number]).columns
        for col in numeric_cols:
            inf_count = np.isinf(df[col]).sum()
            if inf_count > 0:
                issues.append(f"Column '{col}' contains {inf_count} infinite values.")
                invalid_cols.append(col)

        # 2. RSI Boundary Check: 0 <= RSI <= 100
        for col in [c for c in df.columns if c.startswith("rsi_") and c != "rsi_classification"]:
            valid_rsi = df[col].dropna()
            if not valid_rsi.empty:
                out_of_bounds = ((valid_rsi < -1e-6) | (valid_rsi > 100.000001)).sum()
                if out_of_bounds > 0:
                    issues.append(f"RSI column '{col}' has {out_of_bounds} values outside [0, 100].")
                    invalid_cols.append(col)

        # 3. Bollinger Bands Identity: Upper >= Lower, Middle == SMA 20
        if "bollinger_upper" in df.columns and "bollinger_lower" in df.columns:
            valid_bb = df[["bollinger_upper", "bollinger_lower"]].dropna()
            if not valid_bb.empty:
                inverted_bb = (valid_bb["bollinger_upper"] < valid_bb["bollinger_lower"] - 1e-6).sum()
                if inverted_bb > 0:
                    issues.append(f"Found {inverted_bb} instances where Bollinger Upper < Lower.")
                    invalid_cols.append("bollinger_upper")

        if "bollinger_middle" in df.columns and "sma_20" in df.columns:
            valid_mid = df[["bollinger_middle", "sma_20"]].dropna()
            if not valid_mid.empty:
                mid_diff = (valid_mid["bollinger_middle"] - valid_mid["sma_20"]).abs()
                mid_mismatch = (mid_diff > 1e-5).sum()
                if mid_mismatch > 0:
                    issues.append(f"Bollinger Middle differs from SMA 20 in {mid_mismatch} observations.")
                    invalid_cols.append("bollinger_middle")

        # 4. ATR Non-negativity Check
        for col in [c for c in df.columns if c.startswith("atr_")]:
            valid_atr = df[col].dropna()
            if not valid_atr.empty:
                neg_atr = (valid_atr < -1e-6).sum()
                if neg_atr > 0:
                    issues.append(f"ATR column '{col}' contains {neg_atr} negative values.")
                    invalid_cols.append(col)

        # 5. MACD Identity: Histogram == MACD - Signal
        if all(c in df.columns for c in ["macd", "macd_signal", "macd_histogram"]):
            valid_macd = df[["macd", "macd_signal", "macd_histogram"]].dropna()
            if not valid_macd.empty:
                diff = (valid_macd["macd_histogram"] - (valid_macd["macd"] - valid_macd["macd_signal"])).abs()
                hist_mismatch = (diff > 1e-5).sum()
                if hist_mismatch > 0:
                    issues.append(f"MACD Histogram does not equal (MACD - Signal) in {hist_mismatch} bars.")
                    invalid_cols.append("macd_histogram")

        # 6. Relative Volume Non-negativity
        if "relative_volume" in df.columns:
            valid_rvol = df["relative_volume"].dropna()
            if not valid_rvol.empty:
                neg_rvol = (valid_rvol < -1e-6).sum()
                if neg_rvol > 0:
                    issues.append(f"Relative Volume contains {neg_rvol} negative values.")
                    invalid_cols.append("relative_volume")

        # Determine overall validation status
        if invalid_cols:
            status = "INVALID"
        elif total_bars < 200:
            status = "PARTIAL"  # Less than 200 bars means SMA 200 / 1y return might be undefined
        else:
            status = "VALID"

        calculated_count = len(numeric_cols)

        return IndicatorValidationReport(
            symbol=symbol,
            indicator_status=status,
            total_calculated_bars=total_bars,
            calculated_indicators=calculated_count,
            missing_indicators=missing_cols,
            invalid_indicators=list(set(invalid_cols)),
            issues=issues,
            last_calculated_date=last_date,
        )

