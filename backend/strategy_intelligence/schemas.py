"""
Pydantic v2 Domain Schemas for PS-11 Quantitative Strategy Intelligence & Adaptive Allocation.
Preserves missing evidence honestly without fabricating returns or profitability.
"""

from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field

from backend.strategy_intelligence.enums import (
    AllocationMethodType,
    ProvenanceTag,
    ResearchConclusionType,
    SignalConflictPolicy,
    StrategyEligibilityState,
)


# ------------------------------------------------------------------
# Stage 2: Strategy Universe & Point-in-Time Eligibility
# ------------------------------------------------------------------

class StrategyUniverseEntry(BaseModel):
    strategy_id: str
    strategy_name: str
    strategy_version: str
    strategy_family: str
    config_hash: str
    research_version_id: Optional[str] = None
    available_from_date: Optional[str] = None
    is_active_at_cutoff: bool = True
    research_status: str = "UNASSESSED"
    validation_status: str = "MISSING"
    robustness_status: str = "MISSING"
    promotion_status: str = "NONE"
    data_eligibility: str = "UNKNOWN"
    execution_cost_eligibility: str = "UNKNOWN"
    risk_eligibility: str = "UNKNOWN"
    allocation_eligibility: StrategyEligibilityState = StrategyEligibilityState.INSUFFICIENT_EVIDENCE
    supported_regimes: List[str] = Field(default_factory=list)
    missing_evidence: List[str] = Field(default_factory=list)
    as_of_date: str
    provenance: ProvenanceTag = ProvenanceTag.OBSERVED_RESEARCH_RECORD


class StrategyUniverseReport(BaseModel):
    report_id: str
    as_of_date: str
    total_strategies: int = 0
    eligible_count: int = 0
    eligible_with_limitations_count: int = 0
    research_only_count: int = 0
    insufficient_evidence_count: int = 0
    inactive_or_unavailable_count: int = 0
    is_survivorship_bias_free: bool = False
    strategies: List[StrategyUniverseEntry] = Field(default_factory=list)
    limitations: List[str] = Field(default_factory=list)
    created_at_utc: str = ""


class StrategyEligibilityGateResult(BaseModel):
    gate_name: str
    passed: Optional[bool] = None  # None when evidence unavailable
    observed_value: Optional[str] = None
    threshold_value: str
    detail: str = ""


class StrategyEligibilityEvaluation(BaseModel):
    evaluation_id: str
    strategy_id: str
    strategy_version: str
    as_of_date: str
    eligibility_status: StrategyEligibilityState
    negative_expectancy_flagged: bool = False
    zero_trade_inactive: bool = False
    positive_allocation_blocked: bool = False
    gates: List[StrategyEligibilityGateResult] = Field(default_factory=list)
    missing_evidence: List[str] = Field(default_factory=list)
    reasons: List[str] = Field(default_factory=list)
    config_hash: str = ""
    created_at_utc: str = ""


class StrategyEligibilityReport(BaseModel):
    report_id: str
    as_of_date: str
    evaluations: List[StrategyEligibilityEvaluation] = Field(default_factory=list)
    eligible_strategy_ids: List[str] = Field(default_factory=list)
    excluded_strategy_ids: List[str] = Field(default_factory=list)
    created_at_utc: str = ""


# ------------------------------------------------------------------
# Stage 3: Strategy Performance Intelligence
# ------------------------------------------------------------------

class RollingWindowStats(BaseModel):
    window_sessions: int
    observations_available: int = 0
    sufficient_sample: bool = False
    cumulative_return_pct: Optional[float] = None
    annualized_volatility_pct: Optional[float] = None
    sharpe_ratio: Optional[float] = None
    max_drawdown_pct: Optional[float] = None


class StrategyCostSensitivitySummary(BaseModel):
    gross_return_pct: float = 0.0
    net_return_1x_pct: float = 0.0
    net_return_1_5x_pct: Optional[float] = None
    net_return_2x_pct: Optional[float] = None
    total_transaction_cost_inr: float = 0.0
    total_slippage_inr: float = 0.0
    cost_drag_bps: Optional[float] = None
    capacity_1d_5pct_adv_inr: Optional[float] = None
    cost_sensitive: bool = False


class StrategyPerformanceSnapshot(BaseModel):
    snapshot_id: str
    strategy_id: str
    strategy_version: str
    start_date: str
    end_date: str
    trading_sessions: int = 0
    total_trades: int = 0
    gross_return_pct: Optional[float] = None
    net_return_pct: Optional[float] = None
    cagr_pct: Optional[float] = None
    sharpe_ratio: Optional[float] = None
    sortino_ratio: Optional[float] = None
    max_drawdown_pct: Optional[float] = None
    calmar_ratio: Optional[float] = None
    profit_factor: Optional[float] = None
    expectancy_inr: Optional[float] = None
    win_rate_pct: Optional[float] = None
    avg_win_inr: Optional[float] = None
    avg_loss_inr: Optional[float] = None
    turnover_ratio: Optional[float] = None
    trade_frequency_per_month: Optional[float] = None
    avg_exposure_pct: Optional[float] = None
    annualized_volatility_pct: Optional[float] = None
    oos_sharpe: Optional[float] = None
    oos_net_return_pct: Optional[float] = None
    walk_forward_consistency_pct: Optional[float] = None
    persistence_score: Optional[float] = None
    rolling_stats: List[RollingWindowStats] = Field(default_factory=list)
    cost_sensitivity: Optional[StrategyCostSensitivitySummary] = None
    daily_dates: List[str] = Field(default_factory=list)
    daily_returns: List[float] = Field(default_factory=list)
    provenance: ProvenanceTag = ProvenanceTag.REPLAYED_BACKTEST_SIMULATION
    warnings: List[str] = Field(default_factory=list)
    created_at_utc: str = ""


class StrategyPerformanceReport(BaseModel):
    report_id: str
    start_date: str
    end_date: str
    snapshots: List[StrategyPerformanceSnapshot] = Field(default_factory=list)
    limitations: List[str] = Field(default_factory=list)
    created_at_utc: str = ""


# ------------------------------------------------------------------
# Stage 4: Ranking, Correlation, Diversification & Regime
# ------------------------------------------------------------------

class StrategyScoreComponent(BaseModel):
    factor: str
    weight: float
    raw_value: Optional[float] = None
    normalized_score: Optional[float] = None  # 0..100 or None if missing
    weighted_contribution: float = 0.0
    is_missing: bool = False
    note: str = ""


class StrategyRankingItem(BaseModel):
    rank: int
    strategy_id: str
    total_score: float
    eligibility_status: StrategyEligibilityState
    confidence_classification: str  # LOW, MODERATE, INSUFFICIENT
    diversification_contribution: Optional[float] = None
    components: List[StrategyScoreComponent] = Field(default_factory=list)
    missing_data_warnings: List[str] = Field(default_factory=list)
    risk_warnings: List[str] = Field(default_factory=list)
    cost_warnings: List[str] = Field(default_factory=list)
    disclaimer: str = "Research signal only; score does NOT represent probability of future profitability."


class StrategyRankingReport(BaseModel):
    ranking_id: str
    as_of_date: str
    weights_version: str
    rankings: List[StrategyRankingItem] = Field(default_factory=list)
    config_hash: str = ""
    created_at_utc: str = ""


class StrategyPairCorrelation(BaseModel):
    strategy_a: str
    strategy_b: str
    pearson_corr: Optional[float] = None
    spearman_corr: Optional[float] = None
    rolling_corr_std: Optional[float] = None
    stress_corr: Optional[float] = None
    overlap_sessions: int = 0
    warning: Optional[str] = None


class StrategyCorrelationReport(BaseModel):
    correlation_id: str
    as_of_date: str
    lookback_sessions: int
    strategy_ids: List[str] = Field(default_factory=list)
    excluded_inactive_strategies: List[str] = Field(default_factory=list)
    pearson_matrix: List[List[Optional[float]]] = Field(default_factory=list)
    spearman_matrix: List[List[Optional[float]]] = Field(default_factory=list)
    pair_details: List[StrategyPairCorrelation] = Field(default_factory=list)
    highly_correlated_clusters: List[List[str]] = Field(default_factory=list)
    effective_num_strategies: Optional[float] = None
    diversification_ratio: Optional[float] = None
    portfolio_volatility_pct: Optional[float] = None
    marginal_risk_contributions: Dict[str, float] = Field(default_factory=dict)
    diversification_breakdown_detected: bool = False
    warnings: List[str] = Field(default_factory=list)
    created_at_utc: str = ""


class RegimePerformanceRow(BaseModel):
    strategy_id: str
    regime: str
    trades: int = 0
    win_rate_pct: Optional[float] = None
    net_pnl_inr: float = 0.0
    expectancy_inr: Optional[float] = None
    profit_factor: Optional[float] = None


class RegimeIntelligenceReport(BaseModel):
    report_id: str
    as_of_date: str
    current_regime: str
    regime_evidence_strength: float = 0.0
    regime_explanation: str = ""
    performance_by_regime: List[RegimePerformanceRow] = Field(default_factory=list)
    regime_conditioned_eligibility: Dict[str, List[str]] = Field(default_factory=dict)
    transition_uncertainty_notes: List[str] = Field(default_factory=list)
    created_at_utc: str = ""


# ------------------------------------------------------------------
# Stage 5 & 6: Allocation Methods & Adaptive Allocation
# ------------------------------------------------------------------

class AllocationDecisionResult(BaseModel):
    decision_id: str
    experiment_id: Optional[str] = None
    method: AllocationMethodType
    decision_date: str
    information_cutoff_date: str
    regime_at_decision: str = "UNKNOWN"
    weights: Dict[str, float] = Field(default_factory=dict)
    capital_allocation_inr: Dict[str, float] = Field(default_factory=dict)
    risk_allocation_pct: Dict[str, float] = Field(default_factory=dict)
    cash_reserve_pct: float = 5.0
    expected_cost_bps: float = 0.0
    estimated_capacity_inr: Optional[float] = None
    allocation_turnover: float = 0.0
    constraints_satisfied: bool = True
    constraint_notes: List[str] = Field(default_factory=list)
    solver_status: str = "CONVERGED"
    fallback_used: bool = False
    fallback_reason: Optional[str] = None
    config_hash: str = ""
    created_at_utc: str = ""


class AllocationMethodSummaryRow(BaseModel):
    method: AllocationMethodType
    weights: Dict[str, float] = Field(default_factory=dict)
    gross_return_pct: float = 0.0
    net_return_pct: float = 0.0
    sharpe_ratio: Optional[float] = None
    max_drawdown_pct: float = 0.0
    annualized_volatility_pct: float = 0.0
    turnover: float = 0.0
    estimated_execution_cost_inr: float = 0.0
    diversification_ratio: Optional[float] = None
    effective_num_strategies: Optional[float] = None
    net_diff_vs_equal_weight_pct: float = 0.0
    fallback_used: bool = False
    notes: List[str] = Field(default_factory=list)


class AllocationComparisonReport(BaseModel):
    experiment_id: str
    decision_date: str
    start_date: str
    end_date: str
    baseline_method: AllocationMethodType = AllocationMethodType.ALLOC_A_EQUAL_WEIGHT
    method_rows: List[AllocationMethodSummaryRow] = Field(default_factory=list)
    conclusion: ResearchConclusionType = ResearchConclusionType.INSUFFICIENT_EVIDENCE
    conclusion_rationale: str = ""
    config_hash: str = ""
    created_at_utc: str = ""


class AdaptiveAllocationStep(BaseModel):
    step_date: str
    information_cutoff_date: str
    regime: str
    eligible_strategies: List[str] = Field(default_factory=list)
    frozen_weights: Dict[str, float] = Field(default_factory=dict)
    step_turnover: float = 0.0
    drawdown_throttled: bool = False
    reverted_to_baseline: bool = False
    step_net_return_pct: Optional[float] = None
    baseline_net_return_pct: Optional[float] = None


class AdaptiveAllocationReport(BaseModel):
    experiment_id: str
    start_date: str
    end_date: str
    rebalance_steps: List[AdaptiveAllocationStep] = Field(default_factory=list)
    mean_turnover_per_rebalance: float = 0.0
    weight_stability_score: float = 1.0
    adaptive_net_return_pct: float = 0.0
    adaptive_sharpe: Optional[float] = None
    adaptive_max_drawdown_pct: float = 0.0
    equal_weight_net_return_pct: float = 0.0
    equal_weight_sharpe: Optional[float] = None
    equal_weight_max_drawdown_pct: float = 0.0
    estimated_rebalance_cost_inr: float = 0.0
    conclusion: ResearchConclusionType = ResearchConclusionType.INSUFFICIENT_EVIDENCE
    notes: List[str] = Field(default_factory=list)
    created_at_utc: str = ""


# ------------------------------------------------------------------
# Stage 7 & 8: Multi-Strategy Portfolio & Capital Budgeting
# ------------------------------------------------------------------

class ConflictResolutionEvent(BaseModel):
    symbol: str
    conflicting_strategies: Dict[str, str] = Field(default_factory=dict)  # sid -> side
    resolution_policy: SignalConflictPolicy
    resolved_action: str
    resolved_net_capital_inr: float = 0.0
    notes: str = ""


class MultiStrategyPortfolioReport(BaseModel):
    portfolio_run_id: str
    as_of_date: str
    allocation_method: AllocationMethodType
    conflict_policy: SignalConflictPolicy
    total_capital_inr: float
    allocated_capital_inr: float
    cash_reserve_inr: float
    strategy_allocations_inr: Dict[str, float] = Field(default_factory=dict)
    aggregated_stock_weights: Dict[str, float] = Field(default_factory=dict)
    aggregated_family_weights: Dict[str, float] = Field(default_factory=dict)
    sector_metadata_missing_count: int = 0
    gross_exposure_pct: float = 0.0
    net_directional_exposure_pct: float = 0.0
    conflicts_detected: int = 0
    conflict_events: List[ConflictResolutionEvent] = Field(default_factory=list)
    rejected_or_scaled_count: int = 0
    estimated_execution_cost_inr: float = 0.0
    estimated_turnover_pct: float = 0.0
    diversification_ratio: Optional[float] = None
    portfolio_capacity_5pct_adv_inr: Optional[float] = None
    gross_pnl_inr: float = 0.0
    net_pnl_inr: float = 0.0
    warnings: List[str] = Field(default_factory=list)
    config_hash: str = ""
    created_at_utc: str = ""


class StrategyCapitalBudgetRow(BaseModel):
    strategy_id: str
    allocated_weight: float
    allocated_capital_inr: float
    utilization_pct: float
    return_on_allocated_capital_pct: Optional[float] = None
    risk_contribution_pct: Optional[float] = None
    cost_contribution_inr: float = 0.0
    turnover_contribution: float = 0.0
    drawdown_contribution_pct: Optional[float] = None
    capacity_5pct_adv_inr: Optional[float] = None
    capacity_utilization_pct: Optional[float] = None
    diversification_contribution: Optional[float] = None
    warnings: List[str] = Field(default_factory=list)


class StrategyCapitalBudgetReport(BaseModel):
    budget_id: str
    as_of_date: str
    total_capital_inr: float
    rows: List[StrategyCapitalBudgetRow] = Field(default_factory=list)
    system_warnings: List[str] = Field(default_factory=list)
    created_at_utc: str = ""


# ------------------------------------------------------------------
# Stage 9: Walk-Forward, Holdout, Bootstrap & Robustness
# ------------------------------------------------------------------

class AdaptiveWalkForwardFoldResult(BaseModel):
    fold_index: int
    train_start: str
    train_end: str
    test_start: str
    test_end: str
    is_holdout: bool = False
    eligible_strategies: List[str] = Field(default_factory=list)
    frozen_weights_by_method: Dict[str, Dict[str, float]] = Field(default_factory=dict)
    method_net_returns_pct: Dict[str, float] = Field(default_factory=dict)
    method_sharpes: Dict[str, Optional[float]] = Field(default_factory=dict)
    method_drawdowns_pct: Dict[str, float] = Field(default_factory=dict)
    method_costs_inr: Dict[str, float] = Field(default_factory=dict)
    method_turnovers: Dict[str, float] = Field(default_factory=dict)
    adaptive_minus_equal_weight_pct: Optional[float] = None


class BootstrapComparisonStats(BaseModel):
    bootstrap_seed: int
    bootstrap_samples: int
    mean_diff_adaptive_vs_equal_weight_pct: float = 0.0
    ci_low_pct: float = 0.0
    ci_high_pct: float = 0.0
    p_value_two_sided: Optional[float] = None
    methods_compared_count: int = 9
    multiple_testing_warning: str = (
        "Multiple allocation methods evaluated simultaneously; nominal differences do not imply statistical significance."
    )


class AdaptiveWalkForwardReport(BaseModel):
    experiment_id: str
    start_date: str
    end_date: str
    holdout_start: Optional[str] = None
    holdout_end: Optional[str] = None
    holdout_preserved_untouched: bool = True
    folds: List[AdaptiveWalkForwardFoldResult] = Field(default_factory=list)
    holdout_result: Optional[AdaptiveWalkForwardFoldResult] = None
    aggregate_oos_net_returns_pct: Dict[str, float] = Field(default_factory=dict)
    aggregate_oos_sharpes: Dict[str, Optional[float]] = Field(default_factory=dict)
    profitable_folds_pct: Dict[str, float] = Field(default_factory=dict)
    bootstrap_stats: Optional[BootstrapComparisonStats] = None
    conclusion: ResearchConclusionType = ResearchConclusionType.INSUFFICIENT_EVIDENCE
    conclusion_rationale: str = ""
    failure_conditions_detected: List[str] = Field(default_factory=list)
    config_hash: str = ""
    created_at_utc: str = ""


class RobustnessScenarioOutcome(BaseModel):
    scenario_name: str
    category: str  # COST, SLIPPAGE, LIQUIDITY, VOLATILITY, CORRELATION, REGIME_LAG, PERTURBATION, EVENT_RISK
    equal_weight_net_pct: float
    adaptive_net_pct: float
    diff_adaptive_minus_ew_pct: float
    adaptive_turnover: float = 0.0
    notes: str = ""


class AdaptiveRobustnessReport(BaseModel):
    robustness_id: str
    start_date: str
    end_date: str
    random_seed: int = 42
    scenarios: List[RobustnessScenarioOutcome] = Field(default_factory=list)
    event_aware_comparison: Optional[Dict[str, Any]] = None
    adaptive_survived_stress_count: int = 0
    total_scenarios: int = 0
    conclusion: ResearchConclusionType = ResearchConclusionType.INSUFFICIENT_EVIDENCE
    created_at_utc: str = ""


class ExecutionCostAwareAllocationReport(BaseModel):
    report_id: str
    start_date: str
    end_date: str
    gross_allocation_return_pct: float
    net_after_tx_return_pct: float
    net_after_conservative_slip_pct: float
    capacity_constrained_return_pct: float
    liquidity_aware_return_pct: float
    combined_cost_aware_return_pct: float
    equal_weight_net_return_pct: float
    high_turnover_warning_strategies: List[str] = Field(default_factory=list)
    cost_erosion_pct: float = 0.0
    notes: List[str] = Field(default_factory=list)
    created_at_utc: str = ""


class StrategyIntelligenceMasterResult(BaseModel):
    experiment_id: str
    as_of_date: str
    start_date: str
    end_date: str
    universe_report: StrategyUniverseReport
    eligibility_report: StrategyEligibilityReport
    performance_report: StrategyPerformanceReport
    ranking_report: StrategyRankingReport
    correlation_report: StrategyCorrelationReport
    regime_report: RegimeIntelligenceReport
    allocation_comparison: AllocationComparisonReport
    adaptive_report: AdaptiveAllocationReport
    portfolio_report: MultiStrategyPortfolioReport
    capital_budget_report: StrategyCapitalBudgetReport
    cost_aware_report: ExecutionCostAwareAllocationReport
    walk_forward_report: Optional[AdaptiveWalkForwardReport] = None
    robustness_report: Optional[AdaptiveRobustnessReport] = None
    overall_conclusion: ResearchConclusionType = ResearchConclusionType.INSUFFICIENT_EVIDENCE
    research_only_verdict: str = "All strategies remain RESEARCH_ONLY; no allocation change recommended without stronger OOS evidence."
    config_hash: str = ""
    dataset_hash: str = ""
    created_at_utc: str = ""

