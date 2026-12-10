"""
Pydantic domain schemas and enumerations for PS-05 Portfolio Monitoring Engine.
Explicitly represents valuation completeness, staleness, read-only reconciliation,
risk limit utilization, exposure breakdowns, drawdowns, snapshots, and alerts.
"""

from enum import Enum
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field


class ValuationStatus(str, Enum):
    COMPLETE_FRESH = "COMPLETE_FRESH"
    DELAYED = "DELAYED"
    PARTIALLY_STALE = "PARTIALLY_STALE"
    STALE = "STALE"
    MARKET_CLOSED = "MARKET_CLOSED"
    UNAVAILABLE = "UNAVAILABLE"
    EMPTY_PORTFOLIO = "EMPTY_PORTFOLIO"


class PositionMonitorStatus(str, Enum):
    OPEN_VALID = "OPEN_VALID"
    OPEN_DELAYED = "OPEN_DELAYED"
    OPEN_STALE = "OPEN_STALE"
    PRICE_MISSING = "PRICE_MISSING"
    PRICE_INVALID = "PRICE_INVALID"
    MARKET_CLOSED_MARK = "MARKET_CLOSED_MARK"


class RiskLevel(str, Enum):
    NORMAL = "NORMAL"
    ELEVATED = "ELEVATED"
    WARNING = "WARNING"
    CRITICAL = "CRITICAL"
    UNKNOWN = "UNKNOWN"


class AlertCategory(str, Enum):
    PNL = "PNL"
    EXPOSURE = "EXPOSURE"
    DRAWDOWN = "DRAWDOWN"
    RISK = "RISK"
    DATA = "DATA"
    RECONCILIATION = "RECONCILIATION"
    SYSTEM = "SYSTEM"


class AlertSeverity(str, Enum):
    INFO = "INFO"
    WARNING = "WARNING"
    CRITICAL = "CRITICAL"


class AlertStatus(str, Enum):
    ACTIVE = "ACTIVE"
    ACKNOWLEDGED = "ACKNOWLEDGED"
    RESOLVED = "RESOLVED"


class ReconciliationStatus(str, Enum):
    CLEAN = "CLEAN"
    WARNING = "WARNING"
    MISMATCH = "MISMATCH"
    FAILED = "FAILED"
    UNAVAILABLE = "UNAVAILABLE"


class SnapshotType(str, Enum):
    MONITORING_CYCLE = "MONITORING_CYCLE"
    MANUAL = "MANUAL"
    SCHEDULED = "SCHEDULED"


class MarketMark(BaseModel):
    """Latest market observation obtained from PS-04 for one symbol."""

    symbol: str
    price: Optional[float] = None
    previous_close: Optional[float] = None
    event_timestamp: Optional[str] = None
    received_timestamp: Optional[str] = None
    provider: str = "UNAVAILABLE"
    data_mode: str = "UNKNOWN"
    quality_status: str = "MISSING"
    freshness_seconds: Optional[float] = None
    freshness_category: str = "MISSING"
    is_fresh: bool = False
    is_delayed: bool = False
    is_stale: bool = False
    is_valid: bool = False
    issue_reason: Optional[str] = None


class MonitoredPosition(BaseModel):
    """Read-only monitored view of one open PS-03 paper position with explicit valuation state."""

    position_id: str
    account_id: str
    symbol: str
    net_quantity: int
    reserved_sell_quantity: int = 0
    unreserved_quantity: int = 0
    average_entry_price: float
    cost_basis: float
    current_price: Optional[float] = None
    previous_close: Optional[float] = None
    market_value: Optional[float] = None
    unrealized_pnl: Optional[float] = None
    unrealized_pnl_pct: Optional[float] = None
    intraday_pnl: Optional[float] = None
    realized_pnl: float = 0.0
    entry_costs_paid: float = 0.0
    exit_costs_paid: float = 0.0
    slippage_paid: float = 0.0
    allocation_pct_of_equity: Optional[float] = None
    allocation_pct_of_invested: Optional[float] = None
    sector: str = "UNKNOWN"
    strategy_id: str = "UNKNOWN"
    entry_timestamp: Optional[str] = None
    holding_duration_seconds: Optional[float] = None
    stop_loss: Optional[float] = None
    target_price: Optional[float] = None
    distance_to_stop_pct: Optional[float] = None
    status: PositionMonitorStatus
    price_timestamp: Optional[str] = None
    price_source: Optional[str] = None
    freshness_seconds: Optional[float] = None
    freshness_category: str = "MISSING"
    data_mode: str = "UNKNOWN"
    is_stale: bool = False
    is_delayed: bool = False
    is_missing_price: bool = False
    valuation_note: Optional[str] = None


class PortfolioStateView(BaseModel):
    """Normalized read-only account state observed directly from PS-03."""

    account_id: str
    account_name: str
    account_type: str
    account_status: str
    execution_mode: str
    initial_capital: float
    current_cash: float
    available_cash: float
    reserved_cash: float
    deployed_capital: float
    ps03_realized_pnl: float
    ps03_unrealized_pnl: float
    ps03_total_equity: float
    buying_power: float
    kill_switch_state: str
    kill_switch_reason: Optional[str] = None
    open_positions_count: int
    open_orders_count: int
    open_buy_orders_count: int
    open_sell_orders_count: int
    reserved_sell_quantity_total: int
    total_fills_count: int
    total_transactions_count: int
    observed_at: str


class PortfolioValuationSummary(BaseModel):
    """Portfolio valuation result strictly anchored to PS-04 market data and freshness."""

    account_id: str
    valuation_status: ValuationStatus
    valuation_complete: bool
    is_provisional: bool
    is_market_closed: bool
    cash_balance: float
    available_cash: float
    reserved_cash: float
    invested_cost_basis: float
    known_market_value: float
    total_market_value: Optional[float] = None
    total_equity: Optional[float] = None
    unpriced_positions_count: int = 0
    stale_positions_count: int = 0
    delayed_positions_count: int = 0
    fresh_positions_count: int = 0
    total_positions_count: int = 0
    feed_data_mode: str = "UNKNOWN"
    session_phase: str = "UNKNOWN"
    status_notes: List[str] = Field(default_factory=list)
    as_of: str


class PnLSummary(BaseModel):
    """Realized, unrealized, and total P&L accounting summary aligned to PS-03 invariants."""

    account_id: str
    initial_capital: float
    realized_pnl: float
    unrealized_pnl: Optional[float] = None
    total_pnl: Optional[float] = None
    net_return_pct: Optional[float] = None
    total_fees_and_slippage_paid: float = 0.0
    day_pnl: Optional[float] = None
    day_pnl_pct: Optional[float] = None
    day_pnl_basis: str = "UNAVAILABLE"
    accounting_invariant_ok: bool = True
    accounting_invariant_diff_inr: Optional[float] = None
    invariant_note: Optional[str] = None
    is_provisional: bool = False


class StockExposure(BaseModel):
    symbol: str
    sector: str
    strategy_id: str
    quantity: int
    cost_basis: float
    market_value: Optional[float] = None
    pct_of_invested_cost: float = 0.0
    pct_of_equity: Optional[float] = None
    is_unpriced: bool = False


class SectorExposure(BaseModel):
    sector: str
    positions_count: int
    symbols: List[str] = Field(default_factory=list)
    cost_basis: float
    market_value: Optional[float] = None
    pct_of_equity: Optional[float] = None
    pct_of_invested_cost: float = 0.0


class StrategyExposure(BaseModel):
    strategy_id: str
    positions_count: int
    symbols: List[str] = Field(default_factory=list)
    cost_basis: float
    market_value: Optional[float] = None
    pct_of_equity: Optional[float] = None
    pct_of_invested_cost: float = 0.0


class CashExposure(BaseModel):
    total_cash: float
    available_cash: float
    reserved_cash: float
    invested_cost_basis: float
    known_market_value: float
    cash_pct_of_equity: Optional[float] = None
    invested_pct_of_equity: Optional[float] = None


class ExposureSummary(BaseModel):
    account_id: str
    valuation_complete: bool
    basis_equity: Optional[float] = None
    stocks: List[StockExposure] = Field(default_factory=list)
    sectors: List[SectorExposure] = Field(default_factory=list)
    strategies: List[StrategyExposure] = Field(default_factory=list)
    cash_exposure: CashExposure


class ConcentrationReport(BaseModel):
    account_id: str
    is_available: bool = True
    hhi_invested: Optional[float] = Field(default=None, description="HHI (0-10000 scale) on invested equity positions.")
    hhi_total_portfolio: Optional[float] = Field(default=None, description="HHI including cash allocation.")
    largest_position_symbol: Optional[str] = None
    largest_position_pct: Optional[float] = None
    largest_sector: Optional[str] = None
    largest_sector_pct: Optional[float] = None
    largest_strategy: Optional[str] = None
    largest_strategy_pct: Optional[float] = None
    cash_pct: Optional[float] = None
    risk_level: RiskLevel = RiskLevel.NORMAL
    warnings: List[str] = Field(default_factory=list)
    breaches: List[str] = Field(default_factory=list)


class DrawdownStatus(BaseModel):
    account_id: str
    running_peak_equity: Optional[float] = None
    peak_timestamp: Optional[str] = None
    current_equity: Optional[float] = None
    current_drawdown_inr: Optional[float] = None
    current_drawdown_pct: Optional[float] = None
    max_drawdown_inr: Optional[float] = None
    max_drawdown_pct: Optional[float] = None
    recovery_needed_pct: Optional[float] = None
    time_under_water_seconds: Optional[float] = None
    snapshots_evaluated: int = 0
    risk_level: RiskLevel = RiskLevel.UNKNOWN
    status_note: str = ""


class RiskLimitUtilization(BaseModel):
    limit_name: str
    current_value: Optional[float] = None
    limit_value: Optional[float] = None
    utilization_pct: Optional[float] = None
    unit: str = "%"
    status: RiskLevel = RiskLevel.NORMAL
    detail: Optional[str] = None


class RiskUtilizationReport(BaseModel):
    account_id: str
    risk_profile: str
    overall_risk_level: RiskLevel
    kill_switch_state: str
    kill_switch_reason: Optional[str] = None
    limits: List[RiskLimitUtilization] = Field(default_factory=list)
    warnings: List[str] = Field(default_factory=list)
    breaches: List[str] = Field(default_factory=list)
    unknown_limits: List[str] = Field(default_factory=list)


class PortfolioSnapshotModel(BaseModel):
    snapshot_id: str
    dedupe_key: Optional[str] = None
    account_id: str
    snapshot_timestamp: str
    snapshot_type: SnapshotType
    initial_capital: float
    cash_balance: float
    available_cash: float
    reserved_cash: float
    invested_cost_basis: float
    market_value: Optional[float] = None
    total_equity: Optional[float] = None
    realized_pnl: float
    unrealized_pnl: Optional[float] = None
    total_pnl: Optional[float] = None
    net_return_pct: Optional[float] = None
    open_positions_count: int = 0
    valuation_status: ValuationStatus
    stale_positions_count: int = 0
    missing_positions_count: int = 0
    feed_data_mode: str = "UNKNOWN"
    reconciliation_status: ReconciliationStatus = ReconciliationStatus.CLEAN
    running_peak_equity: Optional[float] = None
    drawdown_inr: Optional[float] = None
    drawdown_pct: Optional[float] = None
    config_hash: str
    created_at: str
    details: Dict[str, Any] = Field(default_factory=dict)


class PortfolioAlertModel(BaseModel):
    alert_id: str
    account_id: str
    category: AlertCategory
    alert_type: str
    severity: AlertSeverity
    status: AlertStatus = AlertStatus.ACTIVE
    deduplication_key: str
    symbol: Optional[str] = None
    metric_name: Optional[str] = None
    metric_value: Optional[float] = None
    threshold_value: Optional[float] = None
    message: str
    details: Dict[str, Any] = Field(default_factory=dict)
    first_triggered_at: str
    last_seen_at: str
    cooldown_until: Optional[str] = None
    acknowledged_at: Optional[str] = None
    acknowledged_by: Optional[str] = None
    resolved_at: Optional[str] = None
    occurrence_count: int = 1


class ReconciliationCheckResult(BaseModel):
    check_id: str
    account_id: str
    checked_at: str
    status: ReconciliationStatus
    ps03_reconciliation_status: str = "CLEAN"
    ps03_critical_count: int = 0
    ps03_warning_count: int = 0
    accounting_invariant_ok: bool = True
    accounting_invariant_diff_inr: Optional[float] = None
    position_cost_invariant_ok: bool = True
    valuation_invariant_ok: bool = True
    discrepancies: List[Dict[str, Any]] = Field(default_factory=list)
    read_only_confirmed: bool = True
    summary: str = ""


class PortfolioMonitoringResult(BaseModel):
    account_id: str
    account_name: str
    monitored_at: str
    config_hash: str
    state: PortfolioStateView
    positions: List[MonitoredPosition]
    valuation: PortfolioValuationSummary
    pnl: PnLSummary
    exposure: ExposureSummary
    concentration: ConcentrationReport
    drawdown: DrawdownStatus
    risk_utilization: RiskUtilizationReport
    reconciliation: ReconciliationCheckResult
    snapshot: Optional[PortfolioSnapshotModel] = None
    active_alerts: List[PortfolioAlertModel] = Field(default_factory=list)
    newly_triggered_alerts: List[PortfolioAlertModel] = Field(default_factory=list)
    resolved_alerts_count: int = 0
    analytics_summary: Dict[str, Any] = Field(default_factory=dict)

