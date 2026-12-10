"""
Optional Intraday & Order-Book Microstructure Data Interface (PS-10 Phase 13).
Disabled by default because PS-04/MarketDataService only holds delayed EOD/rolling bars.
Allows seamless future upgrade to legitimate NSE tick/1m/L1 providers without rewriting analytics.
"""

from abc import ABC, abstractmethod
from typing import Any, Dict, List, Optional
from pydantic import BaseModel

from backend.execution_research.enums import EvidenceSourceType


class IntradayCapabilityReport(BaseModel):
    intraday_bars_1m_available: bool = False
    intraday_bars_5m_available: bool = False
    l1_bid_ask_available: bool = False
    l2_order_book_available: bool = False
    tick_prints_available: bool = False
    true_vwap_twap_supported: bool = False
    provenance: EvidenceSourceType = EvidenceSourceType.UNAVAILABLE
    notes: str = "Intraday & order-book microstructure feeds are not configured; EOD analysis active."


class BaseIntradayMicrostructureProvider(ABC):
    """Future extension interface for legitimate timestamp-validated intraday feeds."""

    @abstractmethod
    def get_capabilities(self) -> IntradayCapabilityReport:
        """Describe verified available microstructure resolution."""

    @abstractmethod
    def get_l1_quotes(self, symbol: str, start_ts_utc: str, end_ts_utc: str) -> List[Dict[str, Any]]:
        """Retrieve time-validated L1 bid/ask quotes strictly inside bounds."""


class DisabledIntradayMicrostructureProvider(BaseIntradayMicrostructureProvider):
    """Default safe stub preserving explicit UNAVAILABLE classifications."""

    def get_capabilities(self) -> IntradayCapabilityReport:
        return IntradayCapabilityReport()

    def get_l1_quotes(self, symbol: str, start_ts_utc: str, end_ts_utc: str) -> List[Dict[str, Any]]:
        return []

