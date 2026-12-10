"""
Validated configuration schemas for PS-07 Strategy Research & Validation Engine.
"""

import hashlib
import json
from typing import List, Literal
from pydantic import BaseModel, Field


class ExperimentSettings(BaseModel):
    deterministic: bool = True
    default_random_seed: int = Field(default=42, ge=0)
    max_candidates: int = Field(default=500, ge=1, le=5000)


class WalkForwardSettings(BaseModel):
    window_mode: Literal["ROLLING", "EXPANDING"] = "EXPANDING"
    training_months: int = Field(default=18, ge=1)
    validation_months: int = Field(default=6, ge=1)
    test_months: int = Field(default=6, ge=1)
    step_months: int = Field(default=6, ge=1)
    minimum_training_sessions: int = Field(default=200, ge=20)
    minimum_fold_trades: int = Field(default=1, ge=0)


class SearchSettings(BaseModel):
    default_method: Literal["grid", "random"] = "random"
    max_budget: int = Field(default=30, ge=1, le=500)
    min_trades_for_selection: int = Field(default=5, ge=0)
    drawdown_penalty_weight: float = Field(default=0.5, ge=0.0)


class StatisticalSettings(BaseModel):
    confidence_level: float = Field(default=0.95, gt=0.5, lt=1.0)
    minimum_trade_count: int = Field(default=30, ge=5)
    bootstrap_samples: int = Field(default=2000, ge=100, le=20000)
    block_size: int = Field(default=5, ge=1)


class PromotionCriteria(BaseModel):
    require_data_eligibility: bool = True
    require_walk_forward: bool = True
    require_out_of_sample: bool = True
    require_robustness: bool = True
    require_statistical_validation: bool = True
    require_manual_review: bool = True
    min_oos_trades: int = Field(default=15, ge=1)
    min_oos_expectancy_inr: float = Field(default=0.0)
    max_acceptable_drawdown_pct: float = Field(default=20.0, gt=0.0, le=100.0)
    max_wf_negative_fold_fraction: float = Field(default=0.5, ge=0.0, le=1.0)
    disallow_fragile_robustness: bool = True


class PaperTrialSettings(BaseModel):
    isolated_accounts: bool = True
    default_execution_mode: Literal["SIGNAL_ONLY", "MANUAL", "AUTOMATED_PAPER"] = "SIGNAL_ONLY"
    require_explicit_automated_confirmation: bool = True
    default_initial_capital: float = Field(default=1_000_000.0, gt=0.0)


class StrategyResearchConfig(BaseModel):
    """Master configuration for PS-07 Strategy Research Engine."""

    engine_version: str = "1.0.0"
    enabled: bool = True
    universe: str = "NIFTY_50"
    benchmark: str = "^NSEI"
    risk_profile: Literal["CONSERVATIVE", "BALANCED", "AGGRESSIVE"] = "BALANCED"
    experiments: ExperimentSettings = Field(default_factory=ExperimentSettings)
    walk_forward: WalkForwardSettings = Field(default_factory=WalkForwardSettings)
    search: SearchSettings = Field(default_factory=SearchSettings)
    statistical_validation: StatisticalSettings = Field(default_factory=StatisticalSettings)
    promotion: PromotionCriteria = Field(default_factory=PromotionCriteria)
    paper_trials: PaperTrialSettings = Field(default_factory=PaperTrialSettings)
    report_formats: List[str] = Field(default_factory=lambda: ["json", "markdown", "csv"])

    def compute_hash(self) -> str:
        payload = json.dumps(self.model_dump(mode="json"), sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]

