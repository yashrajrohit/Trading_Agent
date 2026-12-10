"""
Point-in-Time Data Quality Checker for PS-02 Backtesting Engine.
Audits individual daily bars before fill execution or valuation without
silently fabricating or forward-filling tradable prices.
"""

from typing import Dict, Any, Optional, Tuple
from backend.backtesting.schemas.backtest_schema import BacktestDataQualityIssue


class DataQualityChecker:
    """Validates historical OHLCV bar integrity during simulation."""

    @staticmethod
    def validate_tradable_bar(
        symbol: str, date_str: str, bar: Optional[Dict[str, Any]]
    ) -> Tuple[bool, Optional[BacktestDataQualityIssue]]:
        """
        Verify whether a session bar is structurally valid for trade execution.
        Never fabricates missing bars or forward-fills prices.
        """
        if bar is None:
            return False, BacktestDataQualityIssue(
                date=date_str,
                symbol=symbol,
                issue_type="MISSING_OHLCV_BAR",
                severity="WARNING",
                details=f"No OHLCV observation available for {symbol} on {date_str}; bar skipped.",
            )

        o, h, l, c, v = bar.get("open"), bar.get("high"), bar.get("low"), bar.get("close"), bar.get("volume")
        if any(x is None or x <= 0 for x in (o, h, l, c)):
            return False, BacktestDataQualityIssue(
                date=date_str,
                symbol=symbol,
                issue_type="INVALID_PRICE_VALUES",
                severity="ERROR",
                details=f"Non-positive or NaN OHLC prices on {date_str}: O={o}, H={h}, L={l}, C={c}",
            )

        if h < l:
            return False, BacktestDataQualityIssue(
                date=date_str,
                symbol=symbol,
                issue_type="INVALID_OHLC_HIGH_LT_LOW",
                severity="ERROR",
                details=f"High ({h}) < Low ({l}) on {date_str}",
            )

        if v is None or v <= 0:
            return False, BacktestDataQualityIssue(
                date=date_str,
                symbol=symbol,
                issue_type="ZERO_OR_MISSING_VOLUME",
                severity="WARNING",
                details=f"Volume unavailable or zero ({v}) on {date_str}; cannot execute fills.",
            )

        return True, None

