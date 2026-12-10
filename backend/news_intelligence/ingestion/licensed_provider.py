"""
Licensed Financial News API Placeholder Contract for PS-08 (Disabled by Default).
Prevents accidental unconfigured commercial scraping or unauthorized subscriptions.
"""

from typing import List, Optional

from backend.news_intelligence.enums import SourceOfficialTier, SourceType, TimestampQuality
from backend.news_intelligence.exceptions import ProviderUnavailableError
from backend.news_intelligence.ingestion.base_provider import BaseNewsProvider
from backend.news_intelligence.schemas import ProviderMetadata, RawNewsItem


class LicensedNewsProviderStub(BaseNewsProvider):
    """Contractual adapter for future licensed enterprise financial news APIs."""

    def __init__(self, provider_id: str = "licensed_commercial_api", enabled: bool = False):
        super().__init__(provider_id)
        self.enabled = enabled

    def get_provider_metadata(self) -> ProviderMetadata:
        return ProviderMetadata(
            provider_id=self.provider_id,
            provider_name="Commercial Licensed News Adapter (Unconfigured)",
            source_type=SourceType.LICENSED_API,
            official_tier=SourceOfficialTier.LICENSED,
            supported_historical_range="Disabled / Unconfigured (requires commercial API credentials)",
            timestamp_reliability=TimestampQuality.HIGH,
            rate_limit_note="Governed by commercial license quota.",
            data_licensing_constraints="Disabled by default; requires explicit license & API key.",
            health_status="DISABLED" if not self.enabled else self.health_status_label,
            known_limitations=["No active commercial news API subscription configured."],
        )

    def fetch_latest(self, symbol: Optional[str] = None, limit: int = 50) -> List[RawNewsItem]:
        raise ProviderUnavailableError(
            "Licensed commercial news provider is disabled and unconfigured by policy."
        )

    def fetch_historical(self, start_date: str, end_date: str, symbol: Optional[str] = None, limit: int = 200) -> List[RawNewsItem]:
        return []

