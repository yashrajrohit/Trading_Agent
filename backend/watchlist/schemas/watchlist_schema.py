"""
Pydantic Schemas for PS-02 Pre-Market Watchlist Builder.
Standardizes data exchange across DataQualityValidator, MarketRegimeDetector,
CandidateScreener, SetupDetector, LevelEstimator, CandidateScorer, WatchlistSelector,
WatchlistStorage, and future Strategy / Risk / Agentic Intelligence layers.
"""

from enum import Enum
from typing import List, Dict, Any, Optional
from pydantic import BaseModel, Field


class DataQualityStatus(str, Enum):
    """Data quality classification for candidate pre-screening."""
    VALID = "VALID"
    PARTIALLY_VALID = "PARTIALLY_VALID"
    INVALID = "INVALID"


class RejectionReason(str, Enum):
    """Machine-readable rejection codes."""
    INSUFFICIENT_HISTORY = "INSUFFICIENT_HISTORY"
    MISSING_REQUIRED_INDICATOR = "MISSING_REQUIRED_INDICATOR"
    STALE_DATA = "STALE_DATA"
    INVALID_OHLC = "INVALID_OHLC"
    ZERO_VOLUME = "ZERO_VOLUME"
    INVALID_PRICE = "INVALID_PRICE"
    DATA_GAP = "DATA_GAP"
    INDICATOR_WARMUP_INCOMPLETE = "INDICATOR_WARMUP_INCOMPLETE"
    DUPLICATE_TIMESTAMPS = "DUPLICATE_TIMESTAMPS"
    SYMBOL_MISMATCH = "SYMBOL_MISMATCH"
    PRICE_DISCONTINUITY = "PRICE_DISCONTINUITY"
    EXCLUDED_SYMBOL = "EXCLUDED_SYMBOL"
    FAILED_LIQUIDITY = "FAILED_LIQUIDITY"
    FAILED_TREND_FILTER = "FAILED_TREND_FILTER"
    FAILED_MOMENTUM_FILTER = "FAILED_MOMENTUM_FILTER"
    FAILED_VOLATILITY_FILTER = "FAILED_VOLATILITY_FILTER"
    BELOW_MIN_SCORE = "BELOW_MIN_SCORE"
    DISALLOWED_SETUP = "DISALLOWED_SETUP"
    SECTOR_CAP_REACHED = "SECTOR_CAP_REACHED"
    SETUP_CAP_REACHED = "SETUP_CAP_REACHED"
    WATCHLIST_FULL = "WATCHLIST_FULL"
    SCANNER_RECORD_UNAVAILABLE = "SCANNER_RECORD_UNAVAILABLE"


class MarketRegimeType(str, Enum):
    """Deterministic benchmark + breadth market regime classifications."""
    BULLISH = "BULLISH"
    BEARISH = "BEARISH"
    SIDEWAYS = "SIDEWAYS"
    HIGH_VOLATILITY = "HIGH_VOLATILITY"
    MIXED = "MIXED"
    UNKNOWN = "UNKNOWN"


class SetupType(str, Enum):
    """Supported pre-market setup classifications."""
    TREND_CONTINUATION = "TREND_CONTINUATION"
    BREAKOUT = "BREAKOUT"
    PULLBACK = "PULLBACK"
    MEAN_REVERSION = "MEAN_REVERSION"
    NO_SETUP = "NO_SETUP"


class DataQualityAssessment(BaseModel):
    """Output of the DataQualityValidator stage for a single symbol."""
    symbol: str
    status: DataQualityStatus
    rejection_reasons: List[RejectionReason] = Field(default_factory=list)
    issue_details: List[str] = Field(default_factory=list)
    missing_indicators: List[str] = Field(default_factory=list)
    warmup_incomplete_indicators: List[str] = Field(default_factory=list)
    observed_sessions: int = 0
    latest_date: Optional[str] = None
    days_behind_cutoff: Optional[int] = None


class MarketRegimeEvidence(BaseModel):
    """Supporting quantitative metrics and explanation for market regime classification."""
    benchmark_symbol: str
    latest_date: Optional[str] = None
    benchmark_close: Optional[float] = None
    sma_20: Optional[float] = None
    sma_50: Optional[float] = None
    sma_200: Optional[float] = None
    ema_20: Optional[float] = None
    ema_50: Optional[float] = None
    rsi_14: Optional[float] = None
    atr_pct: Optional[float] = None
    historical_volatility: Optional[float] = None
    return_5d: Optional[float] = None
    return_20d: Optional[float] = None
    breadth_above_sma20_pct: Optional[float] = None
    breadth_above_sma50_pct: Optional[float] = None
    breadth_positive_momentum_pct: Optional[float] = None
    evidence_strength: float = Field(default=0.0, ge=0.0, le=1.0)
    explanation: str = ""
    classified_at: str = ""
    configuration_version: str = "v1.0"


class MarketRegimeAssessment(BaseModel):
    """Market regime label combined with full deterministic evidence."""
    regime: MarketRegimeType
    evidence: MarketRegimeEvidence


class ScreeningStageResult(BaseModel):
    """Audit output of multi-stage candidate screening."""
    passed: bool
    failed_stages: List[str] = Field(default_factory=list)
    rejection_reasons: List[RejectionReason] = Field(default_factory=list)
    warnings: List[str] = Field(default_factory=list)
    stage_details: Dict[str, Any] = Field(default_factory=dict)


class SetupDetail(BaseModel):
    """
    Detected trading setup distinguishing observed market facts, calculated metrics,
    conditional triggers, and hypothetical levels.
    """
    setup_type: SetupType
    setup_quality: float = Field(default=0.0, ge=0.0, le=100.0, description="Quality score 0-100")
    observed_facts: List[str] = Field(default_factory=list)
    calculated_metrics: Dict[str, Any] = Field(default_factory=dict)
    trigger_condition: str = ""
    invalidation_condition: str = ""
    potential_entry_zone: Optional[str] = None
    hypothetical_stop_reference: Optional[float] = None
    hypothetical_target_reference: Optional[float] = None
    risk_reward_estimate: Optional[float] = None
    detection_timestamp: str = ""
    is_hypothetical: bool = Field(default=True, description="Always True: setup is not a confirmed trade signal")


class LevelEstimation(BaseModel):
    """Hypothetical long-only entry/stop/target levels with mathematical audit."""
    hypothetical_entry: Optional[float] = None
    hypothetical_stop: Optional[float] = None
    hypothetical_target: Optional[float] = None
    risk_reward_ratio: Optional[float] = None
    stop_method: Optional[str] = None
    target_method: Optional[str] = None
    stop_distance_pct: Optional[float] = None
    target_distance_pct: Optional[float] = None
    invalidation_condition: Optional[str] = None
    is_valid: bool = False
    explanation: str = ""


class DimensionScore(BaseModel):
    """Individual dimension score inside the 0-100 scoring model."""
    dimension: str
    weight: float
    raw_score_0_100: float = Field(..., ge=0.0, le=100.0)
    weighted_contribution: float
    available_metrics: List[str] = Field(default_factory=list)
    missing_metrics: List[str] = Field(default_factory=list)
    rationale: List[str] = Field(default_factory=list)


class ScoreBreakdown(BaseModel):
    """Full explainable score breakdown for a candidate."""
    overall_score: float = Field(..., ge=0.0, le=100.0)
    pre_regime_score: float = Field(..., ge=0.0, le=100.0)
    regime_adjustment: float = 0.0
    trend_score: float = Field(..., ge=0.0, le=100.0)
    momentum_score: float = Field(..., ge=0.0, le=100.0)
    relative_strength_score: float = Field(..., ge=0.0, le=100.0)
    liquidity_score: float = Field(..., ge=0.0, le=100.0)
    volatility_score: float = Field(..., ge=0.0, le=100.0)
    setup_score: float = Field(..., ge=0.0, le=100.0)
    dimensions: Dict[str, DimensionScore] = Field(default_factory=dict)
    applied_weights: Dict[str, float] = Field(default_factory=dict)
    scoring_profile: str = "balanced"
    scoring_profile_version: str = "v1.0"
    explanation: str = ""


class WatchlistCandidate(BaseModel):
    """Compact, complete candidate artifact stored in WatchlistResult."""
    symbol: str
    company_name: Optional[str] = None
    sector: Optional[str] = None
    industry: Optional[str] = None
    rank: int = Field(default=1, ge=1)
    score: float = Field(..., ge=0.0, le=100.0)
    eligibility_status: str = "ELIGIBLE"
    data_quality_status: DataQualityStatus = DataQualityStatus.VALID

    # Scanner metadata retained from input
    scanner_rank: Optional[int] = None
    scanner_score: Optional[float] = None
    scanner_verdict: Optional[str] = None

    # Compact metric snapshots (do NOT duplicate full OHLCV history)
    market_metrics: Dict[str, Any] = Field(default_factory=dict)
    indicator_snapshot: Dict[str, Any] = Field(default_factory=dict)
    trend_metrics: Dict[str, Any] = Field(default_factory=dict)
    momentum_metrics: Dict[str, Any] = Field(default_factory=dict)
    relative_strength_metrics: Dict[str, Any] = Field(default_factory=dict)
    liquidity_metrics: Dict[str, Any] = Field(default_factory=dict)
    volatility_metrics: Dict[str, Any] = Field(default_factory=dict)

    # Setup & hypothetical levels
    setup: SetupDetail
    hypothetical_entry: Optional[float] = None
    hypothetical_stop: Optional[float] = None
    hypothetical_target: Optional[float] = None
    risk_reward_ratio: Optional[float] = None
    invalidation_condition: Optional[str] = None

    # Scoring & explainability
    score_breakdown: ScoreBreakdown
    explanation: str = ""
    warnings: List[str] = Field(default_factory=list)


class RejectedCandidate(BaseModel):
    """Audit record for any candidate rejected during validation, screening, or selection."""
    symbol: str
    company_name: Optional[str] = None
    rejection_reasons: List[RejectionReason] = Field(default_factory=list)
    rejection_details: List[str] = Field(default_factory=list)
    data_quality_status: DataQualityStatus = DataQualityStatus.INVALID
    available_metrics: Dict[str, Any] = Field(default_factory=dict)


class WatchlistResult(BaseModel):
    """Top-level daily Pre-Market Watchlist artifact."""
    watchlist_id: str
    trading_date: str
    generated_at: str
    timezone: str = "Asia/Kolkata"
    universe: str
    benchmark: str = "^NSEI"
    market_regime: MarketRegimeType
    market_regime_evidence: MarketRegimeEvidence
    scanner_run_id: Optional[str] = None
    scanner_version: Optional[str] = None
    indicator_version: Optional[str] = None
    data_snapshot_timestamp: Optional[str] = None
    configuration_hash: str
    scoring_profile: str
    candidate_count: int = 0
    eligible_count: int = 0
    selected_count: int = 0
    rejected_count: int = 0
    status: str = "COMPLETED"
    is_data_stale: bool = False
    candidates: List[WatchlistCandidate] = Field(default_factory=list)
    rejected_candidates: List[RejectedCandidate] = Field(default_factory=list)
    generation_metadata: Dict[str, Any] = Field(default_factory=dict)

