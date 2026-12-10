"""
Deterministic Simulation Clock for PS-02 Event-Driven Backtesting Engine.
Advances chronologically across NSE trading sessions in [start_date, end_date].
"""

from typing import List, Optional, Iterator, Tuple


class SimulationClock:
    """Chronological trading-session clock."""

    def __init__(self, trading_dates: List[str]):
        if not trading_dates:
            raise ValueError("SimulationClock requires at least one valid trading date.")
        self.trading_dates = list(trading_dates)
        self._cursor: int = 0

    @property
    def total_sessions(self) -> int:
        return len(self.trading_dates)

    def iter_sessions(self) -> Iterator[Tuple[int, str, Optional[str], bool]]:
        """
        Yield (session_idx, current_date_str, next_date_str, is_final_session).
        """
        total = len(self.trading_dates)
        for idx, cur_date in enumerate(self.trading_dates):
            self._cursor = idx
            next_date = self.trading_dates[idx + 1] if (idx + 1) < total else None
            is_final = (idx == total - 1)
            yield idx, cur_date, next_date, is_final

