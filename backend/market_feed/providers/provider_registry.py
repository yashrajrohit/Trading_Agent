"""
Provider Registry & Compatibility Guard for PS-04 Market Feed Engine.
Validates environment credentials safely without logging secrets.
"""

from typing import Dict, List, Optional

from backend.data_engine.data_service import MarketDataService
from backend.market_feed.config.feed_config import DataMode, MarketFeedConfig
from backend.market_feed.providers.base_provider import BaseMarketFeedProvider
from backend.market_feed.providers.local_eod_provider import LocalMarketDataProvider
from backend.market_feed.providers.yfinance_provider import YFinanceProviderAdapter
from backend.market_feed.schemas.quote_schema import ProviderCapabilities


class ProviderRegistry:
    """Central registry resolving provider instances and compatibility rules."""

    def __init__(self, config: Optional[MarketFeedConfig] = None, market_data_service: Optional[MarketDataService] = None):
        self.config = config or MarketFeedConfig()
        self.market_data_service = market_data_service or MarketDataService(active_universe=self.config.universe)
        self._providers: Dict[str, BaseMarketFeedProvider] = {}

        # Register built-in verified adapters cleanly
        self.register(
            YFinanceProviderAdapter(
                config=self.config.provider_configs.get("yfinance_delayed"),
                backoff_config=self.config.backoff,
                market_data_service=self.market_data_service,
            )
        )
        self.register(
            LocalMarketDataProvider(
                config=self.config.provider_configs.get("local_eod_store"),
                backoff_config=self.config.backoff,
                market_data_service=self.market_data_service,
            )
        )

    def register(self, provider: BaseMarketFeedProvider) -> None:
        self._providers[provider.config.provider_name] = provider

    def get(self, name: str) -> Optional[BaseMarketFeedProvider]:
        return self._providers.get(name)

    def list_capabilities(self) -> List[ProviderCapabilities]:
        return [p.capabilities for p in self._providers.values()]

    def validate_startup_configuration(self) -> List[str]:
        """Validate primary & fallback providers and check credentials safely."""
        errors: List[str] = []
        primary = self.get(self.config.primary_provider)
        if primary is None:
            errors.append(f"Primary provider '{self.config.primary_provider}' is not registered.")
        else:
            ok, _, err = primary.config.load_credentials()
            if not ok and err:
                errors.append(err)

        for fb_name in self.config.fallback_providers:
            fb = self.get(fb_name)
            if fb is None:
                errors.append(f"Fallback provider '{fb_name}' is not registered.")
                continue
            ok, _, err = fb.config.load_credentials()
            if not ok and err:
                errors.append(err)
            if primary and not self.are_modes_compatible(primary.capabilities.data_mode, fb.capabilities.data_mode):
                errors.append(
                    f"INCOMPATIBLE_FAILOVER: Primary '{primary.config.provider_name}' ({primary.capabilities.data_mode.value}) "
                    f"cannot silently fall back to '{fb_name}' ({fb.capabilities.data_mode.value})."
                )
        return errors

    @staticmethod
    def are_modes_compatible(primary_mode: DataMode, fallback_mode: DataMode) -> bool:
        """Never silently switch REALTIME/DELAYED intraday feed into yesterday's END_OF_DAY/HISTORICAL bar."""
        if primary_mode == fallback_mode:
            return True
        live_tier = {DataMode.REALTIME, DataMode.DELAYED}
        if primary_mode in live_tier and fallback_mode in live_tier:
            return True
        return False

