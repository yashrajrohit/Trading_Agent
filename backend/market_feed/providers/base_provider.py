"""
Abstract Provider Interface, Health Tracking, and Circuit-Breaker Base Class for PS-04.
Enforces honest ProviderCapabilities declarations and safe credential validation.
"""

from abc import ABC, abstractmethod
from datetime import date, datetime
from typing import Dict, List, Optional
import pandas as pd

from backend.market_feed.config.feed_config import BackoffConfig, DataMode, ProviderConfig
from backend.market_feed.schemas.quote_schema import (
    ProviderCapabilities,
    ProviderHealthSnapshot,
    RawProviderQuote,
)
from backend.utils.helpers import get_current_ist_time


class BaseMarketFeedProvider(ABC):
    """Provider-independent contract isolating vendor APIs from core PS-02/03 logic."""

    def __init__(
        self,
        config: ProviderConfig,
        backoff_config: Optional[BackoffConfig] = None,
    ):
        self.config = config
        self.backoff_config = backoff_config or BackoffConfig()
        self._connected: bool = False
        self._authenticated: bool = not config.requires_credentials
        self._last_success_at: Optional[str] = None
        self._last_failure_at: Optional[str] = None
        self._last_error: Optional[str] = None
        self._success_count: int = 0
        self._error_count: int = 0
        self._timeout_count: int = 0
        self._rate_limit_count: int = 0
        self._consecutive_failures: int = 0
        self._total_latency_ms: float = 0.0
        self._circuit_state: str = "CLOSED"  # CLOSED, OPEN, HALF_OPEN
        self._circuit_opened_at: Optional[datetime] = None

    @property
    @abstractmethod
    def capabilities(self) -> ProviderCapabilities:
        """Return verified provider capabilities (never advertise unsupported features)."""
        pass

    @abstractmethod
    def connect(self) -> bool:
        pass

    @abstractmethod
    def disconnect(self) -> None:
        pass

    @abstractmethod
    def get_supported_symbols(self) -> List[str]:
        pass

    @abstractmethod
    def get_quotes(self, symbols: List[str]) -> Dict[str, RawProviderQuote]:
        pass

    def get_quote(self, symbol: str) -> Optional[RawProviderQuote]:
        res = self.get_quotes([symbol])
        return res.get(symbol)

    @abstractmethod
    def get_ohlcv(
        self,
        symbol: str,
        interval: str = "1d",
        start: Optional[date] = None,
        end: Optional[date] = None,
    ) -> pd.DataFrame:
        pass

    def subscribe(self, symbols: List[str]) -> None:
        if not self.capabilities.supports_websocket:
            raise NotImplementedError(
                f"Provider '{self.config.provider_name}' does not support streaming subscriptions."
            )

    def unsubscribe(self, symbols: List[str]) -> None:
        if not self.capabilities.supports_websocket:
            raise NotImplementedError(
                f"Provider '{self.config.provider_name}' does not support streaming subscriptions."
            )

    def record_success(self, latency_ms: float, as_of: Optional[datetime] = None) -> None:
        now_ist = as_of or get_current_ist_time()
        self._connected = True
        self._success_count += 1
        self._consecutive_failures = 0
        self._total_latency_ms += max(0.0, latency_ms)
        self._last_success_at = now_ist.isoformat()
        self._circuit_state = "CLOSED"
        self._circuit_opened_at = None

    def record_failure(
        self,
        error_msg: str,
        is_timeout: bool = False,
        is_rate_limit: bool = False,
        as_of: Optional[datetime] = None,
    ) -> None:
        now_ist = as_of or get_current_ist_time()
        self._error_count += 1
        self._consecutive_failures += 1
        if is_timeout:
            self._timeout_count += 1
        if is_rate_limit:
            self._rate_limit_count += 1
        self._last_failure_at = now_ist.isoformat()
        self._last_error = error_msg

        if self._consecutive_failures >= self.backoff_config.circuit_breaker_failure_threshold:
            self._circuit_state = "OPEN"
            self._circuit_opened_at = now_ist

    def is_circuit_open(self, as_of: Optional[datetime] = None) -> bool:
        if self._circuit_state != "OPEN":
            return False
        if self._circuit_opened_at is None:
            return True
        now_ist = as_of or get_current_ist_time()
        elapsed = (now_ist - self._circuit_opened_at).total_seconds()
        if elapsed >= self.backoff_config.circuit_breaker_cooldown_seconds:
            self._circuit_state = "HALF_OPEN"
            return False
        return True

    def health_check(self, as_of: Optional[datetime] = None) -> ProviderHealthSnapshot:
        _ = self.is_circuit_open(as_of=as_of)
        avg_lat = (self._total_latency_ms / self._success_count) if self._success_count > 0 else 0.0
        supported = []
        try:
            supported = self.get_supported_symbols()
        except Exception:
            supported = []

        return ProviderHealthSnapshot(
            provider_name=self.config.provider_name,
            data_mode=self.capabilities.data_mode,
            connected=self._connected,
            authenticated=self._authenticated,
            circuit_state=self._circuit_state,
            last_success_at=self._last_success_at,
            last_failure_at=self._last_failure_at,
            last_error=self._last_error,
            avg_latency_ms=round(avg_lat, 2),
            success_count=self._success_count,
            error_count=self._error_count,
            timeout_count=self._timeout_count,
            rate_limit_count=self._rate_limit_count,
            supported_symbol_count=len(supported),
        )

