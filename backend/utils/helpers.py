"""
Helper utilities: Timezone, Market Calendar, Atomic File Operations, and Numerical Cleaners.
"""

import os
import math
from datetime import datetime, date, time
from pathlib import Path
from typing import Any, Optional, Set
import pytz

MARKET_TZ = pytz.timezone("Asia/Kolkata")

# Recognized Indian NSE Holidays (sample major recurring holidays)
# Downstream engines should allow updating this calendar
NSE_STANDARD_HOLIDAYS: Set[str] = {
    # 2024 - 2026 typical holidays
    "2024-01-26", "2024-03-08", "2024-03-25", "2024-04-11", "2024-04-17",
    "2024-05-01", "2024-06-17", "2024-07-17", "2024-08-15", "2024-10-02",
    "2024-11-01", "2024-11-15", "2024-12-25",
    "2025-01-26", "2025-02-26", "2025-03-14", "2025-03-31", "2025-04-10",
    "2025-04-14", "2025-04-18", "2025-05-01", "2025-08-15", "2025-08-27",
    "2025-10-02", "2025-10-21", "2025-11-05", "2025-12-25",
    "2026-01-26", "2026-03-03", "2026-03-20", "2026-04-03", "2026-04-14",
    "2026-05-01", "2026-08-15", "2026-10-02", "2026-10-20", "2026-11-09",
    "2026-12-25"
}

MARKET_OPEN_TIME = time(9, 15)
MARKET_CLOSE_TIME = time(15, 30)


def get_current_ist_time() -> datetime:
    """Return the current localized datetime in Asia/Kolkata."""
    return datetime.now(MARKET_TZ)


def to_ist_date_string(dt: Optional[datetime] = None) -> str:
    """Format datetime as YYYY-MM-DD in IST."""
    if dt is None:
        dt = get_current_ist_time()
    elif dt.tzinfo is None:
        dt = MARKET_TZ.localize(dt)
    else:
        dt = dt.astimezone(MARKET_TZ)
    return dt.strftime("%Y-%m-%d")


def is_trading_day(target_date: date) -> bool:
    """
    Check if a given date is a weekday and not an exchange holiday.
    """
    # Saturday = 5, Sunday = 6
    if target_date.weekday() >= 5:
        return False
    date_str = target_date.strftime("%Y-%m-%d")
    if date_str in NSE_STANDARD_HOLIDAYS:
        return False
    return True


def is_market_closed_now() -> bool:
    """
    Check if the Indian market session is closed at the current time.
    Returns True if weekend, holiday, before 9:15 AM IST, or after 15:30 PM IST.
    """
    now = get_current_ist_time()
    today = now.date()
    if not is_trading_day(today):
        return True
    current_time = now.time()
    return current_time > MARKET_CLOSE_TIME or current_time < MARKET_OPEN_TIME


def clean_numeric(val: Any) -> Optional[float]:
    """
    Safely clean numerical values.
    Returns None for NaN, Inf, -Inf, empty strings, and missing values.
    NEVER converts None to 0.0.
    """
    if val is None:
        return None
    try:
        f = float(val)
        if math.isnan(f) or math.isinf(f):
            return None
        return f
    except (ValueError, TypeError):
        return None


def clean_int(val: Any) -> Optional[int]:
    """
    Safely convert to int, or None if invalid or missing.
    """
    num = clean_numeric(val)
    if num is None:
        return None
    return int(round(num))


def atomic_write(target_path: Path, write_fn: Any) -> None:
    """
    Safely write a file atomically by writing to a temporary file first
    and replacing the target file, ensuring zero corruption on crash.
    """
    target_path = Path(target_path)
    target_path.parent.mkdir(parents=True, exist_ok=True)
    temp_path = target_path.with_name(f"{target_path.name}.tmp_{os.getpid()}")
    try:
        write_fn(temp_path)
        temp_path.replace(target_path)
    except Exception:
        if temp_path.exists():
            try:
                temp_path.unlink()
            except OSError:
                pass
        raise

