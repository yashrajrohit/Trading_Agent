"""
Pydantic v2 Domain Schemas for PS-09 Portfolio Construction & Capital Allocation Engine.
"""

from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field

from backend.portfolio_construction.enums import (
    CandidateEligibilityStatus,
    CandidateRejectionReason,
    CandidateSourceType,
    CovarianceMethod,
    OperatingMode,
    OptimizerType,
    RebalanceMode,
    ReturnMethod,
    SolverStatus,
)


class PortfolioCandidate(BaseModel):
    candidate_id: str
    symbol: str
    nse_symbol: str
    exchange: str = "NSE"
    strategy_id: str
    signal_id: str
    decision_date: str
    decision_timestamp_utc: str
    source_type: CandidateSourceType = CandidateSourceType.TRADE_PLAN
    source_ref_id: str = ""
    direction: str = "LONG"

    entry_price: Optional[float] = None
    stop_loss: Optional[float] = None
    target_price: Optional[float] = None
    expected_holding_sessions: Optional[int] = None
    signal_strength: Optional[float] = None  # 0..100 or 0..1 normalized
    confidence: Optional[float] = None       # 0..1
    reward_risk_ratio: Optional[float] = None
    trade_risk_per_share: Optional[float] = None

    # Metadata & Risk Inputs (Never fabricated)
    sector: Optional[str] = None
    sector_is_missing: bool = True
    industry: Optional[str] = None
    industry_is_missing: bool = True
    adv_shares_20d: Optional[float] = None
    adv_value_inr_20d: Optional[float] = None
    annualized_volatility: Optional[float] = None
    recent_momentum_pct: Optional[float] = None
    market_regime: str = "UNKNOWN"

    # Strategy quality & Event Risk (strictly point-in-time)
    strategy_oos_sharpe: Optional[float] = None
    strategy_expectancy: Optional[float] = None
    strategy_max_drawdown_pct: Optional[float] = None
    data_quality_score: Optional[float] = None  # 0..100
    data_latest_date: Optional[str] = None
    event_risk_status: str = "NOT_EVALUATED"
    event_risk_policy_id: Optional[str] = None
    event_risk_event_ids: List[str] = Field(default_factory=list)
    event_risk_penalty: float = 0.0

    # Eligibility & attribution
    eligibility_status: CandidateEligibilityStatus = CandidateEligibilityStatus.ELIGIBLE
    rejection_reasons: List[CandidateRejectionReason] = Field(default_factory=list)
    limitations: List[str] = Field(default_factory=list)
    consolidated_strategy_ids: List[str] = Field(default_factory=list)
    consolidated_signal_ids: List[str] = Field(default_factory=list)
    metadata: Dict[str, Any] = Field(default_factory=dict)


class CandidateAggregationReport(BaseModel):
    report_id: str
    decision_date: str
    total_raw_candidates: int = 0
    eligible_count: int = 0
    eligible_with_limitations_count: int = 0
    rejected_count: int = 0
    pending_review_count: int = 0
    duplicate_signals_merged: int = 0
    conflicting_signals_detected: int = 0
    excluded_data_quality_count: int = 0
    excluded_risk_count: int = 0
    limitations: List[str] = Field(default_factory=list)
    candidates: List[PortfolioCandidate] = Field(default_factory=list)


class RankedCandidate(BaseModel):
    rank: int
    candidate_id: str
    symbol: str
    strategy_id: str
    total_score: float
    feature_scores: Dict[str, Optional[float]] = Field(default_factory=dict)
    weighted_contributions: Dict[str, float] = Field(default_factory=dict)
    penalties: Dict[str, float] = Field(default_factory=dict)
    missing_inputs: List[str] = Field(default_factory=list)
    weights_version: str = "ps09_rank_v1.0"
    explanation: str = ""
    candidate: PortfolioCandidate


class CorrelationPairWarning(BaseModel):
    symbol_a: str
    symbol_b: str
    correlation: float
    severity: str  # HIGH_CORRELATION_WARNING or VERY_HIGH_CORRELATION_WARNING


class CovarianceMatrixResult(BaseModel):
    estimation_date: str
    symbols: List[str]
    return_method: ReturnMethod
    covariance_method: CovarianceMethod
    lookback_sessions: int
    observations_used: int
    annualized_volatility_by_symbol: Dict[str, Optional[float]] = Field(default_factory=dict)
    covariance_matrix: List[List[float]] = Field(default_factory=list)
    correlation_matrix: List[List[float]] = Field(default_factory=list)
    condition_number: Optional[float] = None
    is_positive_semidefinite: bool = True
    warnings: List[str] = Field(default_factory=list)
    dataset_hash: str = ""


class CorrelationAnalysisReport(BaseModel):
    estimation_date: str
    symbols: List[str]
    correlation_matrix: List[List[float]] = Field(default_factory=list)
    highest_correlated_pairs: List[CorrelationPairWarning] = Field(default_factory=list)
    highly_correlated_clusters: List[List[str]] = Field(default_factory=list)
    mean_pairwise_correlation: Optional[float] = None
    sector_correlation_warnings: List[str] = Field(default_factory=list)
    warnings: List[str] = Field(default_factory=list)


class PositionRiskContribution(BaseModel):
    symbol: str
    weight: float
    volatility_annual_pct: Optional[float] = None
    marginal_risk_contribution: float = 0.0
    component_risk_contribution: float = 0.0
    pct_of_total_risk: float = 0.0


class PortfolioRiskReport(BaseModel):
    estimation_date: str
    portfolio_volatility_annual_pct: float = 0.0
    diversification_ratio: Optional[float] = None
    effective_n_positions: float = 0.0
    top_risk_contributor_symbol: Optional[str] = None
    sector_weights_pct: Dict[str, float] = Field(default_factory=dict)
    industry_weights_pct: Dict[str, float] = Field(default_factory=dict)
    strategy_weights_pct: Dict[str, float] = Field(default_factory=dict)
    position_risks: List[PositionRiskContribution] = Field(default_factory=list)
    warnings: List[str] = Field(default_factory=list)


class ConstraintCheckItem(BaseModel):
    constraint_name: str
    passed: bool
    severity: str = "HARD"  # HARD or SOFT
    limit_value: Optional[float] = None
    observed_value: Optional[float] = None
    details: str = ""


class ConstraintValidationReport(BaseModel):
    is_feasible: bool
    hard_violations: int = 0
    soft_warnings: int = 0
    conflicting_constraints: List[str] = Field(default_factory=list)
    soft_relaxations_applied: List[str] = Field(default_factory=list)
    checks: List[ConstraintCheckItem] = Field(default_factory=list)


class OptimizerResult(BaseModel):
    optimizer_name: OptimizerType
    optimizer_version: str
    solver_status: SolverStatus
    converged: bool = False
    fallback_used: bool = False
    fallback_from: Optional[OptimizerType] = None
    original_failure_reason: Optional[str] = None
    objective_value: Optional[float] = None
    weights: Dict[str, float] = Field(default_factory=dict)
    cash_weight: float = 0.0
    expected_return_annual_pct: Optional[float] = None
    estimated_volatility_annual_pct: Optional[float] = None
    diversification_ratio: Optional[float] = None
    risk_contributions: List[PositionRiskContribution] = Field(default_factory=list)
    constraint_validation: ConstraintValidationReport
    warnings: List[str] = Field(default_factory=list)


class PositionAllocation(BaseModel):
    symbol: str
    strategy_id: str
    consolidated_strategy_ids: List[str] = Field(default_factory=list)
    sector: Optional[str] = None
    sector_is_missing: bool = True
    industry: Optional[str] = None
    target_weight: float
    target_amount_inr: float
    current_shares: int = 0
    current_value_inr: float = 0.0
    entry_price: float
    stop_loss: Optional[float] = None
    target_shares: int
    delta_shares: int = 0
    allocated_capital_inr: float
    actual_weight: float
    estimated_transaction_cost_inr: float = 0.0
    estimated_slippage_inr: float = 0.0
    stop_loss_risk_inr: float = 0.0
    stop_loss_risk_pct_capital: float = 0.0
    adv_participation_pct: Optional[float] = None
    estimated_days_to_complete: Optional[float] = None
    liquidity_eligible: bool = True
    risk_engine_decision: str = "APPROVED"
    risk_contribution_pct: float = 0.0
    rationale: str = ""


class CapitalAllocationPlan(BaseModel):
    allocation_run_id: str
    decision_date: str
    operating_mode: OperatingMode = OperatingMode.RESEARCH_ONLY
    optimizer_used: OptimizerType
    solver_status: SolverStatus
    fallback_used: bool = False
    total_capital_inr: float
    starting_cash_inr: float
    invested_capital_inr: float
    cash_reserve_inr: float
    cash_reserve_pct: float
    total_estimated_costs_inr: float
    total_estimated_slippage_inr: float
    total_stop_loss_risk_inr: float
    allocations: List[PositionAllocation] = Field(default_factory=list)
    rejected_or_trimmed: List[str] = Field(default_factory=list)
    constraint_validation: ConstraintValidationReport
    portfolio_risk: Optional[PortfolioRiskReport] = None
    event_risk_notes: List[str] = Field(default_factory=list)
    warnings: List[str] = Field(default_factory=list)
    config_hash: str = ""
    dataset_hash: str = ""
    created_at_utc: str = ""


class RebalanceOrderProposal(BaseModel):
    symbol: str
    action: str  # BUY, SELL, HOLD, SKIP_BELOW_THRESHOLD
    current_shares: int
    target_shares: int
    delta_shares: int
    current_weight_pct: float
    target_weight_pct: float
    weight_diff_pct: float
    trade_value_inr: float
    estimated_transaction_cost_inr: float = 0.0
    estimated_slippage_inr: float = 0.0
    reason: str = ""


class RebalanceResult(BaseModel):
    rebalance_id: str
    decision_date: str
    rebalance_mode: RebalanceMode
    should_rebalance: bool = False
    current_equity_inr: float
    current_cash_inr: float
    post_rebalance_cash_inr: float
    estimated_turnover_pct: float = 0.0
    estimated_total_costs_inr: float = 0.0
    estimated_total_slippage_inr: float = 0.0
    order_proposals: List[RebalanceOrderProposal] = Field(default_factory=list)
    constraint_validation: ConstraintValidationReport
    explanation: str = ""
    paper_execution_performed: bool = False
    warnings: List[str] = Field(default_factory=list)
    config_hash: str = ""
    created_at_utc: str = ""


class PortfolioResearchMetrics(BaseModel):
    optimizer_name: OptimizerType
    total_return_pct: float = 0.0
    cagr_pct: Optional[float] = None
    annualized_volatility_pct: Optional[float] = None
    sharpe_ratio: Optional[float] = None
    sortino_ratio: Optional[float] = None
    maximum_drawdown_pct: float = 0.0
    calmar_ratio: Optional[float] = None
    win_rate_pct: float = 0.0
    profit_factor: Optional[float] = None
    mean_turnover_pct: float = 0.0
    average_cash_pct: float = 0.0
    average_holdings: float = 0.0
    max_sector_concentration_pct: Optional[float] = None
    max_industry_concentration_pct: Optional[float] = None
    mean_diversification_ratio: Optional[float] = None
    total_transaction_costs_inr: float = 0.0
    total_slippage_estimate_inr: float = 0.0
    exposure_adjusted_return_pct: Optional[float] = None
    rebalance_count: int = 0
    fallback_count: int = 0
    infeasible_count: int = 0
    benchmark_return_pct: Optional[float] = None
    excess_vs_equal_weight_pct: Optional[float] = None


class PortfolioResearchComparison(BaseModel):
    experiment_id: str
    start_date: str
    end_date: str
    initial_capital_inr: float
    rebalance_frequency_sessions: int = 20
    is_survivorship_bias_free: bool = False
    method_results: List[PortfolioResearchMetrics] = Field(default_factory=list)
    statistical_notes: List[str] = Field(default_factory=list)
    limitations: List[str] = Field(default_factory=list)
    config_hash: str = ""
    created_at_utc: str = ""


class PortfolioResearchFoldResult(BaseModel):
    fold_index: int
    train_start: str
    train_end: str
    test_start: str
    test_end: str
    is_holdout: bool = False
    metrics_by_optimizer: Dict[str, PortfolioResearchMetrics] = Field(default_factory=dict)


class PortfolioWalkForwardResult(BaseModel):
    experiment_id: str
    start_date: str
    end_date: str
    holdout_start: Optional[str] = None
    holdout_end: Optional[str] = None
    holdout_preserved_untouched: bool = True
    folds: List[PortfolioResearchFoldResult] = Field(default_factory=list)
    aggregate_oos_metrics: List[PortfolioResearchMetrics] = Field(default_factory=list)
    holdout_metrics: List[PortfolioResearchMetrics] = Field(default_factory=list)
    warnings: List[str] = Field(default_factory=list)
    config_hash: str = ""
    created_at_utc: str = ""


class PortfolioRobustnessScenario(BaseModel):
    scenario_name: str
    optimizer_name: OptimizerType
    total_return_pct: float
    maximum_drawdown_pct: float
    sharpe_ratio: Optional[float] = None
    mean_turnover_pct: float = 0.0
    fallback_count: int = 0
    notes: str = ""


class PortfolioRobustnessResult(BaseModel):
    experiment_id: str
    start_date: str
    end_date: str
    scenarios: List[PortfolioRobustnessScenario] = Field(default_factory=list)
    conclusions: List[str] = Field(default_factory=list)
    created_at_utc: str = ""

