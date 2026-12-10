"""
Pydantic v2 Domain Schemas for PS-10 Execution Quality & Market Microstructure Research Engine.
Every metric preserves strict EvidenceSourceType provenance.
"""

from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field

from backend.execution_research.enums import (
    CostBenchmarkType,
    EvidenceSourceType,
    ExecutionDataQualityStatus,
    ExecutionOrderStyle,
    ExecutionPolicyType,
    ExecutionViabilityStatus,
    ImpactModelType,
    LiquidityTier,
)


class NormalizedFillRecord(BaseModel):
    fill_id: str
    order_id: str
    symbol: str
    side: str
    quantity: int
    reference_price: Optional[float] = None
    fill_price: float
    slippage_bps: Optional[float] = None
    slippage_amount: Optional[float] = None
    transaction_cost: float = 0.0
    brokerage: float = 0.0
    stt: float = 0.0
    exchange_charges: float = 0.0
    sebi_charges: float = 0.0
    stamp_duty: float = 0.0
    gst: float = 0.0
    fill_timestamp_ist: Optional[str] = None
    fill_timestamp_utc: Optional[str] = None
    market_source: str = "UNKNOWN"
    provenance: EvidenceSourceType = EvidenceSourceType.OBSERVED_PAPER_EXECUTION


class NormalizedExecutionOrder(BaseModel):
    order_id: str
    parent_order_id: Optional[str] = None
    trade_id: Optional[str] = None
    account_id: Optional[str] = None
    symbol: str
    exchange: str = "NSE"
    side: str
    order_type: str
    requested_quantity: int
    filled_quantity: int
    remaining_quantity: int
    average_fill_price: Optional[float] = None
    reference_price: Optional[float] = None
    order_status: str
    strategy_id: str = "UNKNOWN"
    created_at_ist: Optional[str] = None
    submitted_at_ist: Optional[str] = None
    first_fill_at_ist: Optional[str] = None
    last_fill_at_ist: Optional[str] = None
    completed_at_ist: Optional[str] = None
    cancelled_at_ist: Optional[str] = None
    simulated_latency_ms: Optional[float] = None
    total_transaction_cost: float = 0.0
    total_slippage_cost: float = 0.0
    fills: List[NormalizedFillRecord] = Field(default_factory=list)
    provenance: EvidenceSourceType = EvidenceSourceType.OBSERVED_PAPER_EXECUTION
    quality_status: ExecutionDataQualityStatus = ExecutionDataQualityStatus.VALID
    quality_issues: List[str] = Field(default_factory=list)


class ExecutionDataQualityReport(BaseModel):
    audit_id: str
    source_scope: str
    total_orders_inspected: int = 0
    total_fills_inspected: int = 0
    observed_paper_orders_count: int = 0
    simulated_backtest_orders_count: int = 0
    valid_count: int = 0
    valid_with_limitations_count: int = 0
    incomplete_count: int = 0
    invalid_count: int = 0
    duplicate_fills_detected: int = 0
    quantity_mismatches_detected: int = 0
    invalid_transitions_detected: int = 0
    missing_reference_count: int = 0
    missing_l1_l2_microstructure: bool = True
    notes: List[str] = Field(default_factory=list)
    created_at_utc: str = ""


class CostDecompositionItem(BaseModel):
    order_id: str
    symbol: str
    side: str
    strategy_id: str
    notional_inr: float
    brokerage_inr: float = 0.0
    statutory_charges_inr: float = 0.0  # STT + Exchange + SEBI + Stamp + GST
    slippage_cost_inr: float = 0.0
    spread_cost_inr: Optional[float] = None
    market_impact_estimate_inr: float = 0.0
    unfilled_opportunity_cost_inr: Optional[float] = None
    total_execution_cost_inr: float = 0.0
    total_cost_bps: float = 0.0
    cost_accounting_status: str = "RECONSTRUCTED_FROM_SOURCE"  # ALREADY_IN_NET_PNL, RECONSTRUCTED_FROM_SOURCE, ESTIMATED_SEPARATELY
    provenance: EvidenceSourceType = EvidenceSourceType.SIMULATED


class ImplementationShortfallResult(BaseModel):
    order_id: str
    symbol: str
    side: str
    benchmark_type: CostBenchmarkType
    benchmark_price: Optional[float] = None
    execution_price: Optional[float] = None
    requested_quantity: int
    filled_quantity: int
    is_bps: Optional[float] = None       # Adverse positive cost!
    monetary_shortfall_inr: Optional[float] = None
    unfilled_opportunity_cost_inr: Optional[float] = None
    provenance: EvidenceSourceType = EvidenceSourceType.EOD_ESTIMATE
    warnings: List[str] = Field(default_factory=list)


class TransactionCostAnalysisReport(BaseModel):
    analysis_id: str
    total_orders_analyzed: int = 0
    total_notional_inr: float = 0.0
    gross_pnl_inr: Optional[float] = None
    total_brokerage_inr: float = 0.0
    total_statutory_charges_inr: float = 0.0
    total_slippage_inr: float = 0.0
    total_market_impact_estimate_inr: float = 0.0
    total_execution_cost_inr: float = 0.0
    mean_cost_bps: Optional[float] = None
    net_pnl_after_costs_inr: Optional[float] = None
    spread_provenance: EvidenceSourceType = EvidenceSourceType.UNAVAILABLE
    shortfall_samples: List[ImplementationShortfallResult] = Field(default_factory=list)
    by_strategy: Dict[str, Dict[str, float]] = Field(default_factory=dict)
    notes: List[str] = Field(default_factory=list)
    created_at_utc: str = ""


class SlippageSummaryGroup(BaseModel):
    group_key: str
    count: int
    mean_bps: Optional[float] = None
    median_bps: Optional[float] = None
    p75_bps: Optional[float] = None
    p95_bps: Optional[float] = None
    adverse_pct: float = 0.0
    favorable_pct: float = 0.0
    total_slippage_inr: float = 0.0
    provenance: EvidenceSourceType = EvidenceSourceType.SIMULATED


class SlippageAnalysisReport(BaseModel):
    analysis_id: str
    sample_count: int = 0
    configured_baseline_bps: float = 5.0
    observed_paper_mean_bps: Optional[float] = None
    simulated_mean_bps: Optional[float] = None
    eod_model_mean_bps: Optional[float] = None
    by_symbol: List[SlippageSummaryGroup] = Field(default_factory=list)
    by_order_type: List[SlippageSummaryGroup] = Field(default_factory=list)
    by_strategy: List[SlippageSummaryGroup] = Field(default_factory=list)
    notes: List[str] = Field(default_factory=list)
    created_at_utc: str = ""


class SymbolLiquidityMetrics(BaseModel):
    symbol: str
    as_of_date: str
    observations_used: int = 0
    last_close: Optional[float] = None
    adv_shares: Optional[float] = None
    median_daily_volume: Optional[float] = None
    adv_value_inr: Optional[float] = None
    median_daily_value_inr: Optional[float] = None
    volume_volatility_cv: Optional[float] = None
    annualized_price_vol_pct: Optional[float] = None
    liquidity_tier: LiquidityTier = LiquidityTier.INSUFFICIENT_DATA
    max_1d_capacity_inr_at_cap: Optional[float] = None
    max_5d_capacity_inr_at_cap: Optional[float] = None
    participation_scenarios: Dict[str, Dict[str, float]] = Field(default_factory=dict)
    provenance: EvidenceSourceType = EvidenceSourceType.EOD_ESTIMATE
    warnings: List[str] = Field(default_factory=list)


class LiquidityAnalysisReport(BaseModel):
    analysis_id: str
    as_of_date: str
    lookback_sessions: int
    safe_participation_cap_pct: float
    symbols_evaluated: int = 0
    tier_counts: Dict[str, int] = Field(default_factory=dict)
    items: List[SymbolLiquidityMetrics] = Field(default_factory=list)
    warnings: List[str] = Field(default_factory=list)
    created_at_utc: str = ""


class FillQualityReport(BaseModel):
    analysis_id: str
    total_orders: int = 0
    filled_orders: int = 0
    partially_filled_orders: int = 0
    unfilled_orders: int = 0
    cancelled_orders: int = 0
    rejected_orders: int = 0
    expired_orders: int = 0
    mean_fill_ratio: Optional[float] = None
    partial_fill_frequency_pct: Optional[float] = None
    cancellation_rate_pct: Optional[float] = None
    rejection_rate_pct: Optional[float] = None
    expiration_rate_pct: Optional[float] = None
    mean_fills_per_order: Optional[float] = None
    completion_rate_pct: Optional[float] = None
    mean_simulated_latency_ms: Optional[float] = None
    real_exchange_latency_status: EvidenceSourceType = EvidenceSourceType.UNAVAILABLE
    ps06_reused_metrics: Dict[str, Any] = Field(default_factory=dict)
    provenance: EvidenceSourceType = EvidenceSourceType.SIMULATED
    notes: List[str] = Field(default_factory=list)
    created_at_utc: str = ""


class MarketImpactEstimate(BaseModel):
    symbol: str
    order_quantity: int
    order_value_inr: float
    adv_shares: Optional[float] = None
    daily_volatility_pct: Optional[float] = None
    participation_rate_pct: Optional[float] = None
    model_type: ImpactModelType
    estimated_impact_bps: Optional[float] = None
    estimated_impact_cost_inr: Optional[float] = None
    calibration_eligible: bool = False
    calibration_sample_size: int = 0
    provenance: EvidenceSourceType = EvidenceSourceType.MODEL_ESTIMATE
    assumptions: List[str] = Field(default_factory=list)


class MarketImpactReport(BaseModel):
    report_id: str
    as_of_date: str
    calibration_eligible: bool = False
    observed_calibration_samples: int = 0
    min_calibration_required: int = 30
    estimates: List[MarketImpactEstimate] = Field(default_factory=list)
    warnings: List[str] = Field(default_factory=list)
    created_at_utc: str = ""


class ExecutionSimulationOutput(BaseModel):
    simulation_id: str
    symbol: str
    side: str
    order_style: ExecutionOrderStyle
    decision_date: str
    requested_quantity: int
    filled_quantity: int
    unfilled_quantity: int
    completion_ratio: float
    reference_price: Optional[float] = None
    simulated_avg_fill_price: Optional[float] = None
    estimated_slippage_bps: float = 0.0
    estimated_slippage_inr: float = 0.0
    estimated_transaction_cost_inr: float = 0.0
    estimated_market_impact_inr: float = 0.0
    estimated_days_to_complete: Optional[float] = None
    policy_id: Optional[str] = None
    rejected_by_policy: bool = False
    rejection_reason: Optional[str] = None
    provenance: EvidenceSourceType = EvidenceSourceType.SIMULATED
    assumptions: List[str] = Field(default_factory=list)
    seed: int = 42


class ExecutionPolicyComparisonRow(BaseModel):
    policy_id: str
    policy_name: str
    policy_type: ExecutionPolicyType
    policy_config_hash: str
    strategy_id: str
    start_date: str
    end_date: str
    total_trades: int = 0
    unexecuted_or_skipped_signals: int = 0
    gross_pnl_inr: float = 0.0
    total_transaction_costs_inr: float = 0.0
    total_slippage_inr: float = 0.0
    estimated_impact_inr: float = 0.0
    total_all_in_cost_inr: float = 0.0
    net_pnl_inr: float = 0.0
    total_return_pct: float = 0.0
    cagr_pct: Optional[float] = None
    sharpe_ratio: Optional[float] = None
    maximum_drawdown_pct: float = 0.0
    profit_factor: Optional[float] = None
    expectancy_inr: float = 0.0
    opportunity_cost_missed_winners_inr: float = 0.0
    avoided_losing_trades_inr: float = 0.0
    net_diff_vs_baseline_inr: float = 0.0
    viability_status: ExecutionViabilityStatus = ExecutionViabilityStatus.INSUFFICIENT_SAMPLE
    notes: List[str] = Field(default_factory=list)


class StrategyExecutionResearchReport(BaseModel):
    experiment_id: str
    strategy_id: str
    start_date: str
    end_date: str
    rows: List[ExecutionPolicyComparisonRow] = Field(default_factory=list)
    cost_stress_summary: List[Dict[str, Any]] = Field(default_factory=list)
    key_findings: List[str] = Field(default_factory=list)
    config_hash: str = ""
    dataset_hash: str = ""
    created_at_utc: str = ""


class ExecutionWalkForwardFold(BaseModel):
    fold_index: int
    train_start: str
    train_end: str
    test_start: str
    test_end: str
    is_holdout: bool = False
    policy_rows: List[ExecutionPolicyComparisonRow] = Field(default_factory=list)


class ExecutionWalkForwardResult(BaseModel):
    experiment_id: str
    strategy_id: str
    start_date: str
    end_date: str
    holdout_start: Optional[str] = None
    holdout_end: Optional[str] = None
    holdout_preserved_untouched: bool = True
    folds: List[ExecutionWalkForwardFold] = Field(default_factory=list)
    holdout_rows: List[ExecutionPolicyComparisonRow] = Field(default_factory=list)
    summary_notes: List[str] = Field(default_factory=list)
    config_hash: str = ""
    created_at_utc: str = ""


class ExecutionRobustnessScenario(BaseModel):
    scenario_name: str
    cost_multiplier: float
    slippage_bps: float
    participation_cap_pct: float
    net_pnl_inr: float
    gross_pnl_inr: float
    total_costs_inr: float
    total_slippage_inr: float
    sharpe_ratio: Optional[float] = None
    maximum_drawdown_pct: float = 0.0
    viability_status: ExecutionViabilityStatus
    provenance: EvidenceSourceType = EvidenceSourceType.SIMULATED


class ExecutionRobustnessResult(BaseModel):
    experiment_id: str
    strategy_id: str
    start_date: str
    end_date: str
    scenarios: List[ExecutionRobustnessScenario] = Field(default_factory=list)
    conclusions: List[str] = Field(default_factory=list)
    created_at_utc: str = ""


class PortfolioCapacityPosition(BaseModel):
    symbol: str
    target_shares: int
    allocated_capital_inr: float
    adv_shares: Optional[float] = None
    adv_value_inr: Optional[float] = None
    participation_pct: Optional[float] = None
    estimated_days_to_complete: Optional[float] = None
    estimated_tx_cost_inr: float = 0.0
    estimated_slippage_inr: float = 0.0
    estimated_impact_inr: float = 0.0
    total_all_in_cost_inr: float = 0.0
    is_bottleneck: bool = False
    recommended_max_1d_shares: Optional[int] = None


class PortfolioCapacityReport(BaseModel):
    analysis_id: str
    ps09_allocation_run_id: str
    decision_date: str
    portfolio_capital_inr: float
    invested_capital_inr: float
    estimated_tx_cost_inr: float
    estimated_slippage_inr: float
    estimated_impact_inr: float
    total_all_in_cost_inr: float
    total_cost_bps_of_invested: float
    max_days_to_liquidate: Optional[float] = None
    bottleneck_symbols: List[str] = Field(default_factory=list)
    portfolio_capacity_5pct_adv_inr: Optional[float] = None
    positions: List[PortfolioCapacityPosition] = Field(default_factory=list)
    ps09_allocations_mutated: bool = False
    provenance: EvidenceSourceType = EvidenceSourceType.EOD_ESTIMATE
    notes: List[str] = Field(default_factory=list)
    created_at_utc: str = ""

