"""
Public Facade Service for PS-04 Market Feed & Forward Validation Engine.
Coordinates providers, polling lifecycle, forward data recording, paper trading bridge,
forward signal validation, analytics, and reporting.
"""

from datetime import datetime
from typing import Dict, Any, List, Optional

from backend.backtesting.backtest_storage import BacktestStorage
from backend.data_engine.data_service import MarketDataService
from backend.market_feed.analytics.feed_analytics import FeedAnalytics
from backend.market_feed.config.feed_config import MarketFeedConfig
from backend.market_feed.core.feed_coordinator import FeedCoordinator
from backend.market_feed.core.feed_scheduler import FeedLifecycleManager
from backend.market_feed.integration.paper_trading_adapter import PaperTradingFeedBridge
from backend.market_feed.reporting.feed_report_generator import FeedReportGenerator
from backend.market_feed.schemas.quote_schema import (
    NormalizedQuote,
    PollCycleSummary,
    ProviderCapabilities,
    ProviderHealthSnapshot,
)
from backend.market_feed.services.forward_validation_service import ForwardValidationService


class MarketFeedService:
    """High-level public API consumed by CLI, schedulers, and Paper Trading Engine."""

    def __init__(
        self,
        config: Optional[MarketFeedConfig] = None,
        market_data_service: Optional[MarketDataService] = None,
    ):
        self.config = config or MarketFeedConfig()
        self.market_data_service = market_data_service or MarketDataService(active_universe=self.config.universe)
        self.coordinator = FeedCoordinator(config=self.config)
        self.recorder = self.coordinator.recorder
        self.lifecycle = FeedLifecycleManager(coordinator=self.coordinator)
        self.paper_bridge = PaperTradingFeedBridge()
        self.forward_validation = ForwardValidationService(recorder=self.recorder)

    def get_provider_capabilities(self) -> List[ProviderCapabilities]:
        return self.coordinator.registry.list_capabilities()

    def get_provider_health(self, as_of: Optional[datetime] = None) -> List[ProviderHealthSnapshot]:
        out: List[ProviderHealthSnapshot] = []
        for p in self.coordinator.registry._providers.values():
            out.append(p.health_check(as_of=as_of))
        return out

    def fetch_and_validate_once(
        self,
        symbols: Optional[List[str]] = None,
        allow_when_market_closed: bool = True,
        as_of: Optional[datetime] = None,
        record: bool = True,
    ) -> tuple[List[NormalizedQuote], PollCycleSummary]:
        return self.coordinator.poll_once(
            symbols=symbols,
            allow_when_market_closed=allow_when_market_closed,
            as_of=as_of,
            record=record,
        )

    def build_quality_report(self, output_format: str = "markdown") -> str:
        snaps = self.recorder.load_quality_snapshots(limit=100)
        obs = self.recorder.load_observations(limit=1000)
        health = self.get_provider_health()
        avail = FeedAnalytics.analyze_poll_snapshots(snaps)
        fresh = FeedAnalytics.analyze_freshness(obs)
        prows = FeedAnalytics.compare_providers(health)
        if output_format == "json":
            return FeedReportGenerator.to_json({"availability": avail, "freshness": fresh, "providers": prows})
        return FeedReportGenerator.quality_report_to_markdown(avail, fresh, prows)

    def build_forward_validation_report(self, output_format: str = "markdown") -> str:
        recs = self.forward_validation.evaluate_forward_outcomes()
        latest_bt = BacktestStorage().load_latest(universe=self.config.universe)
        comp = self.forward_validation.compare_with_backtest(recs, backtest=latest_bt)
        if output_format == "json":
            return FeedReportGenerator.to_json({"comparison": comp, "records": [r.model_dump() for r in recs]})
        return FeedReportGenerator.forward_validation_to_markdown(recs, comp)

