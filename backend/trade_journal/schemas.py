"""
Pydantic domain schemas for PS-06 Trade Journal & Execution Analytics Engine.
"""

from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field

from backend.trade_journal.enums import (
    AttributionStatus,
    JournalReconciliationStatus,
    TradeEventType,
    TradeLifecycleStatus,
    TradeQualityClassification,
)


class SignalAttribution(BaseModel):
    """Historical snapshot of originating strategy signal, trade plan linkage, and risk approval."""

    attribution_status: AttributionStatus = AttributionStatus.MISSING
    signal_id: Optional[str] = None
    strategy_id: Optional[str] = None
    strategy_name: Optional[str] = None
    strategy_version: Optional[str] = None
    strategy_config_hash: Optional[str] = None
    watchlist_id: Optional[str] = None
    signal_timestamp: Optional[str] = None
    signal_direction: Optional[str] = None
    signal_strength: Optional[float] = None
    market_regime: str = "UNKNOWN"
    scanner_score: Optional[float] = None
    supporting_indicators: Dict[str, Any] = Field(default_factory=dict)
    supporting_conditions: List[str] = Field(default_factory=list)
    reason_codes: List[str] = Field(default_factory=list)
    trade_plan_id: Optional[str] = None
    risk_approval_id: Optional[str] = None
    risk_decision: Optional[str] = None
    risk_amount: Optional[float] = None
    risk_percentage: Optional[float] = None
    notes: List[str] = Field(default_factory=list)


class OriginalTradePlanSnapshot(BaseModel):
    """Immutable snapshot of originally planned parameters captured when trade was initiated."""

    planning_timestamp: Optional[str] = None
    planned_entry: Optional[float] = None
    planned_stop: Optional[float] = None
    planned_target: Optional[float] = None
    planned_quantity: Optional[int] = None
    planned_position_value: Optional[float] = None
    planned_risk_per_share: Optional[float] = None
    planned_max_risk: Optional[float] = None
    planned_reward: Optional[float] = None
    planned_rr_ratio: Optional[float] = None
    holding_period_estimate: Optional[str] = None
    trade_rationale: Optional[str] = None
    invalidation_conditions: List[str] = Field(default_factory=list)


class TradeLifecycleEvent(BaseModel):
    """Append-only source-traceable trade lifecycle event."""

    event_id: str
    dedupe_key: str
    trade_id: str
    account_id: str
    event_type: TradeEventType
    event_timestamp: str
    recorded_timestamp: str
    source_system: str
    source_record_id: str
    symbol: str
    quantity: Optional[int] = None
    price: Optional[float] = None
    status: Optional[str] = None
    metadata: Dict[str, Any] = Field(default_factory=dict)


class ItemizedCosts(BaseModel):
    brokerage: float = 0.0
    stt: float = 0.0
    exchange_txn_charge: float = 0.0
    sebi_charge: float = 0.0
    gst: float = 0.0
    stamp_duty: float = 0.0
    total_transaction_cost: float = 0.0
    is_estimated: bool = False


class OrderExecutionSummary(BaseModel):
    """Execution telemetry and slippage breakdown for one PS-03 order."""

    order_id: str
    client_order_id: str
    side: str
    order_type: str
    order_status: str
    requested_quantity: int
    filled_quantity: int
    remaining_quantity: int
    limit_price: Optional[float] = None
    trigger_price: Optional[float] = None
    average_fill_price: Optional[float] = None
    reference_price: Optional[float] = None
    reference_type: str = "UNAVAILABLE"  # PLANNED_ENTRY, ORDER_REFERENCE, PS04_OBSERVATION, FILL_REFERENCE, UNAVAILABLE
    reference_timestamp: Optional[str] = None
    reference_valid: bool = False
    slippage_per_share: Optional[float] = None
    slippage_amount: Optional[float] = None
    slippage_bps: Optional[float] = None
    is_price_improvement: bool = False
    costs: ItemizedCosts = Field(default_factory=ItemizedCosts)
    submitted_at: Optional[str] = None
    first_fill_at: Optional[str] = None
    completed_at: Optional[str] = None
    fill_duration_seconds: Optional[float] = None
    fills_count: int = 0
    rejection_reason: Optional[str] = None
    cancellation_reason: Optional[str] = None


class TradeExecutionAnalytics(BaseModel):
    """Order & fill execution quality aggregates for one trade episode."""

    trade_id: str
    orders_count: int = 0
    fills_count: int = 0
    partial_fill_orders_count: int = 0
    rejected_orders_count: int = 0
    cancelled_orders_count: int = 0
    expired_orders_count: int = 0
    avg_entry_price: Optional[float] = None
    avg_exit_price: Optional[float] = None
    total_traded_notional: float = 0.0
    avg_entry_slippage_bps: Optional[float] = None
    avg_exit_slippage_bps: Optional[float] = None
    total_slippage_cost: float = 0.0
    slippage_valid: bool = False
    avg_fill_duration_seconds: Optional[float] = None
    order_completion_rate_pct: Optional[float] = None
    total_costs: ItemizedCosts = Field(default_factory=ItemizedCosts)
    orders: List[OrderExecutionSummary] = Field(default_factory=list)


class TradePnLSummary(BaseModel):
    """Trade-level P&L breakdown aligned to PS-03 ledger & weighted-avg cost."""

    gross_realized_pnl: float = 0.0
    net_realized_pnl: float = 0.0
    unrealized_pnl: Optional[float] = None
    total_pnl: Optional[float] = None
    entry_costs: float = 0.0
    exit_costs: float = 0.0
    total_costs: float = 0.0
    total_slippage_cost: float = 0.0
    entry_notional: float = 0.0
    return_on_invested_capital_pct: Optional[float] = None
    open_mark_price: Optional[float] = None
    open_mark_timestamp: Optional[str] = None
    open_mark_is_stale: bool = False


class TradeRiskRewardAnalytics(BaseModel):
    """Planned vs realized risk/reward deviations & immutable R-multiple."""

    initial_planned_risk: Optional[float] = None
    planned_reward: Optional[float] = None
    planned_rr_ratio: Optional[float] = None
    realized_r_multiple: Optional[float] = None
    r_multiple_unavailable_reason: Optional[str] = None
    entry_price_deviation: Optional[float] = None
    entry_price_deviation_pct: Optional[float] = None
    quantity_deviation: Optional[int] = None
    final_stop: Optional[float] = None
    final_target: Optional[float] = None
    stop_modified_count: int = 0
    target_modified_count: int = 0
    classifications: List[str] = Field(default_factory=list)


class TradeQualityReport(BaseModel):
    """Transparent factual process/execution quality report (independent of trade profitability)."""

    trade_id: str
    classification: TradeQualityClassification = TradeQualityClassification.INSUFFICIENT_INFORMATION
    dimensions: Dict[str, str] = Field(default_factory=dict)
    deviations: List[str] = Field(default_factory=list)
    issues: List[str] = Field(default_factory=list)
    notes: List[str] = Field(default_factory=list)


class TradeAnnotation(BaseModel):
    annotation_id: str
    trade_id: str
    account_id: str
    revision: int = 1
    trade_thesis: Optional[str] = None
    entry_rationale: Optional[str] = None
    exit_rationale: Optional[str] = None
    lessons_learned: Optional[str] = None
    review_notes: Optional[str] = None
    tags: List[str] = Field(default_factory=list)
    author: str = "cli_user"
    created_at: str


class TradeAnnotationCreate(BaseModel):
    trade_thesis: Optional[str] = None
    entry_rationale: Optional[str] = None
    exit_rationale: Optional[str] = None
    lessons_learned: Optional[str] = None
    review_notes: Optional[str] = None
    tags: List[str] = Field(default_factory=list)
    author: str = "cli_user"


class TradeJournalEntry(BaseModel):
    """Complete authoritative trade-episode journal record."""

    trade_id: str
    account_id: str
    symbol: str
    instrument_id: Optional[str] = None
    direction: str = "LONG"
    trade_status: TradeLifecycleStatus
    is_executed: bool = False
    has_open_position: bool = False
    sector: str = "UNKNOWN"
    data_quality_status: str = "VALID"

    attribution: SignalAttribution
    original_plan: OriginalTradePlanSnapshot
    execution: TradeExecutionAnalytics
    pnl: TradePnLSummary
    risk_reward: TradeRiskRewardAnalytics
    quality: TradeQualityReport

    total_entered_quantity: int = 0
    closed_quantity: int = 0
    remaining_quantity: int = 0
    entry_timestamp: Optional[str] = None
    exit_timestamp: Optional[str] = None
    holding_duration_seconds: Optional[float] = None
    position_id: Optional[str] = None
    source_order_ids: List[str] = Field(default_factory=list)
    source_fill_ids: List[str] = Field(default_factory=list)
    reconciliation_status: JournalReconciliationStatus = JournalReconciliationStatus.CLEAN
    created_at: str
    updated_at: str

    # PS-13 Automated Retail-Friendly Narrative & Point-in-Time Context (Phase 8)
    agent_session_id: Optional[str] = None
    user_objective: Optional[str] = None
    protective_stop_order_id: Optional[str] = None
    news_events_used: List[Dict[str, Any]] = Field(default_factory=list)
    news_context_summary: str = ""
    entry_rationale: str = ""
    sizing_explanation: str = ""
    stop_loss_explanation: str = ""
    exit_rationale: str = ""
    benchmark_context: str = ""
    retail_plain_explanation: str = ""


class TradeFilter(BaseModel):
    symbol: Optional[str] = None
    strategy_id: Optional[str] = None
    strategy_version: Optional[str] = None
    trade_status: Optional[TradeLifecycleStatus] = None
    direction: Optional[str] = None
    from_date: Optional[str] = None
    to_date: Optional[str] = None
    winning_only: Optional[bool] = None
    losing_only: Optional[bool] = None
    open_only: Optional[bool] = None
    closed_only: Optional[bool] = None
    order_type: Optional[str] = None
    market_regime: Optional[str] = None
    sector: Optional[str] = None
    min_r_multiple: Optional[float] = None
    max_r_multiple: Optional[float] = None
    min_pnl: Optional[float] = None
    max_pnl: Optional[float] = None
    quality_classification: Optional[TradeQualityClassification] = None
    attribution_status: Optional[AttributionStatus] = None
    limit: int = Field(default=100, ge=1, le=1000)
    offset: int = Field(default=0, ge=0)
    sort_desc: bool = True


class OverallPerformanceSummary(BaseModel):
    account_id: str
    total_journal_entries: int = 0
    executed_trades_count: int = 0
    completed_trades_count: int = 0
    open_trades_count: int = 0
    cancelled_rejected_expired_count: int = 0
    incomplete_or_review_count: int = 0
    signal_only_records_count: int = 0

    winning_trades: int = 0
    losing_trades: int = 0
    breakeven_trades: int = 0
    win_rate_pct: Optional[float] = None
    loss_rate_pct: Optional[float] = None
    gross_profit: float = 0.0
    gross_loss: float = 0.0
    net_realized_pnl: float = 0.0
    total_open_unrealized_pnl: Optional[float] = None
    profit_factor: Optional[float] = None
    profit_factor_status: str = "UNAVAILABLE"
    expectancy_inr: Optional[float] = None
    avg_win_inr: Optional[float] = None
    avg_loss_inr: Optional[float] = None
    largest_win_inr: Optional[float] = None
    largest_loss_inr: Optional[float] = None
    avg_return_pct: Optional[float] = None
    median_return_pct: Optional[float] = None
    avg_r_multiple: Optional[float] = None
    median_r_multiple: Optional[float] = None
    total_costs_completed: float = 0.0
    total_costs_all_fills: float = 0.0

    avg_holding_seconds: Optional[float] = None
    median_holding_seconds: Optional[float] = None
    min_holding_seconds: Optional[float] = None
    max_holding_seconds: Optional[float] = None
    max_consecutive_wins: int = 0
    max_consecutive_losses: int = 0
    current_streak_type: str = "NONE"
    current_streak_count: int = 0
    sample_size_warning: Optional[str] = None
    methodology_notes: List[str] = Field(default_factory=list)


class StrategyPerformanceSummary(BaseModel):
    strategy_id: str
    strategy_version: str = "UNKNOWN"
    total_trades: int = 0
    completed_trades: int = 0
    open_trades: int = 0
    win_rate_pct: Optional[float] = None
    avg_net_pnl: Optional[float] = None
    gross_profit: float = 0.0
    gross_loss: float = 0.0
    net_realized_pnl: float = 0.0
    profit_factor: Optional[float] = None
    expectancy_inr: Optional[float] = None
    avg_r_multiple: Optional[float] = None
    median_r_multiple: Optional[float] = None
    avg_holding_seconds: Optional[float] = None
    total_costs: float = 0.0
    avg_slippage_bps: Optional[float] = None
    max_trade_level_drawdown_inr: Optional[float] = None
    sample_size_warning: Optional[str] = None


class ExecutionAnalyticsSummary(BaseModel):
    account_id: str
    orders_analyzed: int = 0
    filled_orders: int = 0
    partial_fill_orders: int = 0
    rejected_orders: int = 0
    cancelled_orders: int = 0
    expired_orders: int = 0
    order_completion_rate_pct: Optional[float] = None
    partial_fill_rate_pct: Optional[float] = None
    rejection_rate_pct: Optional[float] = None
    cancellation_rate_pct: Optional[float] = None
    limit_order_fill_rate_pct: Optional[float] = None
    market_orders_count: int = 0
    avg_adverse_slippage_bps: Optional[float] = None
    median_slippage_bps: Optional[float] = None
    total_slippage_cost: float = 0.0
    total_transaction_costs: float = 0.0
    total_traded_value: float = 0.0
    cost_pct_of_traded_value: Optional[float] = None
    avg_fill_duration_seconds: Optional[float] = None
    valid_slippage_observations: int = 0
    notes: List[str] = Field(default_factory=list)


class BehavioralAnalyticsSummary(BaseModel):
    account_id: str
    trades_evaluated: int = 0
    repeated_stop_modifications_trades: int = 0
    frequent_early_exits_count: int = 0
    risk_exceeded_count: int = 0
    high_cost_impact_trades_count: int = 0
    high_slippage_trades_count: int = 0
    incomplete_plan_trades_count: int = 0
    missing_signal_attribution_count: int = 0
    stale_market_entry_count: int = 0
    cancelled_or_rejected_orders_count: int = 0
    patterns: List[Dict[str, Any]] = Field(default_factory=list)


class JournalReconciliationReport(BaseModel):
    check_id: str
    account_id: str
    checked_at: str
    status: JournalReconciliationStatus
    journal_entries_count: int = 0
    source_orders_count: int = 0
    source_fills_count: int = 0
    journal_filled_qty_total: int = 0
    source_filled_qty_total: int = 0
    journal_net_realized_pnl_total: float = 0.0
    ps03_account_realized_pnl: float = 0.0
    pnl_diff_inr: float = 0.0
    discrepancies: List[Dict[str, Any]] = Field(default_factory=list)
    read_only_confirmed: bool = True
    summary: str = ""


class JournalSyncResult(BaseModel):
    sync_id: str
    account_id: str
    synced_at: str
    config_hash: str
    trades_discovered: int = 0
    executed_trades_count: int = 0
    completed_trades_count: int = 0
    open_trades_count: int = 0
    signal_only_candidates_count: int = 0
    events_ingested_new: int = 0
    events_total_for_account: int = 0
    reconciliation_status: JournalReconciliationStatus = JournalReconciliationStatus.CLEAN
    notes: List[str] = Field(default_factory=list)

