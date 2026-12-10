"""
Historical Trading Calendar for PS-02 Event-Driven Backtesting Engine.
Uses NSE exchange holidays and observed market session dates to establish
a deterministic chronological trading sequence with warm-up boundaries.
"""

from datetime import datetime, date
from typing import List, Optional, Tuple
import pandas as pd

from backend.utils.helpers import is_trading_day


class HistoricalCalendar:
    """Provides deterministic NSE trading-session date lists for simulation."""

    @staticmethod
    def build_trading_dates(
        start_date: str,
        end_date: str,
        benchmark_df: Optional[pd.DataFrame] = None,
        price_map: Optional[dict] = None,
    ) -> List[str]:
        """
        Return sorted list of actual trading dates (YYYY-MM-DD) within [start_date, end_date].
        Prefers observed benchmark dates; falls back to union of stock dates or calendar weekdays.
        """
        observed_dates = set()

        if benchmark_df is not None and not benchmark_df.empty and "date" in benchmark_df.columns:
            observed_dates.update(benchmark_df["date"].astype(str).tolist())
        elif price_map:
            for df in price_map.values():
                if df is not None and not df.empty and "date" in df.columns:
                    observed_dates.update(df["date"].astype(str).tolist())

        if observed_dates:
            filtered = sorted(
                d for d in observed_dates
                if start_date <= d <= end_date and is_trading_day(datetime.strptime(d, "%Y-%m-%d").date())
            )
            return filtered

        # Fallback: enumerate NSE trading days between start_date and end_date
        s_dt = datetime.strptime(start_date, "%Y-%m-%d").date()
        e_dt = datetime.strptime(end_date, "%Y-%m-%d").date()
        result: List[str] = []
        cur = s_dt
        while cur <= e_dt:
            if is_trading_day(cur):
                result.append(cur.isoformat())
            cur = date.fromordinal(cur.toordinal() + 1)
        return result

    @staticmethod
    def get_warmup_start_date(
        start_date: str,
        warmup_sessions: int,
        benchmark_df: Optional[pd.DataFrame] = None,
    ) -> str:
        """
        Determine earliest historical date needed prior to `start_date`
        to satisfy `warmup_sessions` lookback bars.
        """
        if warmup_sessions <= 0:
            return start_date

        if benchmark_df is not None and not benchmark_df.empty and "date" in benchmark_df.columns:
            prior = sorted(d for d in benchmark_df["date"].astype(str).unique() if d < start_date)
            if len(prior) >= warmup_sessions:
                return prior[-warmup_sessions]
            if prior:
                return prior[0]

        # Calendar approximation (~1.5x calendar days per trading session)
        s_dt = datetime.strptime(start_date, "%Y-%m-%d").date()
        approx_days = int(warmup_sessions * 1.55) + 10
        w_dt = date.fromordinal(max(1, s_dt.toordinal() - approx_days))
        return w_dt.isoformat()

