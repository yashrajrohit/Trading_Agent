"""
Validated configuration models for PS-08 News, Events & Sentiment Intelligence Engine.
Verified safe defaults:
- Official NSE Corporate Announcements JSON API & Official XML/SEBI/RBI RSS enabled
- Headline/excerpt-only verified India RSS feeds (Economic Times, Livemint, Business Standard) enabled
- Moneycontrol Business RSS EXCLUDED (verified stale since Apr 2024)
- Deterministic NLP active; local models, external LLMs, paid APIs, and auto-trading DISABLED by default
"""

import hashlib
import json
from typing import Dict, List, Literal, Optional
from pydantic import BaseModel, Field


class FeedSourceConfig(BaseModel):
    source_id: str
    provider_name: str
    url: str
    source_type: str
    official_tier: str
    reliability_score: float = Field(ge=0.0, le=1.0)
    enabled: bool = True
    rate_limit_rpm: int = Field(default=20, ge=1)
    copyright_note: str = "Headline + permitted RSS excerpt + canonical URL only; no full-text scraping."


def default_rss_feeds() -> List[FeedSourceConfig]:
    return [
        FeedSourceConfig(
            source_id="nse_rss_online",
            provider_name="NSE Official Online Announcements RSS",
            url="https://nsearchives.nseindia.com/content/RSS/Online_announcements.xml",
            source_type="OFFICIAL_EXCHANGE",
            official_tier="OFFICIAL",
            reliability_score=0.98,
            rate_limit_rpm=12,
            copyright_note="Official NSE XML announcement feed & PDF link metadata.",
        ),
        FeedSourceConfig(
            source_id="nse_rss_corp_action",
            provider_name="NSE Official Corporate Actions RSS",
            url="https://nsearchives.nseindia.com/content/RSS/Corporate_action.xml",
            source_type="OFFICIAL_EXCHANGE",
            official_tier="OFFICIAL",
            reliability_score=0.99,
            rate_limit_rpm=12,
            copyright_note="Official NSE corporate actions XML feed.",
        ),
        FeedSourceConfig(
            source_id="nse_rss_board_meetings",
            provider_name="NSE Official Board Meetings RSS",
            url="https://nsearchives.nseindia.com/content/RSS/Board_Meetings.xml",
            source_type="OFFICIAL_EXCHANGE",
            official_tier="OFFICIAL",
            reliability_score=0.98,
            rate_limit_rpm=12,
            copyright_note="Official NSE board meetings XML feed.",
        ),
        FeedSourceConfig(
            source_id="nse_rss_financial_results",
            provider_name="NSE Official Financial Results RSS",
            url="https://nsearchives.nseindia.com/content/RSS/Financial_Results.xml",
            source_type="OFFICIAL_EXCHANGE",
            official_tier="OFFICIAL",
            reliability_score=0.99,
            rate_limit_rpm=12,
            copyright_note="Official NSE financial results XML feed.",
        ),
        FeedSourceConfig(
            source_id="sebi_rss",
            provider_name="SEBI Official Enforcement & Circulars RSS",
            url="https://www.sebi.gov.in/sebirss.xml",
            source_type="REGULATOR_RSS",
            official_tier="OFFICIAL",
            reliability_score=0.99,
            rate_limit_rpm=10,
            copyright_note="Official SEBI regulatory feed.",
        ),
        FeedSourceConfig(
            source_id="rbi_rss",
            provider_name="RBI Official Press Releases RSS",
            url="https://www.rbi.org.in/pressreleases_rss.xml",
            source_type="MACRO_FEED",
            official_tier="OFFICIAL",
            reliability_score=0.99,
            rate_limit_rpm=10,
            copyright_note="Official Reserve Bank of India press release feed.",
        ),
        FeedSourceConfig(
            source_id="et_markets_rss",
            provider_name="Economic Times Markets Stocks RSS",
            url="https://economictimes.indiatimes.com/markets/stocks/rssfeeds/2146842.cms",
            source_type="MEDIA_RSS",
            official_tier="SECONDARY",
            reliability_score=0.76,
            rate_limit_rpm=10,
            copyright_note="Headline + RSS summary excerpt + URL only (no HTML scraping).",
        ),
        FeedSourceConfig(
            source_id="livemint_markets_rss",
            provider_name="Livemint Markets RSS",
            url="https://www.livemint.com/rss/markets",
            source_type="MEDIA_RSS",
            official_tier="SECONDARY",
            reliability_score=0.76,
            rate_limit_rpm=10,
            copyright_note="Headline + RSS summary excerpt + URL only (no HTML scraping).",
        ),
        FeedSourceConfig(
            source_id="bs_markets_rss",
            provider_name="Business Standard Markets RSS",
            url="https://www.business-standard.com/rss/markets-106.rss",
            source_type="MEDIA_RSS",
            official_tier="SECONDARY",
            reliability_score=0.76,
            rate_limit_rpm=10,
            copyright_note="Headline + RSS summary excerpt + URL only (no HTML scraping).",
        ),
    ]


class IngestionSettings(BaseModel):
    enabled: bool = True
    polling_interval_seconds: int = Field(default=300, ge=30)
    batch_size: int = Field(default=100, ge=1, le=500)
    retry_attempts: int = Field(default=3, ge=1, le=6)
    timeout_seconds: int = Field(default=15, ge=3, le=60)
    respect_provider_rate_limits: bool = True
    min_request_interval_seconds: float = Field(default=0.35, ge=0.05)
    circuit_failure_threshold: int = Field(default=5, ge=2)
    circuit_cooldown_seconds: int = Field(default=120, ge=10)


class SourcesSettings(BaseModel):
    nse_announcements_enabled: bool = True
    nse_rss_enabled: bool = True
    rss_enabled: bool = True
    yfinance_news_enabled: bool = True
    licensed_news_enabled: bool = False
    rss_feeds: List[FeedSourceConfig] = Field(default_factory=default_rss_feeds)


class ProcessingSettings(BaseModel):
    deterministic_first: bool = True
    local_nlp_enabled: bool = False  # Never download weights silently
    llm_enabled: bool = False        # Never call external LLMs unless explicitly enabled
    llm_provider: Literal["none", "openai_compatible", "custom"] = "none"
    llm_model_name: Optional[str] = None
    require_schema_validation: bool = True
    processing_version: str = "ps08_proc_v1.0"
    classification_version: str = "ps08_cls_v1.0"
    sentiment_version: str = "ps08_sent_v1.0"
    importance_version: str = "ps08_imp_v1.0"
    novelty_version: str = "ps08_nov_v1.0"


class EntityResolutionSettings(BaseModel):
    minimum_confidence: float = Field(default=0.80, ge=0.1, le=1.0)
    ambiguous_mapping_requires_review: bool = True


class SentimentSettings(BaseModel):
    minimum_confidence: float = Field(default=0.65, ge=0.1, le=1.0)
    preserve_uncertain_results: bool = True


class ImportanceSettings(BaseModel):
    minimum_high_importance_score: float = Field(default=70.0, ge=0.0, le=100.0)
    minimum_critical_score: float = Field(default=90.0, ge=0.0, le=100.0)


class DeduplicationSettings(BaseModel):
    exact_deduplication: bool = True
    near_duplicate_detection: bool = True
    story_clustering: bool = True
    near_duplicate_jaccard_threshold: float = Field(default=0.72, ge=0.3, le=0.98)
    cluster_window_hours: int = Field(default=72, ge=1, le=720)


class HistoricalResearchSettings(BaseModel):
    require_available_timestamp: bool = True
    enforce_no_lookahead: bool = True
    require_data_manifest: bool = True
    future_clock_skew_tolerance_seconds: int = Field(default=120, ge=0)
    schema_version: str = "ps08_ds_v1.0"


class IntegrationSettings(BaseModel):
    ps02_enabled: bool = False
    ps03_enabled: bool = False
    ps07_enabled: bool = True
    paper_default_mode: Literal["SIGNAL_ONLY"] = "SIGNAL_ONLY"
    real_money_enabled: bool = False


class NewsIntelligenceConfig(BaseModel):
    """Master configuration for PS-08 News, Events & Sentiment Intelligence Engine."""

    engine_version: str = "1.0.0"
    enabled: bool = True
    universe: str = "NIFTY_50"
    benchmark: str = "^NSEI"
    ingestion: IngestionSettings = Field(default_factory=IngestionSettings)
    sources: SourcesSettings = Field(default_factory=SourcesSettings)
    processing: ProcessingSettings = Field(default_factory=ProcessingSettings)
    entity_resolution: EntityResolutionSettings = Field(default_factory=EntityResolutionSettings)
    sentiment: SentimentSettings = Field(default_factory=SentimentSettings)
    event_importance: ImportanceSettings = Field(default_factory=ImportanceSettings)
    deduplication: DeduplicationSettings = Field(default_factory=DeduplicationSettings)
    historical_research: HistoricalResearchSettings = Field(default_factory=HistoricalResearchSettings)
    integration: IntegrationSettings = Field(default_factory=IntegrationSettings)
    report_formats: List[str] = Field(default_factory=lambda: ["json", "markdown", "csv"])

    def compute_hash(self) -> str:
        payload = json.dumps(self.model_dump(mode="json"), sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]

