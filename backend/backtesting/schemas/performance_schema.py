"""
Performance Analytics & Reliability Schemas for PS-02 Backtesting Engine.
Defines unambiguous metric contracts distinguishing unavailable (None) from zero.
"""

from typing import List, Dict, Optional, Any
from pydantic import BaseModel, Field


class PerformanceMetrics(BaseModel):
    """Comprehensive quantitative performance summary."""
    # Capital & Returns
    initial_capital: float
    final_equity: float
    gross_pnl: float
    net_pnl: float
    total_return_pct: float
    cagr_pct: Optional[float] = None
    elapsed_days: int = 0
    trading_sessions: int = 0

    # Drawdown
    maximum_drawdown_pct: float = 0.0
    average_drawdown_pct: float = 0.0
    max_drawdown_duration_days: int = 0
    longest_underwater_days: int = 0

    # Risk-Adjusted Ratios (None when undefined e.g. zero variance / insufficient obs)
    sharpe_ratio: Optional[float] = None
    sortino_ratio: Optional[float] = None
    calmar_ratio: Optional[float] = None

    # Trade Statistics
    total_trades: int = 0
    winning_trades: int = 0
    losing_trades: int = 0
    breakeven_trades: int = 0
    win_rate_pct: float = 0.0
    average_win: float = 0.0
    average_loss: float = 0.0
    largest_win: float = 0.0
    largest_loss: float = 0.0
    profit_factor: Optional[float] = None  # None if zero gross loss (avoid misleading Infinity)
    expectancy: float = 0.0
    average_realized_r_multiple: Optional[float] = None
    max_consecutive_wins: int = 0
    max_consecutive_losses: int = 0
    average_holding_period: float = 0.0
    median_holding_period: float = 0.0

    # Portfolio Utilization & Costs
    average_exposure_pct: float = 0.0
    maximum_exposure_pct: float = 0.0
    average_open_positions: float = 0.0
    max_simultaneous_positions: int = 0
    turnover_ratio: float = 0.0
    total_transaction_costs: float = 0.0
    total_slippage_cost: float = 0.0
    costs_pct_of_gross_profit: Optional[float] = None
    return_on_deployed_capital_pct: Optional[float] = None


class BuyAndHoldComparison(BaseModel):
    """Equal-capital whole-share Buy-and-Hold simulation over the identical universe, window & cost schedule."""
    methodology: str = "EQUAL_WEIGHT_WHOLE_SHARE_COST_MATCHED_BUY_AND_HOLD"
    universe_or_symbols: str
    symbols_evaluated: int = 0
    symbols_purchased: int = 0
    start_date: str
    end_date: str
    initial_capital: float
    final_equity: float
    unallocated_cash: float = 0.0
    total_return_pct: float
    cagr_pct: Optional[float] = None
    max_drawdown_pct: float = 0.0
    excess_return_vs_bh_pct: float = 0.0
    total_transaction_costs: float = 0.0
    total_slippage_cost: float = 0.0
    data_coverage_pct: float = 0.0
    matched_sessions: int = 0
    cost_model: str = "NSE_CASH_DELIVERY_EST"
    corporate_action_note: str = ""


class BenchmarkComparison(BaseModel):
    """Benchmark comparison using date-aligned benchmark closes & optional same-universe Buy-and-Hold."""
    benchmark_symbol: str
    benchmark_convention: str = "PRICE_RETURN_ONLY (Yahoo ^NSEI spot index)"
    benchmark_total_return_pct: Optional[float] = None
    benchmark_cagr_pct: Optional[float] = None
    benchmark_max_drawdown_pct: Optional[float] = None
    excess_return_pct: Optional[float] = None
    tracking_error_pct: Optional[float] = None
    information_ratio: Optional[float] = None
    matched_sessions: int = 0
    buy_and_hold: Optional[BuyAndHoldComparison] = None


class MonthlyPerformance(BaseModel):
    """Aggregated monthly return & P&L breakdown."""
    year_month: str  # YYYY-MM
    return_pct: float
    pnl: float
    trades_closed: int = 0


class GroupBreakdown(BaseModel):
    """Performance breakdown by Strategy, Symbol, Regime, or Exit Reason."""
    group_key: str
    total_trades: int
    winning_trades: int
    losing_trades: int
    win_rate_pct: float
    gross_pnl: float
    transaction_cost: float
    net_pnl: float
    profit_factor: Optional[float] = None
    expectancy: float
    average_r_multiple: Optional[float] = None
    average_holding_period: float


class ReliabilityReport(BaseModel):
    """Overfitting & Statistical Reliability audit block (Phase 14)."""
    sample_classification: str = "OUT_OF_SAMPLE_UNOPTIMIZED"
    was_used_for_optimization: bool = False
    total_trades: int
    trading_days: int
    distinct_regimes_observed: List[str] = Field(default_factory=list)
    top_3_trades_pnl_share_pct: Optional[float] = None
    depends_heavily_on_few_trades: bool = False
    bootstrap_mean_trade_pnl_ci95: Optional[List[float]] = None
    statistical_warnings: List[str] = Field(default_factory=list)


class CostSensitivityResult(BaseModel):
    """Results comparing low, base, and high slippage/cost scenarios."""
    scenario_name: str
    slippage_bps: float
    total_trades: int
    net_pnl: float
    total_return_pct: float
    total_costs: float
    total_slippage: float
    sharpe_ratio: Optional[float] = None
    maximum_drawdown_pct: float

