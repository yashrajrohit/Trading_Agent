"""
Abstract News Provider Contract with Circuit Breaker & Honest Capability/Health Tracking for PS-08.
"""

from abc import ABC, abstractmethod
from datetime import datetime, timezone
from typing import List, Optional

from backend.news_intelligence.config import IngestionSettings
from backend.news_intelligence.enums import TimestampQuality
from backend.news_intelligence.exceptions import ProviderUnavailableError
from backend.news_intelligence.schemas import ProviderMetadata, RawNewsItem
from backend.news_intelligence.utils.rate_limit import ProviderRateLimiter


_SHARED_LIMITER = ProviderRateLimiter()


class BaseNewsProvider(ABC):
    """Unified provider contract isolating external sources from PS-08 core pipeline."""

    def __init__(
        self,
        provider_id: str,
        ingestion_settings: Optional[IngestionSettings] = None,
        rate_limiter: Optional[ProviderRateLimiter] = None,
    ):
        self.provider_id = provider_id
        self.ingestion_settings = ingestion_settings or IngestionSettings()
        self.rate_limiter = rate_limiter or _SHARED_LIMITER
        self._last_success_at: Optional[str] = None
        self._last_failure_at: Optional[str] = None
        self._last_error: Optional[str] = None
        self._consecutive_failures: int = 0
        self._circuit_state: str = "CLOSED"
        self._circuit_opened_at: Optional[datetime] = None

    @abstractmethod
    def get_provider_metadata(self) -> ProviderMetadata:
        """Return honest source reliability, licensing, historical range, and health."""

    @abstractmethod
    def fetch_latest(self, symbol: Optional[str] = None, limit: int = 50) -> List[RawNewsItem]:
        """Fetch latest items cleanly respecting rate limits."""

    @abstractmethod
    def fetch_historical(
        self,
        start_date: str,
        end_date: str,
        symbol: Optional[str] = None,
        limit: int = 200,
    ) -> List[RawNewsItem]:
        """Fetch historical items ONLY where the source genuinely archives history."""

    def health_check(self) -> ProviderMetadata:
        return self.get_provider_metadata()

    def _ensure_circuit_allows(self) -> None:
        if self._circuit_state == "OPEN" and self._circuit_opened_at is not None:
            elapsed = (datetime.now(timezone.utc) - self._circuit_opened_at).total_seconds()
            if elapsed >= self.ingestion_settings.circuit_cooldown_seconds:
                self._circuit_state = "HALF_OPEN"
            else:
                raise ProviderUnavailableError(
                    f"Circuit OPEN for provider '{self.provider_id}' after repeated failures ({self._last_error})."
                )

    def _respect_rate_limit(self, max_rpm: int = 20) -> None:
        if self.ingestion_settings.respect_provider_rate_limits:
            self.rate_limiter.wait_if_needed(
                self.provider_id,
                min_interval_seconds=self.ingestion_settings.min_request_interval_seconds,
                max_rpm=max_rpm,
            )

    def _record_success(self) -> None:
        self._last_success_at = datetime.now(timezone.utc).isoformat()
        self._consecutive_failures = 0
        self._circuit_state = "CLOSED"
        self._circuit_opened_at = None

    def _record_failure(self, exc: Exception) -> None:
        now = datetime.now(timezone.utc)
        self._last_failure_at = now.isoformat()
        self._last_error = f"{type(exc).__name__}: {exc}"
        self._consecutive_failures += 1
        if self._consecutive_failures >= self.ingestion_settings.circuit_failure_threshold:
            self._circuit_state = "OPEN"
            self._circuit_opened_at = now

    @property
    def health_status_label(self) -> str:
        if self._circuit_state == "OPEN":
            return "DEGRADED_OPEN_CIRCUIT"
        if self._last_success_at and self._consecutive_failures == 0:
            return "HEALTHY"
        if self._consecutive_failures > 0:
            return "WARNING"
        return "UNKNOWN"

