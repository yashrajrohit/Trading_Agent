"""
Configurable Provider Registry & Priority Ordering for PS-08.
"""

from typing import Dict, List, Optional

from backend.news_intelligence.config import NewsIntelligenceConfig
from backend.news_intelligence.ingestion.base_provider import BaseNewsProvider
from backend.news_intelligence.ingestion.licensed_provider import LicensedNewsProviderStub
from backend.news_intelligence.ingestion.nse_provider import NSEAnnouncementsProvider
from backend.news_intelligence.ingestion.rss_provider import ConfigurableRSSProvider
from backend.news_intelligence.ingestion.yfinance_news_provider import YFinanceNewsProvider
from backend.news_intelligence.schemas import ProviderMetadata


class NewsProviderRegistry:
    """Manages enabled news/announcement adapters respecting official priority order."""

    def __init__(self, config: Optional[NewsIntelligenceConfig] = None):
        self.config = config or NewsIntelligenceConfig()
        self._providers: Dict[str, BaseNewsProvider] = {}
        self._build_default_registry()

    def _build_default_registry(self) -> None:
        src = self.config.sources
        ing = self.config.ingestion

        if src.nse_announcements_enabled:
            self.register(NSEAnnouncementsProvider(ingestion_settings=ing))

        if src.rss_enabled:
            for feed in src.rss_feeds:
                if not feed.enabled:
                    continue
                if feed.source_type == "OFFICIAL_EXCHANGE" and not src.nse_rss_enabled:
                    continue
                self.register(ConfigurableRSSProvider(feed_config=feed, ingestion_settings=ing))

        if src.yfinance_news_enabled:
            self.register(YFinanceNewsProvider(ingestion_settings=ing))

        if src.licensed_news_enabled:
            self.register(LicensedNewsProviderStub(enabled=True))

    def register(self, provider: BaseNewsProvider) -> None:
        self._providers[provider.provider_id] = provider

    def get(self, provider_id: str) -> Optional[BaseNewsProvider]:
        return self._providers.get(provider_id)

    def list_providers(self) -> List[BaseNewsProvider]:
        return list(self._providers.values())

    def list_metadata(self) -> List[ProviderMetadata]:
        return [p.get_provider_metadata() for p in self._providers.values()]

