"""
Core BacktestRun, Event, DataQuality, and Master Result Schemas for PS-02 Backtesting Engine.
"""

from enum import Enum
from typing import List, Dict, Optional, Any
from pydantic import BaseModel, Field

from backend.backtesting.backtest_config import BacktestConfig
from backend.backtesting.schemas.execution_schema import (
    SimulatedOrder,
    SimulatedFill,
    ExecutionStatsSummary,
)
from backend.backtesting.schemas.portfolio_schema import (
    SimulatedPosition,
    BacktestTrade,
    PortfolioSnapshot,
)
from backend.backtesting.schemas.performance_schema import (
    PerformanceMetrics,
    BenchmarkComparison,
    MonthlyPerformance,
    GroupBreakdown,
    ReliabilityReport,
)


class BacktestStatus(str, Enum):
    PENDING = "PENDING"
    RUNNING = "RUNNING"
    COMPLETED = "COMPLETED"
    COMPLETED_WITH_WARNINGS = "COMPLETED_WITH_WARNINGS"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"


class EventType(str, Enum):
    """Deterministic simulation event sequence."""
    SESSION_START = "SESSION_START"
    MARKET_DATA_AVAILABLE = "MARKET_DATA_AVAILABLE"
    CORPORATE_ACTION = "CORPORATE_ACTION"
    ORDER_EXPIRY_CHECK = "ORDER_EXPIRY_CHECK"
    NEXT_SESSION_ENTRY_FILL = "NEXT_SESSION_ENTRY_FILL"
    POSITION_STOP_CHECK = "POSITION_STOP_CHECK"
    POSITION_TARGET_CHECK = "POSITION_TARGET_CHECK"
    HOLDING_PERIOD_CHECK = "HOLDING_PERIOD_CHECK"
    POSITION_VALUATION = "POSITION_VALUATION"
    PORTFOLIO_SNAPSHOT = "PORTFOLIO_SNAPSHOT"
    STRATEGY_EVALUATION = "STRATEGY_EVALUATION"
    RISK_APPROVAL = "RISK_APPROVAL"
    ORDER_SUBMITTED = "ORDER_SUBMITTED"
    SESSION_END = "SESSION_END"


EVENT_PRIORITY_ORDER: Dict[EventType, int] = {
    EventType.SESSION_START: 10,
    EventType.MARKET_DATA_AVAILABLE: 20,
    EventType.CORPORATE_ACTION: 30,
    EventType.NEXT_SESSION_ENTRY_FILL: 40,
    EventType.POSITION_STOP_CHECK: 50,
    EventType.POSITION_TARGET_CHECK: 60,
    EventType.HOLDING_PERIOD_CHECK: 70,
    EventType.ORDER_EXPIRY_CHECK: 75,
    EventType.POSITION_VALUATION: 80,
    EventType.PORTFOLIO_SNAPSHOT: 90,
    EventType.STRATEGY_EVALUATION: 100,
    EventType.RISK_APPROVAL: 110,
    EventType.ORDER_SUBMITTED: 120,
    EventType.SESSION_END: 130,
}


class BacktestEvent(BaseModel):
    """Deterministic timestamped simulation event."""
    sequence_id: int
    event_date: str
    event_type: EventType
    priority: int
    symbol: Optional[str] = None
    payload: Dict[str, Any] = Field(default_factory=dict)


class BacktestDataQualityIssue(BaseModel):
    """Audit log entry for missing/stale/invalid historical observations."""
    date: str
    symbol: str
    issue_type: str
    severity: str  # WARNING, ERROR
    details: str


class WalkForwardWindow(BaseModel):
    """Contract for Out-Of-Sample / Walk-Forward window boundaries."""
    window_id: str
    train_start: str
    train_end: str
    validation_start: str
    validation_end: str
    test_start: str
    test_end: str
    test_backtest_id: Optional[str] = None
    test_metrics: Optional[PerformanceMetrics] = None


class BacktestRun(BaseModel):
    """Top-level metadata summary for a completed or running backtest."""
    backtest_id: str
    backtest_name: str
    status: BacktestStatus
    universe: str
    historical_universe_methodology: str
    is_survivorship_bias_free: bool = False
    start_date: str
    end_date: str
    initial_capital: float
    final_equity: float
    total_return: float
    annualized_return: Optional[float] = None
    maximum_drawdown: float
    sharpe_ratio: Optional[float] = None
    sortino_ratio: Optional[float] = None
    win_rate: float
    profit_factor: Optional[float] = None
    total_trades: int
    benchmark_return: Optional[float] = None
    created_at: str
    completed_at: Optional[str] = None
    configuration_hash: str
    data_version: str = "1.0"
    execution_duration_sec: float = 0.0


class BacktestResult(BaseModel):
    """Complete self-contained backtest output bundle."""
    run: BacktestRun
    config: BacktestConfig
    metrics: PerformanceMetrics
    benchmark_comparison: BenchmarkComparison
    execution_stats: ExecutionStatsSummary
    reliability: ReliabilityReport
    risk_summary: Dict[str, Any] = Field(default_factory=dict)
    monthly_performance: List[MonthlyPerformance] = Field(default_factory=list)
    strategy_breakdowns: List[GroupBreakdown] = Field(default_factory=list)
    regime_breakdowns: List[GroupBreakdown] = Field(default_factory=list)
    symbol_breakdowns: List[GroupBreakdown] = Field(default_factory=list)
    exit_reason_breakdowns: List[GroupBreakdown] = Field(default_factory=list)
    orders: List[SimulatedOrder] = Field(default_factory=list)
    fills: List[SimulatedFill] = Field(default_factory=list)
    trades: List[BacktestTrade] = Field(default_factory=list)
    open_positions_at_end: List[SimulatedPosition] = Field(default_factory=list)
    snapshots: List[PortfolioSnapshot] = Field(default_factory=list)
    data_quality_issues: List[BacktestDataQualityIssue] = Field(default_factory=list)
    warnings: List[str] = Field(default_factory=list)
    limitations: List[str] = Field(default_factory=list)

