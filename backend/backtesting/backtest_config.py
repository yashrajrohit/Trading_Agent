"""
Configuration Module for PS-02 Event-Driven Backtesting Engine.
Defines BacktestConfig, ExecutionConfig, SlippageConfig, TransactionCostConfig,
ambiguity policies, universe policies, and deterministic SHA-256 hashing.
"""

import hashlib
import json
from datetime import datetime
from enum import Enum
from typing import List, Dict, Optional, Literal, Any
from pydantic import BaseModel, Field, model_validator

from backend.strategy.strategy_config import StrategyConfig
from backend.risk.risk_config import RiskConfig
from backend.watchlist.watchlist_config import WatchlistConfig

BACKTEST_ENGINE_VERSION = "1.0.0"


class AmbiguityPolicy(str, Enum):
    """Policy when both stop-loss and target are touched in the same daily candle."""
    CONSERVATIVE_STOP_FIRST = "CONSERVATIVE_STOP_FIRST"
    OPTIMISTIC_TARGET_FIRST = "OPTIMISTIC_TARGET_FIRST"
    SKIP_AMBIGUOUS_TRADE = "SKIP_AMBIGUOUS_TRADE"


class HistoricalUniverseMode(str, Enum):
    """Methodology for resolving constituent universe at historical dates."""
    POINT_IN_TIME = "POINT_IN_TIME"
    CURRENT_UNIVERSE = "CURRENT_UNIVERSE"
    CUSTOM = "CUSTOM"


class ExecutionConfig(BaseModel):
    """Realistic daily-bar execution and liquidity constraints."""
    execution_model_version: str = Field(default="v1.0")
    default_entry_order_type: Literal["MARKET", "LIMIT"] = Field(default="MARKET")
    ambiguous_candle_policy: AmbiguityPolicy = Field(default=AmbiguityPolicy.CONSERVATIVE_STOP_FIRST)
    max_volume_participation_rate: float = Field(
        default=0.05, gt=0.0, le=1.0, description="Max fraction of session volume fillable per order"
    )
    allow_partial_fills: bool = Field(default=True)
    unfilled_order_expiry_days: int = Field(default=1, ge=0, description="Day=1 means expire if unfilled on next session")
    max_holding_period_days: Optional[int] = Field(default=30, ge=1, description="Force exit after N trading sessions (None=disabled)")
    liquidate_on_backtest_end: bool = Field(default=True)
    enable_stop_limit_orders: bool = Field(default=True)


class SlippageConfig(BaseModel):
    """Deterministic slippage modeling parameters."""
    model_type: Literal["FIXED_BPS", "PERCENTAGE", "VOLUME_PARTICIPATION", "VOLATILITY_ADJUSTED"] = Field(
        default="FIXED_BPS"
    )
    fixed_bps: float = Field(default=5.0, ge=0.0, description="Adverse slippage in basis points (5 bps = 0.05%)")
    percentage: float = Field(default=0.05, ge=0.0, description="Percentage slippage when model_type=PERCENTAGE")
    volume_impact_coeff: float = Field(default=0.5, ge=0.0, description="Multiplier on participation ratio")
    volatility_coeff: float = Field(default=0.02, ge=0.0, description="Multiplier on ATR%")


class TransactionCostConfig(BaseModel):
    """
    Configurable NSE Cash Equity transaction fee schedule (Delivery/Positional Assumptions).
    Assumed statutory/exchange estimates for research simulation — not guaranteed broker fees.
    """
    cost_model_version: str = Field(default="NSE_CASH_DELIVERY_2025_EST")
    rate_source_note: str = Field(
        default="Configurable NSE equity delivery assumptions (STT 0.1%, NSE txn ~0.00297%, SEBI 0.0001%, Stamp 0.015% buy, GST 18% on services)"
    )
    brokerage_pct: float = Field(default=0.0, ge=0.0, description="Brokerage % per side")
    min_brokerage_inr: float = Field(default=0.0, ge=0.0)
    stt_buy_pct: float = Field(default=0.10, ge=0.0, description="STT % on buy value")
    stt_sell_pct: float = Field(default=0.10, ge=0.0, description="STT % on sell value")
    exchange_txn_pct: float = Field(default=0.00297, ge=0.0, description="NSE cash transaction charge %")
    sebi_turnover_pct: float = Field(default=0.0001, ge=0.0, description="SEBI turnover fee %")
    stamp_duty_buy_pct: float = Field(default=0.015, ge=0.0, description="Stamp duty % on buy side only")
    gst_pct: float = Field(default=18.0, ge=0.0, description="GST % applied to brokerage + exchange + SEBI")


class BacktestConfig(BaseModel):
    """Master validated configuration for an isolated Event-Driven Backtest."""

    engine_version: str = Field(default=BACKTEST_ENGINE_VERSION)
    configuration_version: str = Field(default="v1.0")
    backtest_id: Optional[str] = Field(default=None)
    backtest_name: str = Field(default="PS02_NIFTY50_Backtest")
    universe: str = Field(default="NIFTY_50")
    start_date: str = Field(..., description="YYYY-MM-DD")
    end_date: str = Field(..., description="YYYY-MM-DD")
    initial_capital: float = Field(default=1_000_000.0, gt=0.0)
    benchmark_symbol: str = Field(default="^NSEI")

    enabled_strategies: Optional[List[str]] = Field(
        default=None, description="Override enabled strategies; None uses StrategyConfig defaults"
    )
    risk_profile: Literal["CONSERVATIVE", "BALANCED", "AGGRESSIVE"] = Field(default="BALANCED")
    risk_config: Optional[RiskConfig] = Field(default=None)
    strategy_config: Optional[StrategyConfig] = Field(default=None)
    watchlist_config: Optional[WatchlistConfig] = Field(default=None)

    execution_config: ExecutionConfig = Field(default_factory=ExecutionConfig)
    transaction_cost_config: TransactionCostConfig = Field(default_factory=TransactionCostConfig)
    slippage_config: SlippageConfig = Field(default_factory=SlippageConfig)

    historical_universe_mode: HistoricalUniverseMode = Field(default=HistoricalUniverseMode.POINT_IN_TIME)
    allow_current_universe_fallback: bool = Field(
        default=True,
        description="When POINT_IN_TIME archive is absent for early dates, fallback to CURRENT_UNIVERSE with explicit warning",
    )
    custom_universe_symbols: List[str] = Field(default_factory=list)
    data_frequency: Literal["1d"] = Field(default="1d")
    warmup_period: int = Field(default=200, ge=0, description="Historical sessions before start_date used for indicator warm-up")
    maximum_positions: Optional[int] = Field(default=None, ge=1)
    risk_free_rate_annual: float = Field(default=0.06, ge=0.0, le=0.25, description="Annual risk-free rate for Sharpe/Sortino")
    use_watchlist_pipeline: bool = Field(
        default=True,
        description="True runs real WatchlistBuilder -> StrategyService -> RiskService daily; respects cutoff dates",
    )

    @model_validator(mode="after")
    def validate_dates_and_defaults(self) -> "BacktestConfig":
        s_dt = datetime.strptime(self.start_date, "%Y-%m-%d").date()
        e_dt = datetime.strptime(self.end_date, "%Y-%m-%d").date()
        if s_dt >= e_dt:
            raise ValueError(f"start_date ({self.start_date}) must be strictly before end_date ({self.end_date})")

        if self.risk_config is None:
            overrides: Dict[str, Any] = {"starting_paper_capital": self.initial_capital}
            if self.maximum_positions is not None:
                overrides["max_open_positions"] = self.maximum_positions
            self.risk_config = RiskConfig.from_profile(self.risk_profile, **overrides)

        if self.strategy_config is None:
            strat_kwargs: Dict[str, Any] = {}
            if self.enabled_strategies is not None:
                strat_kwargs["enabled_strategies"] = list(self.enabled_strategies)
            self.strategy_config = StrategyConfig(**strat_kwargs)
        elif self.enabled_strategies is not None:
            self.strategy_config = self.strategy_config.model_copy(
                update={"enabled_strategies": list(self.enabled_strategies)}
            )

        if self.watchlist_config is None:
            self.watchlist_config = WatchlistConfig(universe=self.universe, benchmark=self.benchmark_symbol)

        return self

    def compute_hash(self) -> str:
        """Compute deterministic SHA-256 hash of backtest parameters."""
        data = self.model_dump(exclude={"backtest_id", "backtest_name", "engine_version", "configuration_version"})
        serialized = json.dumps(data, sort_keys=True, default=str)
        return hashlib.sha256(serialized.encode("utf-8")).hexdigest()[:16]

