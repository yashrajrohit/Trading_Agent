"""
Centralized Configuration Module for PS-04 Market Feed & Forward Validation Engine.
Loads provider choices, polling intervals, freshness thresholds per DataMode,
anomaly detection rules, and environment credentials (placeholders only; zero hardcoded secrets).
"""

import os
from enum import Enum
from typing import List, Dict, Optional, Literal
from pydantic import BaseModel, Field

FEED_ENGINE_VERSION = "1.0.0"


class DataMode(str, Enum):
    """Verified temporal classification of market data observations."""
    HISTORICAL = "HISTORICAL"
    END_OF_DAY = "END_OF_DAY"
    DELAYED = "DELAYED"
    REALTIME = "REALTIME"
    UNKNOWN = "UNKNOWN"


class PollingMode(str, Enum):
    END_OF_DAY = "END_OF_DAY"
    SCHEDULED_POLLING = "SCHEDULED_POLLING"
    STREAMING = "STREAMING"


class QualityStatus(str, Enum):
    VALID = "VALID"
    WARNING = "WARNING"
    INVALID = "INVALID"
    STALE = "STALE"
    MISSING = "MISSING"
    UNKNOWN = "UNKNOWN"


class BackoffConfig(BaseModel):
    max_retries: int = Field(default=3, ge=0, le=10)
    base_delay_seconds: float = Field(default=1.0, ge=0.05)
    backoff_factor: float = Field(default=2.0, ge=1.0)
    max_jitter_seconds: float = Field(default=0.25, ge=0.0)
    circuit_breaker_failure_threshold: int = Field(default=3, ge=1)
    circuit_breaker_cooldown_seconds: int = Field(default=120, ge=5)


class FreshnessThresholds(BaseModel):
    """Separate freshness age limits per verified DataMode (never one-size-fits-all)."""
    realtime_max_age_seconds: int = Field(default=15, ge=1)
    delayed_max_age_seconds: int = Field(default=1500, ge=1)  # 25 min accommodates ~15m Yahoo exchange delay
    intraday_candle_max_age_seconds: int = Field(default=900, ge=1)
    eod_max_age_hours: int = Field(default=24, ge=1)
    historical_max_age_days: int = Field(default=3650, ge=1)
    max_future_clock_skew_seconds: int = Field(default=5, ge=0)


class AnomalyThresholds(BaseModel):
    max_single_jump_warning_pct: float = Field(default=15.0, gt=0.0)
    max_single_jump_extreme_pct: float = Field(default=35.0, gt=0.0)
    flag_repeated_identical_timestamp: bool = Field(default=True)
    flag_volume_reset: bool = Field(default=True)


class ProviderConfig(BaseModel):
    provider_name: str
    enabled: bool = True
    poll_interval_min_seconds: int = Field(default=60, ge=5)
    request_timeout_seconds: int = Field(default=15, ge=1)
    batch_size: int = Field(default=50, ge=1, le=200)
    api_key_env_var: Optional[str] = None
    api_secret_env_var: Optional[str] = None
    requires_credentials: bool = False

    def load_credentials(self) -> tuple[bool, Dict[str, Optional[str]], Optional[str]]:
        """Safely resolve credentials from environment variables without logging secrets."""
        if not self.requires_credentials:
            return True, {}, None
        k = os.getenv(self.api_key_env_var) if self.api_key_env_var else None
        s = os.getenv(self.api_secret_env_var) if self.api_secret_env_var else None
        if not k:
            return False, {}, f"MISSING_CREDENTIAL: Env var '{self.api_key_env_var}' is unset for provider '{self.provider_name}'."
        return True, {"api_key": k, "api_secret": s}, None


class MarketFeedConfig(BaseModel):
    """Master configuration for PS-04 Feed Coordinator, Quality Engine, and Recorder."""
    enabled: bool = Field(default=True)
    universe: Literal["NIFTY_50", "NIFTY_100"] = Field(default="NIFTY_50")
    primary_provider: str = Field(default="yfinance_delayed")
    fallback_providers: List[str] = Field(default_factory=list)
    polling_mode: PollingMode = Field(default=PollingMode.SCHEDULED_POLLING)
    polling_interval_seconds: int = Field(default=60, ge=5)
    max_concurrency: int = Field(default=2, ge=1, le=8)
    max_queue_size: int = Field(default=500, ge=10)
    streaming_enabled: bool = Field(default=False)
    forward_recording_enabled: bool = Field(default=True)
    deduplication_enabled: bool = Field(default=True)
    retention_days: int = Field(default=90, ge=1)
    allow_closed_market_maintenance: bool = Field(default=False)
    critical_completion_floor_pct: float = Field(default=50.0, ge=0.0, le=100.0)
    default_forward_horizon_sessions: int = Field(default=5, ge=1)
    freshness: FreshnessThresholds = Field(default_factory=FreshnessThresholds)
    backoff: BackoffConfig = Field(default_factory=BackoffConfig)
    anomalies: AnomalyThresholds = Field(default_factory=AnomalyThresholds)
    provider_configs: Dict[str, ProviderConfig] = Field(
        default_factory=lambda: {
            "yfinance_delayed": ProviderConfig(
                provider_name="yfinance_delayed",
                enabled=True,
                poll_interval_min_seconds=60,
                request_timeout_seconds=15,
                batch_size=50,
                requires_credentials=False,
            ),
            "local_eod_store": ProviderConfig(
                provider_name="local_eod_store",
                enabled=True,
                poll_interval_min_seconds=60,
                request_timeout_seconds=15,
                batch_size=50,
                requires_credentials=False,
            ),
        }
    )

