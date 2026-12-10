"""
Chronological Date-Window Chunker for Resumable Historical NSE Disclosure Backfill.
"""

from datetime import datetime, timedelta
from typing import List, Tuple


def generate_date_windows(start_date: str, end_date: str, window_days: int = 90) -> List[Tuple[str, str]]:
    """Split [start_date, end_date] into contiguous non-overlapping ISO date tuples."""
    s_dt = datetime.strptime(start_date, "%Y-%m-%d").date()
    e_dt = datetime.strptime(end_date, "%Y-%m-%d").date()
    if s_dt > e_dt:
        raise ValueError(f"start_date {start_date} > end_date {end_date}.")

    windows: List[Tuple[str, str]] = []
    cur = s_dt
    step = max(1, window_days)
    while cur <= e_dt:
        win_end = min(e_dt, cur + timedelta(days=step - 1))
        windows.append((cur.strftime("%Y-%m-%d"), win_end.strftime("%Y-%m-%d")))
        cur = win_end + timedelta(days=1)
    return windows

