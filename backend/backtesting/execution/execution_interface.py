"""
Abstract Execution Interface shared between Historical ExecutionSimulator
and future standalone MockBroker / Paper Trading Orchestrator (Phase 22).
"""

from abc import ABC, abstractmethod
from typing import Dict, List, Optional, Any
from backend.backtesting.schemas.execution_schema import (
    SimulatedOrder,
    SimulatedFill,
    OrderStatus,
)


class BaseExecutionSimulator(ABC):
    """Unified execution contract reusable by Backtesting Engine and MockBroker."""

    @abstractmethod
    def submit_order(self, order: SimulatedOrder) -> SimulatedOrder:
        """Accept or reject a risk-approved order into the execution queue."""
        pass

    @abstractmethod
    def process_market_event(
        self, date_str: str, market_bars: Dict[str, Dict[str, Any]]
    ) -> List[SimulatedFill]:
        """Process eligible open orders against available market bars and return confirmed fills."""
        pass

    @abstractmethod
    def get_order_status(self, order_id: str) -> Optional[OrderStatus]:
        """Inspect status of a submitted order."""
        pass

    @abstractmethod
    def cancel_order(self, order_id: str, reason: str = "CANCELLED_BY_SYSTEM") -> bool:
        """Cancel an unfilled or partially filled active order."""
        pass

