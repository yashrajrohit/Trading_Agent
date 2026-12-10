"""
Pydantic v2 domain schemas for PS-08 News, Events & Sentiment Intelligence Engine.
Enforces strict field separation across timestamps, entities, events, sentiment,
importance, novelty, confidence components, event studies, and PS-07 datasets.
"""

from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field

from backend.news_intelligence.enums import (
    DatasetEligibilityStatus,
    EntityType,
    EventType,
    ExpectedImpactDirection,
    ImportanceLevel,
    IngestionStatus,
    MarketReactionClassification,
    NoveltyLevel,
    ReviewStatus,
    SentimentLabel,
    SourceOfficialTier,
    SourceType,
    TimestampQuality,
)


class ProviderMetadata(BaseModel):
    provider_id: str
    provider_name: str
    source_type: SourceType
    official_tier: SourceOfficialTier
    supported_symbols: str = "NIFTY_50 / NSE_EQUITIES"
    supported_historical_range: str
    timestamp_reliability: TimestampQuality
    rate_limit_note: str
    data_licensing_constraints: str
    health_status: str = "UNKNOWN"
    circuit_state: str = "CLOSED"
    last_successful_ingestion: Optional[str] = None
    last_failed_ingestion: Optional[str] = None
    known_limitations: List[str] = Field(default_factory=list)


class RawNewsItem(BaseModel):
    """Unnormalized item returned by an ingestion provider adapter."""

    source_id: str
    provider_article_id: Optional[str] = None
    symbol_hint: Optional[str] = None
    isin_hint: Optional[str] = None
    company_name_hint: Optional[str] = None
    headline: str
    summary_text: Optional[str] = None
    canonical_url: Optional[str] = None
    attachment_url: Optional[str] = None
    category_hint: Optional[str] = None
    exchdisstime_raw: Optional[str] = None
    an_dt_raw: Optional[str] = None
    rss_pubdate_raw: Optional[str] = None
    updated_at_raw: Optional[str] = None
    event_effective_raw: Optional[str] = None
    original_timezone: Optional[str] = None
    ingested_at_utc: Optional[str] = None
    language: str = "en"
    raw_payload: Dict[str, Any] = Field(default_factory=dict)


class ExtractedFinancialFigure(BaseModel):
    metric_name: str
    value: float
    unit: str
    currency: Optional[str] = None
    reporting_period: Optional[str] = None
    source_text_span: str
    extraction_confidence: float = Field(ge=0.0, le=1.0)
    extraction_method: str = "REGEX_SPAN_V1"
    review_required: bool = False


class TimestampAudit(BaseModel):
    exchdisstime_raw: Optional[str] = None
    an_dt_raw: Optional[str] = None
    rss_pubdate_raw: Optional[str] = None
    original_timezone: Optional[str] = None
    published_at_utc: Optional[str] = None
    updated_at_utc: Optional[str] = None
    ingested_at_utc: str
    first_seen_at_utc: str
    available_at_utc: str
    available_at_ist: str
    event_effective_at_utc: Optional[str] = None
    processed_at_utc: Optional[str] = None
    precedence_rule_applied: str
    timestamp_quality: TimestampQuality
    warnings: List[str] = Field(default_factory=list)


class NormalizedArticle(BaseModel):
    article_id: str
    source_id: str
    provider_article_id: Optional[str] = None
    canonical_url: Optional[str] = None
    attachment_url: Optional[str] = None
    content_hash: str
    headline_hash: str
    primary_symbol_hint: Optional[str] = None
    isin_hint: Optional[str] = None
    category_hint: Optional[str] = None
    headline: str
    summary_text: Optional[str] = None
    original_headline: str
    original_summary: Optional[str] = None
    timestamps: TimestampAudit
    ingestion_status: IngestionStatus = IngestionStatus.NORMALIZED
    cluster_id: Optional[str] = None
    revision_count: int = 1
    financial_figures: List[ExtractedFinancialFigure] = Field(default_factory=list)
    raw_payload: Dict[str, Any] = Field(default_factory=dict)


class EntityMatch(BaseModel):
    entity_type: EntityType
    company_id: Optional[str] = None
    nse_symbol: Optional[str] = None
    yahoo_symbol: Optional[str] = None
    isin: Optional[str] = None
    company_name: Optional[str] = None
    sector: Optional[str] = None
    industry: Optional[str] = None
    confidence: float = Field(ge=0.0, le=1.0)
    resolution_method: str
    matched_token: Optional[str] = None
    candidate_matches: List[str] = Field(default_factory=list)
    review_required: bool = False


class EventClassificationOutput(BaseModel):
    primary_event_type: EventType
    event_subtype: Optional[str] = None
    secondary_event_types: List[EventType] = Field(default_factory=list)
    event_description: str
    confidence: float = Field(ge=0.0, le=1.0)
    classification_method: str
    model_version: str
    supporting_evidence: List[str] = Field(default_factory=list)
    review_status: ReviewStatus = ReviewStatus.AUTO_ACCEPTED


class SentimentOutput(BaseModel):
    sentiment_label: SentimentLabel
    sentiment_score: Optional[float] = Field(default=None, ge=-1.0, le=1.0)
    confidence: float = Field(ge=0.0, le=1.0)
    expected_direction: ExpectedImpactDirection = ExpectedImpactDirection.UNCERTAIN
    method: str
    model_version: str
    evidence_spans: List[str] = Field(default_factory=list)
    contextual_notes: List[str] = Field(default_factory=list)
    language: str = "en"
    processed_at_utc: str
    review_status: ReviewStatus = ReviewStatus.AUTO_ACCEPTED


class ImportanceOutput(BaseModel):
    importance_score: float = Field(ge=0.0, le=100.0)
    importance_level: ImportanceLevel
    confidence: float = Field(ge=0.0, le=1.0)
    factors: Dict[str, float] = Field(default_factory=dict)
    evidence: List[str] = Field(default_factory=list)
    scoring_version: str


class NoveltyOutput(BaseModel):
    novelty_score: float = Field(ge=0.0, le=100.0)
    novelty_level: NoveltyLevel
    similarity_to_prior: float = Field(ge=0.0, le=1.0)
    prior_cluster_article_count: int = 0
    reason: str
    novelty_version: str


class StructuredFinancialEvent(BaseModel):
    event_id: str
    event_type: EventType
    event_subtype: Optional[str] = None
    event_description: str
    secondary_event_types: List[EventType] = Field(default_factory=list)
    entities: List[EntityMatch] = Field(default_factory=list)
    primary_symbol: Optional[str] = None  # Yahoo symbol when single-company mapped
    primary_nse_symbol: Optional[str] = None
    primary_sector: Optional[str] = None
    source_id: str
    source_official_tier: SourceOfficialTier
    source_article_ids: List[str] = Field(default_factory=list)
    story_cluster_id: Optional[str] = None
    published_at_utc: Optional[str] = None
    available_at_utc: str
    event_effective_at_utc: Optional[str] = None
    ingested_at_utc: str
    processed_at_utc: str
    timestamp_quality: TimestampQuality
    sentiment: SentimentOutput
    importance: ImportanceOutput
    novelty: NoveltyOutput
    entity_confidence: float = Field(ge=0.0, le=1.0)
    classification_confidence: float = Field(ge=0.0, le=1.0)
    source_reliability: float = Field(ge=0.0, le=1.0)
    financial_values: List[ExtractedFinancialFigure] = Field(default_factory=list)
    event_evidence: List[str] = Field(default_factory=list)
    classification_version: str
    processing_version: str
    event_status: str = "ACTIVE"
    review_status: ReviewStatus = ReviewStatus.AUTO_ACCEPTED
    created_at_utc: str
    updated_at_utc: str


class IngestionRunSummary(BaseModel):
    ingestion_id: str
    source_id: str
    ingestion_mode: str
    target_symbol: Optional[str] = None
    status: IngestionStatus
    items_fetched: int = 0
    items_persisted: int = 0
    items_duplicate: int = 0
    items_revised: int = 0
    items_failed: int = 0
    latency_ms: float = 0.0
    error_message: Optional[str] = None
    started_at_utc: str
    completed_at_utc: Optional[str] = None


class EventImpactWindowResult(BaseModel):
    impact_id: str
    event_id: str
    symbol: str
    event_date: str
    available_at_utc: str
    window_label: str
    methodology: str
    benchmark: str = "^NSEI"
    entry_session_date: Optional[str] = None
    exit_session_date: Optional[str] = None
    raw_return_pct: Optional[float] = None
    benchmark_return_pct: Optional[float] = None
    abnormal_return_pct: Optional[float] = None
    sector_return_pct: Optional[float] = None
    sector_relative_return_pct: Optional[float] = None
    volume_change_ratio: Optional[float] = None
    post_event_drawdown_pct: Optional[float] = None
    reaction_classification: MarketReactionClassification = MarketReactionClassification.INSUFFICIENT_DATA
    overlapping_events_count: int = 0
    data_quality: str = "VALID"
    notes: List[str] = Field(default_factory=list)


class ResearchEventDatasetManifest(BaseModel):
    dataset_id: str
    universe: str
    start_date: str
    end_date: str
    as_of_timestamp_utc: Optional[str] = None
    eligibility_status: DatasetEligibilityStatus
    is_survivorship_bias_free: bool = False
    includes_media_news: bool = False
    event_count: int = 0
    symbol_coverage_count: int = 0
    event_type_counts: Dict[str, int] = Field(default_factory=dict)
    source_coverage_counts: Dict[str, int] = Field(default_factory=dict)
    missing_ohlcv_events: int = 0
    limitations: List[str] = Field(default_factory=list)
    blocking_errors: List[str] = Field(default_factory=list)
    schema_version: str = "ps08_ds_v1.0"
    dataset_hash: str
    created_at_utc: str


class StrategyEventContext(BaseModel):
    """Point-in-time read-only context passed to PS-02 strategies (never bypasses RiskService)."""

    symbol: str
    decision_timestamp_utc: str
    available_events_count: int = 0
    high_importance_events_count: int = 0
    negative_high_importance_flag: bool = False
    earnings_window_flag: bool = False
    latest_sentiment_score: Optional[float] = None
    max_importance_score: float = 0.0
    event_ids: List[str] = Field(default_factory=list)
    warnings: List[str] = Field(default_factory=list)
    data_quality: str = "NO_RECENT_EVENTS"

