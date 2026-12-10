"""
Validated Configuration Models for PS-11 Quantitative Strategy Intelligence & Adaptive Allocation.
Strictly enforces operating_mode = "RESEARCH_ONLY" and disables all live/paper execution switches.
"""

from typing import Dict, List, Literal, Optional
from pydantic import BaseModel, Field

from backend.strategy_intelligence.hashing import canonical_hash

PS11_ENGINE_VERSION = "1.0.0"


class EligibilityGateConfig(BaseModel):
    min_research_trades: int = Field(default=10, ge=1)
    min_oos_sessions: int = Field(default=20, ge=5)
    require_positive_expectancy_for_full_eligibility: bool = True
    max_allowed_drawdown_pct: float = Field(default=25.0, gt=0.0, le=100.0)
    max_allowed_cost_drag_bps: float = Field(default=100.0, gt=0.0)
    require_ps07_statistical_validation: bool = False  # If False, missing PS-07 marks ELIGIBLE_WITH_LIMITATIONS / RESEARCH_ONLY instead of blocking baseline
    min_zero_trade_ratio_inactive: float = Field(default=0.01, ge=0.0)


class StrategyScoringWeights(BaseModel):
    weights_version: str = "ps11_score_v1.0"
    oos_performance: float = 0.20
    statistical_confidence: float = 0.12
    robustness: float = 0.12
    walk_forward_consistency: float = 0.12
    execution_cost_viability: float = 0.15
    risk_stability: float = 0.12
    diversification_benefit: float = 0.08
    capacity: float = 0.05
    data_quality: float = 0.04


class AllocationConstraintConfig(BaseModel):
    long_only: Literal[True] = True
    min_strategy_weight: float = Field(default=0.0, ge=0.0, le=1.0)
    max_strategy_weight: float = Field(default=0.45, gt=0.0, le=1.0)
    max_family_allocation: float = Field(default=0.65, gt=0.0, le=1.0)
    max_cluster_allocation: float = Field(default=0.70, gt=0.0, le=1.0)
    min_cash_reserve_pct: float = Field(default=5.0, ge=0.0, le=50.0)
    max_turnover_per_rebalance: float = Field(default=0.35, gt=0.0, le=2.0)
    min_eligible_strategies: int = Field(default=2, ge=1)
    max_allowed_cost_pct_of_capital: float = Field(default=0.50, gt=0.0)
    default_risk_budgets: Dict[str, float] = Field(
        default_factory=lambda: {
            "trend_following": 0.30,
            "momentum": 0.25,
            "breakout": 0.20,
            "pullback": 0.20,
            "mean_reversion": 0.05,
        }
    )


class AdaptiveAllocationConfig(BaseModel):
    smoothing_alpha: float = Field(default=0.30, gt=0.0, le=1.0)
    baseline_shrinkage: float = Field(default=0.50, ge=0.0, le=1.0)
    max_weight_step_change: float = Field(default=0.15, gt=0.0, le=1.0)
    min_evidence_sessions: int = Field(default=40, ge=10)
    min_holding_sessions_before_rotation: int = Field(default=10, ge=1)
    rebalance_interval_sessions: int = Field(default=20, ge=5)
    drawdown_throttle_pct: float = Field(default=8.0, gt=0.0)
    drawdown_throttle_scale: float = Field(default=0.50, gt=0.0, le=1.0)
    high_correlation_penalty_threshold: float = Field(default=0.70, gt=0.0, lt=1.0)
    rolling_windows_sessions: List[int] = Field(default_factory=lambda: [20, 60, 120, 252])


class StrategyIntelligenceConfig(BaseModel):
    """Master configuration for PS-11 Strategy Intelligence & Adaptive Allocation."""

    engine_version: str = PS11_ENGINE_VERSION
    universe: str = "NIFTY_50"
    benchmark_symbol: str = "^NSEI"
    initial_capital_inr: float = Field(default=1_000_000.0, gt=0.0)
    random_seed: int = Field(default=42, ge=0)
    operating_mode: Literal["RESEARCH_ONLY"] = "RESEARCH_ONLY"

    # Hard Safety Controls (Disabled permanently in PS-11)
    allow_real_money: Literal[False] = False
    allow_broker_execution: Literal[False] = False
    allow_paper_execution: Literal[False] = False
    enable_production_suppression: Literal[False] = False

    strategy_families: Dict[str, str] = Field(
        default_factory=lambda: {
            "trend_following": "TREND_MOMENTUM",
            "momentum": "TREND_MOMENTUM",
            "breakout": "BREAKOUT_VOLATILITY",
            "pullback": "MEAN_PULLBACK_TREND",
            "mean_reversion": "MEAN_REVERSION",
        }
    )

    eligibility: EligibilityGateConfig = Field(default_factory=EligibilityGateConfig)
    scoring_weights: StrategyScoringWeights = Field(default_factory=StrategyScoringWeights)
    constraints: AllocationConstraintConfig = Field(default_factory=AllocationConstraintConfig)
    adaptive: AdaptiveAllocationConfig = Field(default_factory=AdaptiveAllocationConfig)

    def compute_hash(self) -> str:
        return canonical_hash(self, length=16)

