"""
Pydantic domain contracts for PS-07 Strategy Research, Robustness, Walk-Forward & Paper Trials.
"""

from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field

from backend.strategy_research.enums import (
    DataEligibilityStatus,
    ExperimentStatus,
    ExperimentType,
    ForwardDiscrepancyStatus,
    PaperTrialStatus,
    PromotionStatus,
    RobustnessClassification,
    StatisticalClassification,
)


class StrategyResearchVersion(BaseModel):
    version_id: str
    strategy_id: str
    strategy_name: str
    implementation_version: str
    config_version: str
    config_hash: str
    code_version: Optional[str] = None
    indicator_config_hash: str
    risk_config_hash: str
    execution_config_hash: str
    universe: str
    benchmark: str
    parameters: Dict[str, Any] = Field(default_factory=dict)
    required_indicators: List[str] = Field(default_factory=list)
    supported_regimes: List[str] = Field(default_factory=list)
    full_config: Dict[str, Any] = Field(default_factory=dict)
    notes: Optional[str] = None
    created_at: str


class ResearchDataManifest(BaseModel):
    manifest_id: str
    manifest_hash: str
    universe: str
    benchmark: str
    start_date: str
    end_date: str
    symbols_requested: int
    symbols_with_data: int
    missing_symbols: List[str] = Field(default_factory=list)
    min_observed_date: Optional[str] = None
    max_observed_date: Optional[str] = None
    total_bar_rows: int = 0
    benchmark_rows: int = 0
    universe_method: str = "POINT_IN_TIME"
    is_survivorship_bias_free: bool = False
    index_membership_rows: int = 0
    created_at: str


class ResearchDataEligibilityReport(BaseModel):
    status: DataEligibilityStatus
    universe: str
    start_date: str
    end_date: str
    is_survivorship_bias_free: bool = False
    universe_method: str = "CURRENT_UNIVERSE_FALLBACK"
    valid_symbols_count: int = 0
    insufficient_history_symbols: List[str] = Field(default_factory=list)
    ohlcv_anomalies_count: int = 0
    zero_or_negative_volume_bars: int = 0
    duplicate_date_symbols: List[str] = Field(default_factory=list)
    benchmark_available: bool = False
    corporate_actions_present: bool = False
    limitations: List[str] = Field(default_factory=list)
    blocking_errors: List[str] = Field(default_factory=list)
    checked_at: str


class ResearchExperiment(BaseModel):
    experiment_id: str
    experiment_name: str
    experiment_type: ExperimentType
    strategy_id: str
    strategy_version_id: str
    strategy_config_hash: str
    universe_id: str
    universe_definition_hash: str
    benchmark_id: str
    start_date: str
    end_date: str
    training_window: Optional[str] = None
    validation_window: Optional[str] = None
    test_window: Optional[str] = None
    execution_config_hash: str
    risk_config_hash: str
    data_version: str = "1.0"
    data_manifest_hash: str
    random_seed: int = 42
    experiment_config_hash: str
    eligibility_status: DataEligibilityStatus
    is_survivorship_bias_free: bool = False
    experiment_status: ExperimentStatus = ExperimentStatus.CREATED
    failure_reason: Optional[str] = None
    manifest: ResearchDataManifest
    eligibility: ResearchDataEligibilityReport
    config_payload: Dict[str, Any] = Field(default_factory=dict)
    created_at: str
    started_at: Optional[str] = None
    completed_at: Optional[str] = None


class ResearchExperimentRun(BaseModel):
    run_id: str
    experiment_id: str
    run_number: int = 1
    status: ExperimentStatus
    config_hash: str
    random_seed: int
    started_at: str
    completed_at: Optional[str] = None
    summary: Dict[str, Any] = Field(default_factory=dict)
    report_paths: Dict[str, str] = Field(default_factory=dict)
    error_message: Optional[str] = None


class CompactPerformanceSummary(BaseModel):
    total_trades: int = 0
    winning_trades: int = 0
    losing_trades: int = 0
    win_rate_pct: Optional[float] = None
    profit_factor: Optional[float] = None
    expectancy_inr: Optional[float] = None
    gross_pnl: float = 0.0
    net_pnl: float = 0.0
    total_return_pct: float = 0.0
    cagr_pct: Optional[float] = None
    maximum_drawdown_pct: float = 0.0
    sharpe_ratio: Optional[float] = None
    sortino_ratio: Optional[float] = None
    calmar_ratio: Optional[float] = None
    avg_holding_days: float = 0.0
    total_transaction_costs: float = 0.0
    total_slippage_cost: float = 0.0
    turnover_ratio: float = 0.0
    average_exposure_pct: float = 0.0
    benchmark_return_pct: Optional[float] = None
    backtest_id: Optional[str] = None
    is_survivorship_bias_free: bool = False
    sample_warning: Optional[str] = None


class BaselineStrategyReport(BaseModel):
    strategy_id: str
    strategy_version_id: str
    experiment_id: str
    run_id: str
    metrics: CompactPerformanceSummary
    regime_summary: List[Dict[str, Any]] = Field(default_factory=list)
    diagnostics: List[str] = Field(default_factory=list)


class CandidateEvaluation(BaseModel):
    candidate_index: int
    params: Dict[str, Any]
    params_hash: str
    status: str = "EVALUATED"  # EVALUATED, REJECTED_INVALID, FAILED
    rejection_or_error: Optional[str] = None
    composite_score: Optional[float] = None
    train_metrics: Optional[CompactPerformanceSummary] = None
    validation_metrics: Optional[CompactPerformanceSummary] = None


class ParameterSearchResult(BaseModel):
    experiment_id: str
    run_id: str
    strategy_id: str
    method: str
    random_seed: int
    budget: int
    candidates_evaluated: int
    candidates_rejected_or_failed: int
    selected_candidate: Optional[CandidateEvaluation] = None
    all_candidates: List[CandidateEvaluation] = Field(default_factory=list)
    warnings: List[str] = Field(default_factory=list)


class WalkForwardFoldResult(BaseModel):
    fold_index: int
    train_start: str
    train_end: str
    validation_start: str
    validation_end: str
    test_start: str
    test_end: str
    selected_params: Dict[str, Any] = Field(default_factory=dict)
    selected_config_hash: Optional[str] = None
    train_metrics: Optional[CompactPerformanceSummary] = None
    validation_metrics: Optional[CompactPerformanceSummary] = None
    test_metrics: Optional[CompactPerformanceSummary] = None
    test_trade_pnls: List[float] = Field(default_factory=list)
    test_contaminated: bool = False
    status: str = "COMPLETED"
    notes: List[str] = Field(default_factory=list)


class WalkForwardResult(BaseModel):
    experiment_id: str
    run_id: str
    strategy_id: str
    window_mode: str
    folds_count: int
    completed_folds_count: int
    folds: List[WalkForwardFoldResult] = Field(default_factory=list)
    aggregate_test_trades: int = 0
    aggregate_test_net_pnl: float = 0.0
    aggregate_test_expectancy_inr: Optional[float] = None
    aggregate_test_win_rate_pct: Optional[float] = None
    profitable_folds_count: int = 0
    fold_consistency_pct: Optional[float] = None
    worst_fold_drawdown_pct: Optional[float] = None
    parameter_stability_score: Optional[float] = None
    distinct_selected_param_sets: int = 0
    limitations: List[str] = Field(default_factory=list)


class OutOfSampleResult(BaseModel):
    experiment_id: str
    run_id: str
    strategy_id: str
    strategy_version_id: str
    frozen_params: Dict[str, Any] = Field(default_factory=dict)
    test_start: str
    test_end: str
    evaluation_count_on_test_period: int = 1
    is_contaminated: bool = False
    metrics: CompactPerformanceSummary
    warnings: List[str] = Field(default_factory=list)


class SensitivityPoint(BaseModel):
    scenario_name: str
    scenario_type: str  # PARAMETER_NEIGHBOR, COST_STRESS, EXECUTION_STRESS
    params_or_assumptions: Dict[str, Any] = Field(default_factory=dict)
    net_pnl: float = 0.0
    total_return_pct: float = 0.0
    total_trades: int = 0
    maximum_drawdown_pct: float = 0.0
    expectancy_inr: Optional[float] = None
    profit_factor: Optional[float] = None
    total_costs: float = 0.0


class RobustnessResult(BaseModel):
    robustness_id: str
    experiment_id: str
    run_id: str
    strategy_id: str
    classification: RobustnessClassification
    parameter_neighbors: List[SensitivityPoint] = Field(default_factory=list)
    cost_scenarios: List[SensitivityPoint] = Field(default_factory=list)
    execution_scenarios: List[SensitivityPoint] = Field(default_factory=list)
    profitable_neighbor_fraction: Optional[float] = None
    pnl_dispersion_std: Optional[float] = None
    survives_high_cost_stress: bool = False
    findings: List[str] = Field(default_factory=list)


class StatisticalValidationResult(BaseModel):
    validation_id: str
    experiment_id: str
    run_id: str
    strategy_id: str
    classification: StatisticalClassification
    sample_trades: int
    mean_expectancy_inr: Optional[float] = None
    median_expectancy_inr: Optional[float] = None
    std_trade_pnl_inr: Optional[float] = None
    confidence_level: float = 0.95
    bootstrap_method: str = "IID_AND_CIRCULAR_BLOCK_BOOTSTRAP"
    bootstrap_samples: int = 2000
    bootstrap_seed: int = 42
    ci_lower_mean_pnl_inr: Optional[float] = None
    ci_upper_mean_pnl_inr: Optional[float] = None
    block_ci_lower_mean_pnl_inr: Optional[float] = None
    block_ci_upper_mean_pnl_inr: Optional[float] = None
    win_rate_ci_lower_pct: Optional[float] = None
    win_rate_ci_upper_pct: Optional[float] = None
    candidates_tested_in_search: int = 1
    strategy_versions_evaluated: int = 1
    deflated_sharpe_note: str = ""
    warnings: List[str] = Field(default_factory=list)


class RegimeAnalysisResult(BaseModel):
    experiment_id: str
    run_id: str
    strategy_id: str
    regime_model_version: str = "WatchlistMarketRegimeDetector_v1"
    breakdown: List[Dict[str, Any]] = Field(default_factory=list)
    regime_fragile: bool = False
    dominant_regime: Optional[str] = None
    notes: List[str] = Field(default_factory=list)


class PromotionDecision(BaseModel):
    promotion_id: str
    experiment_id: str
    strategy_version_id: str
    strategy_id: str
    status: PromotionStatus
    config_hash: str
    criteria_checks: Dict[str, bool] = Field(default_factory=dict)
    reasons: List[str] = Field(default_factory=list)
    manual_review_required: bool = True
    manual_review_approved: bool = False
    reviewer: Optional[str] = None
    reviewed_at: Optional[str] = None
    created_at: str


class PaperTrialState(BaseModel):
    trial_id: str
    promotion_id: str
    experiment_id: str
    strategy_version_id: str
    strategy_id: str
    account_id: str
    account_name: str
    execution_mode: str
    trial_status: PaperTrialStatus
    start_date: str
    end_date: Optional[str] = None
    initial_capital: float
    universe: str
    observed_metrics: Dict[str, Any] = Field(default_factory=dict)
    forward_discrepancy_status: ForwardDiscrepancyStatus = ForwardDiscrepancyStatus.INSUFFICIENT_FORWARD_SAMPLE
    discrepancy_notes: List[str] = Field(default_factory=list)
    created_at: str
    updated_at: str

