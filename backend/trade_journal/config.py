"""
Configuration schemas and validation for PS-06 Trade Journal & Execution Analytics Engine.
"""

import hashlib
import json
from typing import List
from pydantic import BaseModel, Field


class SynchronizationConfig(BaseModel):
    enabled: bool = True
    batch_size: int = Field(default=500, ge=10, le=5000)
    idempotent: bool = True


class AttributionConfig(BaseModel):
    require_signal_link: bool = False
    preserve_unknown_attribution: bool = True


class ExecutionAnalyticsConfig(BaseModel):
    calculate_slippage: bool = True
    require_valid_reference_price: bool = True
    max_reference_age_seconds: int = Field(default=3600, gt=0)
    high_slippage_warning_bps: float = Field(default=25.0, ge=0.0)


class PerformanceConfig(BaseModel):
    include_open_trades_in_completed_metrics: bool = False
    classify_breakeven_separately: bool = True
    breakeven_tolerance_inr: float = Field(default=0.01, ge=0.0)
    min_meaningful_sample_size: int = Field(default=20, ge=1)


class QualityConfig(BaseModel):
    entry_deviation_warning_pct: float = Field(default=1.0, gt=0.0)
    high_cost_to_gross_pct: float = Field(default=25.0, gt=0.0)


class ReconciliationConfig(BaseModel):
    enabled: bool = True
    strict_source_validation: bool = True
    pnl_tolerance_inr: float = Field(default=0.10, gt=0.0)


class ReportingConfig(BaseModel):
    formats: List[str] = Field(default_factory=lambda: ["json", "markdown", "csv"])


class TradeJournalConfig(BaseModel):
    """Master configuration contract for PS-06 Trade Journal Engine."""

    engine_version: str = "1.0.0"
    enabled: bool = True
    synchronization: SynchronizationConfig = Field(default_factory=SynchronizationConfig)
    attribution: AttributionConfig = Field(default_factory=AttributionConfig)
    execution_analytics: ExecutionAnalyticsConfig = Field(default_factory=ExecutionAnalyticsConfig)
    performance: PerformanceConfig = Field(default_factory=PerformanceConfig)
    quality: QualityConfig = Field(default_factory=QualityConfig)
    reconciliation: ReconciliationConfig = Field(default_factory=ReconciliationConfig)
    reporting: ReportingConfig = Field(default_factory=ReportingConfig)

    def compute_hash(self) -> str:
        payload = json.dumps(self.model_dump(mode="json"), sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]

