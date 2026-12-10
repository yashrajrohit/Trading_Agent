"""
Pydantic v2 domain schemas for PS-08A Historical Disclosure Research & Event-Risk Validation.
"""

from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field

from backend.event_risk_research.enums import (
    BackfillJobStatus,
    CheckpointStatus,
    FilterDecisionType,
    MarketSessionAlignment,
    StrategyAcceptanceStatus,
    UniverseBackfillMode,
)
from backend.news_intelligence.enums import DatasetEligibilityStatus


class BackfillCheckpointState(BaseModel):
    checkpoint_id: str
    job_id: str
    nse_symbol: str
    window_index: int
    window_start: str
    window_end: str
    status: CheckpointStatus
    fetched_count: int = 0
    persisted_count: int = 0
    duplicate_count: int = 0
    revised_count: int = 0
    error_message: Optional[str] = None
    updated_at_utc: str


class BackfillJobState(BaseModel):
    job_id: str
    source_id: str = "nse_corporate_announcements"
    universe_mode: UniverseBackfillMode
    start_date: str
    end_date: str
    status: BackfillJobStatus
    total_symbols: int = 0
    completed_symbols: int = 0
    total_windows: int = 0
    successful_windows: int = 0
    failed_windows: int = 0
    fetched_records: int = 0
    persisted_records: int = 0
    duplicate_records: int = 0
    revised_records: int = 0
    events_processed: int = 0
    config_hash: str
    started_at_utc: str
    completed_at_utc: Optional[str] = None
    symbol_coverage: Dict[str, int] = Field(default_factory=dict)
    monthly_coverage: Dict[str, int] = Field(default_factory=dict)
    yearly_coverage: Dict[str, int] = Field(default_factory=dict)
    limitations: List[str] = Field(default_factory=list)


class HistoricalDisclosureQualityAudit(BaseModel):
    audit_id: str
    universe_mode: UniverseBackfillMode
    start_date: str
    end_date: str
    eligibility_status: DatasetEligibilityStatus
    is_survivorship_bias_free: bool = False
    total_events_audited: int = 0
    eligible_events_count: int = 0
    unresolved_entities_count: int = 0
    ambiguous_entities_count: int = 0
    high_ts_quality_count: int = 0
    unverified_ts_count: int = 0
    missing_ohlcv_count: int = 0
    missing_benchmark_count: int = 0
    session_alignment_counts: Dict[str, int] = Field(default_factory=dict)
    blocking_reasons: List[str] = Field(default_factory=list)
    limitations: List[str] = Field(default_factory=list)
    remediations: List[str] = Field(default_factory=list)
    created_at_utc: str


class EventStudyDatasetItem(BaseModel):
    event_id: str
    source_article_ids: List[str]
    symbol: str
    nse_symbol: str
    event_category: str
    available_at_utc: str
    published_at_utc: Optional[str] = None
    timestamp_quality: str
    session_alignment: MarketSessionAlignment
    first_eligible_session_date: Optional[str] = None
    sentiment_label: str
    sentiment_score: Optional[float] = None
    importance_score: float
    novelty_score: float
    entity_confidence: float
    classification_confidence: float
    market_regime_at_event: str = "UNKNOWN"
    overlapping_events_count: int = 0
    overlapping_event_ids: List[str] = Field(default_factory=list)
    horizon_returns: Dict[str, Optional[float]] = Field(default_factory=dict)
    horizon_abnormal_returns: Dict[str, Optional[float]] = Field(default_factory=dict)
    benchmark_returns: Dict[str, Optional[float]] = Field(default_factory=dict)
    volume_ratio_1d: Optional[float] = None
    volatility_change_ratio: Optional[float] = None
    mae_5d_pct: Optional[float] = None
    mfe_5d_pct: Optional[float] = None
    eligible_for_study: bool = True
    warnings: List[str] = Field(default_factory=list)


class EventStudyGroupMetrics(BaseModel):
    group_name: str
    horizon: str
    sample_size: int
    companies_count: int
    sufficient_sample: bool
    mean_raw_return_pct: Optional[float] = None
    mean_abnormal_return_pct: Optional[float] = None
    median_abnormal_return_pct: Optional[float] = None
    std_abnormal_return_pct: Optional[float] = None
    positive_abnormal_pct: Optional[float] = None
    negative_abnormal_pct: Optional[float] = None
    mean_volume_ratio: Optional[float] = None
    median_volume_ratio: Optional[float] = None
    mean_volatility_change_ratio: Optional[float] = None
    mean_mae_pct: Optional[float] = None
    mean_mfe_pct: Optional[float] = None
    ci_lower_pct: Optional[float] = None
    ci_upper_pct: Optional[float] = None
    p_value_permutation: Optional[float] = None
    p_value_bh_adjusted: Optional[float] = None
    cohens_d: Optional[float] = None


class EventStudyExperimentResult(BaseModel):
    study_id: str
    dataset_id: str
    dataset_hash: str
    universe_mode: str
    start_date: str
    end_date: str
    benchmark: str = "^NSEI"
    return_formula: str = "SIMPLE: AR_i,t = R_i,t - R_m,t"
    eligibility_status: DatasetEligibilityStatus
    is_survivorship_bias_free: bool = False
    total_events_analyzed: int = 0
    non_overlapping_events_count: int = 0
    category_metrics: List[EventStudyGroupMetrics] = Field(default_factory=list)
    polarity_metrics: List[EventStudyGroupMetrics] = Field(default_factory=list)
    importance_bucket_metrics: List[EventStudyGroupMetrics] = Field(default_factory=list)
    regime_metrics: List[EventStudyGroupMetrics] = Field(default_factory=list)
    clean_vs_overlap_comparison: Dict[str, Any] = Field(default_factory=dict)
    limitations: List[str] = Field(default_factory=list)
    created_at_utc: str


class EventPolicyEvaluationDecision(BaseModel):
    symbol: str
    decision_date: str
    decision_timestamp_utc: str
    policy_id: str
    decision: FilterDecisionType
    reason: str
    matched_event_ids: List[str] = Field(default_factory=list)


class SkippedTradeOpportunityCost(BaseModel):
    total_entry_plans_blocked: int = 0
    matched_baseline_trades: int = 0
    avoided_losing_trades: int = 0
    missed_profitable_trades: int = 0
    net_pnl_avoided_losses: float = 0.0
    net_pnl_missed_winners: float = 0.0
    net_opportunity_benefit: float = 0.0
    notes: List[str] = Field(default_factory=list)


class StrategyVariantSummary(BaseModel):
    total_trades: int
    win_rate_pct: Optional[float] = None
    net_pnl: float
    total_return_pct: float
    cagr_pct: Optional[float] = None
    maximum_drawdown_pct: float
    sharpe_ratio: Optional[float] = None
    sortino_ratio: Optional[float] = None
    profit_factor: Optional[float] = None
    expectancy_inr: Optional[float] = None
    avg_holding_days: Optional[float] = None
    total_costs: float


class EventAwareExperimentResult(BaseModel):
    experiment_id: str
    strategy_id: str
    strategy_version_id: str
    policy_id: str
    policy_name: str
    policy_config_hash: str
    dataset_id: str
    dataset_hash: str
    experiment_mode: str  # SINGLE_COMPARISON, WALK_FORWARD, HOLDOUT
    start_date: str
    end_date: str
    eligibility_status: DatasetEligibilityStatus
    is_survivorship_bias_free: bool = False
    baseline_reproduced: bool = True
    baseline_summary: StrategyVariantSummary
    event_aware_summary: StrategyVariantSummary
    deltas: Dict[str, Optional[float]] = Field(default_factory=dict)
    opportunity_cost: SkippedTradeOpportunityCost = Field(default_factory=SkippedTradeOpportunityCost)
    fold_results: List[Dict[str, Any]] = Field(default_factory=list)
    statistical_summary: Dict[str, Any] = Field(default_factory=dict)
    robustness_summary: Dict[str, Any] = Field(default_factory=dict)
    acceptance_status: StrategyAcceptanceStatus
    acceptance_reasons: List[str] = Field(default_factory=list)
    config_hash: str
    created_at_utc: str


class ForwardCollectionRunSummary(BaseModel):
    collection_id: str
    trigger_mode: str
    status: str
    total_sources_polled: int
    healthy_sources: int
    stale_or_failed_sources: int
    new_articles: int
    revised_articles: int
    new_events: int
    source_statuses: List[Dict[str, Any]] = Field(default_factory=list)
    warnings: List[str] = Field(default_factory=list)
    started_at_utc: str
    completed_at_utc: Optional[str] = None

