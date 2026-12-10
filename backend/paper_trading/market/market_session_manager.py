"""
NSE Cash-Equity Market Session Manager for PS-03 Paper Trading Engine.
Uses Asia/Kolkata timezone and existing project holiday calendar utilities.
"""

from datetime import datetime, date, time, timedelta
from enum import Enum
from typing import Optional, Set

from backend.utils.helpers import (
    MARKET_TZ,
    NSE_STANDARD_HOLIDAYS,
    MARKET_OPEN_TIME,
    MARKET_CLOSE_TIME,
    get_current_ist_time,
    is_trading_day,
)


class SessionPhase(str, Enum):
    WEEKEND = "WEEKEND"
    HOLIDAY = "HOLIDAY"
    PRE_MARKET = "PRE_MARKET"
    REGULAR_OPEN = "REGULAR_OPEN"
    POST_MARKET = "POST_MARKET"


PRE_MARKET_START = time(9, 0)


class MarketSessionManager:
    """Manages NSE session state, order submission windows, and Day-order expiry."""

    def __init__(self, custom_holidays: Optional[Set[str]] = None):
        self.holidays: Set[str] = set(NSE_STANDARD_HOLIDAYS)
        if custom_holidays:
            self.holidays.update(custom_holidays)

    @staticmethod
    def ensure_ist(dt: Optional[datetime] = None) -> datetime:
        if dt is None:
            return get_current_ist_time()
        if dt.tzinfo is None:
            return MARKET_TZ.localize(dt)
        return dt.astimezone(MARKET_TZ)

    def is_nse_trading_day(self, d: date) -> bool:
        if d.weekday() >= 5:
            return False
        if d.strftime("%Y-%m-%d") in self.holidays:
            return False
        return is_trading_day(d) if not self.holidays else True

    def get_session_phase(self, as_of: Optional[datetime] = None) -> SessionPhase:
        dt = self.ensure_ist(as_of)
        d = dt.date()
        if d.weekday() >= 5:
            return SessionPhase.WEEKEND
        if d.strftime("%Y-%m-%d") in self.holidays:
            return SessionPhase.HOLIDAY

        t = dt.time()
        if t < PRE_MARKET_START:
            return SessionPhase.PRE_MARKET
        if t < MARKET_OPEN_TIME:
            return SessionPhase.PRE_MARKET
        if t <= MARKET_CLOSE_TIME:
            return SessionPhase.REGULAR_OPEN
        return SessionPhase.POST_MARKET

    def is_regular_session_open(self, as_of: Optional[datetime] = None) -> bool:
        return self.get_session_phase(as_of) == SessionPhase.REGULAR_OPEN

    def compute_day_order_expiry(self, as_of: Optional[datetime] = None) -> str:
        """Compute exact Asia/Kolkata closing expiry timestamp for a DAY order."""
        dt = self.ensure_ist(as_of)
        target_d = dt.date()
        # If submitted after close, DAY order targets next valid trading day's close
        if self.get_session_phase(dt) in {SessionPhase.POST_MARKET, SessionPhase.WEEKEND, SessionPhase.HOLIDAY}:
            target_d = target_d + timedelta(days=1)
            while not self.is_nse_trading_day(target_d):
                target_d += timedelta(days=1)
        exp_dt = MARKET_TZ.localize(datetime.combine(target_d, MARKET_CLOSE_TIME))
        return exp_dt.isoformat()

    def compute_gtc_order_expiry(self, max_calendar_days: int = 30, as_of: Optional[datetime] = None) -> str:
        dt = self.ensure_ist(as_of)
        target_d = dt.date() + timedelta(days=max_calendar_days)
        while not self.is_nse_trading_day(target_d):
            target_d -= timedelta(days=1)
        exp_dt = MARKET_TZ.localize(datetime.combine(target_d, MARKET_CLOSE_TIME))
        return exp_dt.isoformat()

    def next_trading_date(self, from_date: date) -> date:
        cur = from_date + timedelta(days=1)
        while not self.is_nse_trading_day(cur):
            cur += timedelta(days=1)
        return cur

