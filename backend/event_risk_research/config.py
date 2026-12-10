"""
Validated configuration models for PS-08A Historical Disclosure Research & Validation.
Strict safety & resource bounds enforced cleanly for local Windows execution.
"""

import hashlib
import json
from typing import List, Literal, Optional
from pydantic import BaseModel, Field

from backend.event_risk_research.enums import (
    EventRiskPolicyType,
    MissingEventBehavior,
    UniverseBackfillMode,
)
from backend.news_intelligence.enums import EventType, SentimentLabel, TimestampQuality


class BackfillSettings(BaseModel):
    default_universe_mode: UniverseBackfillMode = UniverseBackfillMode.CURRENT_NIFTY50_BACKFILL
    window_days: int = Field(default=90, ge=7, le=365)
    conservative_rpm: int = Field(default=12, ge=1, le=15)  # Strictly below NSE 15 rpm max
    min_delay_seconds: float = Field(default=0.5, ge=0.2)
    per_window_limit: int = Field(default=200, ge=10, le=500)
    process_after_fetch: bool = True


class EventStudySettings(BaseModel):
    benchmark: str = "^NSEI"
    horizons: List[str] = Field(default_factory=lambda: ["0D", "1D", "2D", "3D", "5D", "10D", "20D"])
    return_type: Literal["SIMPLE"] = "SIMPLE"
    pre_event_vol_lookback: int = Field(default=20, ge=5, le=60)
    overlap_window_sessions: int = Field(default=5, ge=1, le=20)
    min_category_sample_size: int = Field(default=15, ge=5)
    bootstrap_samples: int = Field(default=1000, ge=200, le=10000)
    random_seed: int = Field(default=42, ge=0)
    importance_buckets: List[List[float]] = Field(
        default_factory=lambda: [[0, 20], [21, 40], [41, 60], [61, 80], [81, 100]]
    )


class EventRiskPolicyConfig(BaseModel):
    policy_id: str
    policy_name: str
    policy_type: EventRiskPolicyType
    policy_version: str = "ps08a_pol_v1.0"
    applicable_event_types: List[EventType] = Field(default_factory=list)
    min_importance_score: float = Field(default=0.0, ge=0.0, le=100.0)
    restricted_sentiment_labels: List[SentimentLabel] = Field(default_factory=list)
    pre_event_sessions: int = Field(default=1, ge=0, le=5)
    post_event_sessions: int = Field(default=1, ge=0, le=10)
    lookback_calendar_days: int = Field(default=10, ge=1, le=45)
    min_entity_confidence: float = Field(default=0.80, ge=0.0, le=1.0)
    min_classification_confidence: float = Field(default=0.60, ge=0.0, le=1.0)
    allowed_timestamp_qualities: List[TimestampQuality] = Field(
        default_factory=lambda: [TimestampQuality.HIGH, TimestampQuality.MEDIUM]
    )
    overlap_behavior: Literal["RESTRICT_IF_ANY_MATCH", "RESTRICT_ONLY_HIGHEST"] = "RESTRICT_IF_ANY_MATCH"
    missing_data_behavior: MissingEventBehavior = MissingEventBehavior.ALLOW_WITH_WARNING
    unknown_event_behavior: MissingEventBehavior = MissingEventBehavior.ALLOW_WITH_WARNING

    def compute_hash(self) -> str:
        payload = json.dumps(self.model_dump(mode="json"), sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]


class ForwardCollectionSettings(BaseModel):
    enabled: bool = True
    poll_interval_minutes: int = Field(default=60, ge=15)
    daily_cron_hour_ist: int = Field(default=16, ge=0, le=23)
    daily_cron_minute_ist: int = Field(default=45, ge=0, le=59)
    batch_limit_per_source: int = Field(default=50, ge=5, le=200)
    stale_hours_threshold: int = Field(default=48, ge=1)


class EventRiskResearchConfig(BaseModel):
    """Master configuration for PS-08A Historical Disclosure Research & Event-Risk Validation."""

    engine_version: str = "1.0.0"
    universe: str = "NIFTY_50"
    backfill: BackfillSettings = Field(default_factory=BackfillSettings)
    event_study: EventStudySettings = Field(default_factory=EventStudySettings)
    forward_collection: ForwardCollectionSettings = Field(default_factory=ForwardCollectionSettings)
    decision_cutoff_time_ist: str = "16:00:00"  # Matches PS-02 BacktestEngine post-close signal submission
    enable_production_suppression: bool = False  # Strictly disabled by rule 2.3
    real_money_enabled: bool = False             # Strictly disabled

    def compute_hash(self) -> str:
        payload = json.dumps(self.model_dump(mode="json"), sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]

