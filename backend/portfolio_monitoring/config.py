"""
Configuration schemas and validation for PS-05 Portfolio Monitoring Engine.
All thresholds are explicit, bounded, and hashed deterministically for auditability.
"""

import hashlib
import json
from typing import Literal
from pydantic import BaseModel, Field, model_validator


class ValuationConfig(BaseModel):
    """Market-mark freshness and missing-price handling rules."""

    stale_warning_seconds: int = Field(default=300, gt=0, description="Seconds after which a mark is flagged DELAYED/WARNING.")
    stale_critical_seconds: int = Field(default=1800, gt=0, description="Seconds after which a mark is flagged STALE.")
    allow_stale_last_known_mark: bool = Field(
        default=True,
        description="Use last known price from PS-04 when stale, always tagged STALE/provisional.",
    )
    missing_price_policy: Literal["EXCLUDE_FROM_UNREALIZED", "FAIL_EQUITY"] = Field(
        default="EXCLUDE_FROM_UNREALIZED",
        description="Never fill missing prices with zero; mark equity unavailable/partial explicitly.",
    )
    treat_closed_market_as_normal: bool = Field(
        default=True,
        description="Outside NSE market hours/holidays, avoid treating closed feed as unexpected live outage.",
    )

    @model_validator(mode="after")
    def validate_thresholds(self) -> "ValuationConfig":
        if self.stale_critical_seconds < self.stale_warning_seconds:
            raise ValueError("stale_critical_seconds must be >= stale_warning_seconds")
        return self


class ConcentrationConfig(BaseModel):
    """Exposure and concentration warning/critical thresholds (percentage of equity, or 0-10000 HHI)."""

    single_position_warning_pct: float = Field(default=12.0, gt=0.0, le=100.0)
    single_position_critical_pct: float = Field(default=15.0, gt=0.0, le=100.0)
    sector_warning_pct: float = Field(default=25.0, gt=0.0, le=100.0)
    sector_critical_pct: float = Field(default=30.0, gt=0.0, le=100.0)
    strategy_warning_pct: float = Field(default=60.0, gt=0.0, le=100.0)
    strategy_critical_pct: float = Field(default=80.0, gt=0.0, le=100.0)
    min_cash_warning_pct: float = Field(default=10.0, ge=0.0, le=100.0)
    min_cash_critical_pct: float = Field(default=5.0, ge=0.0, le=100.0)
    high_hhi_warning: float = Field(default=2500.0, gt=0.0, le=10000.0)
    high_hhi_critical: float = Field(default=3500.0, gt=0.0, le=10000.0)

    @model_validator(mode="after")
    def validate_thresholds(self) -> "ConcentrationConfig":
        if self.single_position_critical_pct < self.single_position_warning_pct:
            raise ValueError("single_position_critical_pct must be >= single_position_warning_pct")
        if self.sector_critical_pct < self.sector_warning_pct:
            raise ValueError("sector_critical_pct must be >= sector_warning_pct")
        if self.strategy_critical_pct < self.strategy_warning_pct:
            raise ValueError("strategy_critical_pct must be >= strategy_warning_pct")
        if self.min_cash_critical_pct > self.min_cash_warning_pct:
            raise ValueError("min_cash_critical_pct must be <= min_cash_warning_pct")
        if self.high_hhi_critical < self.high_hhi_warning:
            raise ValueError("high_hhi_critical must be >= high_hhi_warning")
        return self


class DrawdownThresholdsConfig(BaseModel):
    """Drawdown and daily loss monitoring alert thresholds."""

    drawdown_warning_pct: float = Field(default=3.0, gt=0.0, le=100.0)
    drawdown_critical_pct: float = Field(default=5.0, gt=0.0, le=100.0)
    daily_loss_warning_pct: float = Field(default=1.5, gt=0.0, le=100.0)
    daily_loss_critical_pct: float = Field(default=2.0, gt=0.0, le=100.0)

    @model_validator(mode="after")
    def validate_thresholds(self) -> "DrawdownThresholdsConfig":
        if self.drawdown_critical_pct < self.drawdown_warning_pct:
            raise ValueError("drawdown_critical_pct must be >= drawdown_warning_pct")
        if self.daily_loss_critical_pct < self.daily_loss_warning_pct:
            raise ValueError("daily_loss_critical_pct must be >= daily_loss_warning_pct")
        return self


class AlertConfig(BaseModel):
    """Alert generation, deduplication, and cooldown configuration."""

    cooldown_minutes: int = Field(default=30, ge=0)
    risk_utilization_warning_pct: float = Field(default=75.0, gt=0.0, le=100.0)
    risk_utilization_critical_pct: float = Field(default=90.0, gt=0.0, le=100.0)
    stale_feed_pct_warning: float = Field(default=20.0, ge=0.0, le=100.0)
    stale_feed_pct_critical: float = Field(default=50.0, ge=0.0, le=100.0)
    unrealized_position_loss_warning_pct: float = Field(default=4.0, gt=0.0, le=100.0)
    unrealized_position_loss_critical_pct: float = Field(default=7.0, gt=0.0, le=100.0)
    reconciliation_alert_severity: Literal["WARNING", "CRITICAL"] = "CRITICAL"

    @model_validator(mode="after")
    def validate_thresholds(self) -> "AlertConfig":
        if self.risk_utilization_critical_pct < self.risk_utilization_warning_pct:
            raise ValueError("risk_utilization_critical_pct must be >= risk_utilization_warning_pct")
        if self.stale_feed_pct_critical < self.stale_feed_pct_warning:
            raise ValueError("stale_feed_pct_critical must be >= stale_feed_pct_warning")
        if self.unrealized_position_loss_critical_pct < self.unrealized_position_loss_warning_pct:
            raise ValueError("unrealized_position_loss_critical_pct must be >= unrealized_position_loss_warning_pct")
        return self


class SnapshotConfig(BaseModel):
    """Snapshot cadence and idempotent dedupe bucket configuration."""

    scheduled_interval_seconds: int = Field(default=300, gt=0)
    cycle_dedupe_bucket_seconds: int = Field(default=60, ge=1)
    persist_metrics_on_snapshot: bool = True


class PortfolioMonitoringConfig(BaseModel):
    """Master configuration for PS-05 Portfolio Monitoring Engine."""

    risk_profile: str = Field(default="BALANCED")
    monitoring_interval_seconds: int = Field(default=60, gt=0)
    accounting_tolerance_inr: float = Field(default=0.05, gt=0.0)
    valuation: ValuationConfig = Field(default_factory=ValuationConfig)
    concentration: ConcentrationConfig = Field(default_factory=ConcentrationConfig)
    drawdown: DrawdownThresholdsConfig = Field(default_factory=DrawdownThresholdsConfig)
    alerts: AlertConfig = Field(default_factory=AlertConfig)
    snapshots: SnapshotConfig = Field(default_factory=SnapshotConfig)

    def compute_hash(self) -> str:
        """Compute deterministic SHA-256 hash of monitoring configuration."""
        payload = json.dumps(self.model_dump(mode="json"), sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]

