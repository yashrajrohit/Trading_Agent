"""
Deterministic Priority Event Queue for PS-02 Event-Driven Backtesting Engine.
Orders events cleanly by (event_date, priority, symbol, sequence_id).
"""

import heapq
from typing import List, Optional, Dict, Any
from backend.backtesting.schemas.backtest_schema import (
    BacktestEvent,
    EventType,
    EVENT_PRIORITY_ORDER,
)


class EventQueue:
    """Bounded/session-scoped deterministic event priority queue."""

    def __init__(self, max_events: int = 100_000):
        self._heap: List[tuple] = []
        self._seq: int = 0
        self.max_events = max_events
        self.processed_count: int = 0

    def push(
        self,
        event_date: str,
        event_type: EventType,
        symbol: Optional[str] = None,
        payload: Optional[Dict[str, Any]] = None,
    ) -> BacktestEvent:
        if len(self._heap) >= self.max_events:
            raise OverflowError(f"EventQueue exceeded max_events={self.max_events}")

        self._seq += 1
        priority = EVENT_PRIORITY_ORDER.get(event_type, 999)
        evt = BacktestEvent(
            sequence_id=self._seq,
            event_date=event_date,
            event_type=event_type,
            priority=priority,
            symbol=symbol,
            payload=payload or {},
        )
        key = (event_date, priority, symbol or "", self._seq)
        heapq.heappush(self._heap, (key, evt))
        return evt

    def pop(self) -> Optional[BacktestEvent]:
        if not self._heap:
            return None
        _, evt = heapq.heappop(self._heap)
        self.processed_count += 1
        return evt

    def is_empty(self) -> bool:
        return len(self._heap) == 0

    def __len__(self) -> int:
        return len(self._heap)

