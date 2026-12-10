"""
Validated Configuration Models for PS-09 Portfolio Construction & Capital Allocation Engine.
Strict long-only Indian NSE equity defaults; zero real-money execution; no silent auto-trading.
"""

from typing import Dict, List, Literal, Optional
from pydantic import BaseModel, Field, model_validator

from backend.backtesting.backtest_config import SlippageConfig, TransactionCostConfig
from backend.portfolio_construction.enums import (
    CovarianceMethod,
    DuplicateHandlingRule,
    MissingSectorBehavior,
    OperatingMode,
    OptimizerType,
    RebalanceMode,
    ReturnMethod,
)
from backend.portfolio_construction.hashing import canonical_hash

PS09_ENGINE_VERSION = "1.0.0"


class CandidateConfig(BaseModel):
    max_stale_days: int = Field(default=5, ge=0, le=30)
    require_stop_loss: bool = True
    require_positive_rr: bool = True
    min_reward_risk_ratio: float = Field(default=1.0, ge=0.0)
    duplicate_rule: DuplicateHandlingRule = DuplicateHandlingRule.HIGHEST_CONFIDENCE
    strict_required_metadata: bool = False
    restricted_symbols: List[str] = Field(default_factory=list)


class RankingWeightsConfig(BaseModel):
    version: str = "ps09_rank_v1.0"
    strategy_quality_weight: float = Field(default=0.20, ge=0.0, le=1.0)
    risk_adjusted_signal_weight: float = Field(default=0.25, ge=0.0, le=1.0)
    liquidity_weight: float = Field(default=0.15, ge=0.0, le=1.0)
    regime_compatibility_weight: float = Field(default=0.15, ge=0.0, le=1.0)
    data_quality_weight: float = Field(default=0.15, ge=0.0, le=1.0)
    momentum_weight: float = Field(default=0.10, ge=0.0, le=1.0)
    event_risk_penalty_max: float = Field(default=15.0, ge=0.0, le=50.0)
    concentration_penalty_max: float = Field(default=10.0, ge=0.0, le=50.0)


class RiskEstimationConfig(BaseModel):
    return_method: ReturnMethod = ReturnMethod.SIMPLE
    lookback_sessions: int = Field(default=60, ge=20, le=504)
    min_observations: int = Field(default=20, ge=10, le=252)
    trading_days_per_year: int = Field(default=252, ge=240, le=260)
    covariance_method: CovarianceMethod = CovarianceMethod.LEDOIT_WOLF
    ewma_halflife: int = Field(default=21, ge=5, le=126)
    regularization_epsilon: float = Field(default=1e-6, gt=0.0, le=1e-2)
    high_correlation_warning: float = Field(default=0.80, gt=0.0, le=1.0)
    very_high_correlation_warning: float = Field(default=0.90, gt=0.0, le=1.0)


class OptimizerConfig(BaseModel):
    optimizer_version: str = "ps09_opt_v1.0"
    default_optimizer: OptimizerType = OptimizerType.EQUAL_WEIGHT
    fallback_optimizer: OptimizerType = OptimizerType.EQUAL_WEIGHT
    risk_aversion: float = Field(default=2.0, gt=0.0, le=50.0)
    l2_regularization: float = Field(default=0.01, ge=0.0, le=5.0)
    max_iterations: int = Field(default=500, ge=50, le=5000)
    tolerance: float = Field(default=1e-8, gt=0.0, le=1e-3)
    random_seed: int = Field(default=42, ge=0)
    risk_budgets_by_symbol: Dict[str, float] = Field(default_factory=dict)
    risk_budgets_by_sector: Dict[str, float] = Field(default_factory=dict)
    risk_budgets_by_strategy: Dict[str, float] = Field(default_factory=dict)


class ConstraintConfig(BaseModel):
    version: str = "ps09_const_v1.0"
    long_only: bool = True
    max_invested_capital_pct: float = Field(default=95.0, gt=0.0, le=100.0)
    min_cash_reserve_pct: float = Field(default=5.0, ge=0.0, le=100.0)
    max_single_stock_weight_pct: float = Field(default=10.0, gt=0.0, le=100.0)
    min_position_weight_pct: float = Field(default=0.0, ge=0.0, le=50.0)
    max_sector_weight_pct: float = Field(default=30.0, gt=0.0, le=100.0)
    max_industry_weight_pct: float = Field(default=20.0, gt=0.0, le=100.0)
    max_strategy_weight_pct: float = Field(default=100.0, gt=0.0, le=100.0)
    max_holdings: int = Field(default=10, ge=1, le=50)
    max_portfolio_volatility_pct: Optional[float] = Field(default=None, gt=0.0, le=100.0)
    max_turnover_pct: float = Field(default=30.0, gt=0.0, le=200.0)
    max_volume_participation_pct: float = Field(default=5.0, gt=0.0, le=50.0)
    missing_sector_behavior: MissingSectorBehavior = MissingSectorBehavior.ALLOW_WITH_WARNING
    allow_soft_relaxation: bool = False
    restricted_symbols: List[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_cash_and_caps(self) -> "ConstraintConfig":
        if not self.long_only:
            raise ValueError("PS-09 Indian cash equity engine strictly requires long_only=True.")
        if round(self.max_invested_capital_pct + self.min_cash_reserve_pct, 6) > 100.0001:
            raise ValueError("max_invested_capital_pct + min_cash_reserve_pct cannot exceed 100%.")
        if self.min_position_weight_pct > self.max_single_stock_weight_pct:
            raise ValueError("min_position_weight_pct cannot exceed max_single_stock_weight_pct.")
        return self


class CostLiquidityConfig(BaseModel):
    version: str = "ps09_cost_v1.0"
    transaction_cost: TransactionCostConfig = Field(default_factory=TransactionCostConfig)
    slippage: SlippageConfig = Field(default_factory=SlippageConfig)
    adv_lookback_sessions: int = Field(default=20, ge=5, le=120)
    max_volume_participation_pct: float = Field(default=5.0, gt=0.0, le=50.0)
    require_volume_for_liquidity_score: bool = True


class RebalanceConfig(BaseModel):
    mode: RebalanceMode = RebalanceMode.THRESHOLD_BASED
    abs_weight_deviation_pct: float = Field(default=2.0, ge=0.0, le=50.0)
    rel_weight_deviation_pct: float = Field(default=20.0, ge=0.0, le=200.0)
    max_turnover_pct: float = Field(default=30.0, gt=0.0, le=200.0)
    min_trade_notional_inr: float = Field(default=2000.0, ge=0.0)


class EventRiskIntegrationConfig(BaseModel):
    enabled: bool = False  # Strictly optional due to PS-08A negative/insufficient findings
    policy_id: str = "POL_B_EARNINGS_WINDOW"
    decision_cutoff_ist: str = "16:00:00"
    restrict_penalty_points: float = Field(default=15.0, ge=0.0, le=50.0)
    exclude_restricted_candidates: bool = False  # Must opt in; control comparison preserved


class PortfolioConstructionConfig(BaseModel):
    """Master configuration for PS-09 Portfolio Construction & Capital Allocation Engine."""

    engine_version: str = PS09_ENGINE_VERSION
    universe: str = "NIFTY_50"
    benchmark_symbol: str = "^NSEI"
    initial_capital: float = Field(default=1_000_000.0, gt=0.0)
    operating_mode: OperatingMode = OperatingMode.RESEARCH_ONLY

    # Hard Safety Flags (Non-negotiable defaults)
    allow_real_money: Literal[False] = False
    allow_broker_execution: Literal[False] = False
    allow_paper_execution: bool = False  # Must stay False in research; requires explicit opt-in session
    enable_production_suppression: bool = False

    candidates: CandidateConfig = Field(default_factory=CandidateConfig)
    ranking: RankingWeightsConfig = Field(default_factory=RankingWeightsConfig)
    risk_estimation: RiskEstimationConfig = Field(default_factory=RiskEstimationConfig)
    optimizer: OptimizerConfig = Field(default_factory=OptimizerConfig)
    constraints: ConstraintConfig = Field(default_factory=ConstraintConfig)
    cost_liquidity: CostLiquidityConfig = Field(default_factory=CostLiquidityConfig)
    rebalance: RebalanceConfig = Field(default_factory=RebalanceConfig)
    event_risk: EventRiskIntegrationConfig = Field(default_factory=EventRiskIntegrationConfig)

    def compute_hash(self) -> str:
        return canonical_hash(self, length=16)

