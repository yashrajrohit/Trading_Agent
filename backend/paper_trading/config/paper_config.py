"""
Configuration Module for PS-03 MockBroker & Paper Trading Engine.
Reuses PS-02 SlippageConfig, TransactionCostConfig, StrategyConfig, RiskConfig,
and WatchlistConfig with strict configuration fingerprinting for backtest comparison.
"""

import hashlib
import json
from enum import Enum
from typing import Literal, Optional, Dict, Any
from pydantic import BaseModel, Field

from backend.backtesting.backtest_config import SlippageConfig, TransactionCostConfig
from backend.risk.risk_config import RiskConfig
from backend.strategy.strategy_config import StrategyConfig
from backend.watchlist.watchlist_config import WatchlistConfig

PAPER_ENGINE_VERSION = "1.0.0"
EXECUTION_MODEL_VERSION = "paper_exec_v1.0"


class PaperExecutionMode(str, Enum):
    """Supported Paper Trading execution modes (SIGNAL_ONLY is mandatory default)."""
    SIGNAL_ONLY = "SIGNAL_ONLY"
    MANUAL = "MANUAL"
    AUTOMATED_PAPER = "AUTOMATED_PAPER"


class LatencyConfig(BaseModel):
    """Deterministic simulated broker/exchange latency model."""
    mode: Literal["ZERO", "FIXED", "DETERMINISTIC_RANDOM"] = Field(default="ZERO")
    fixed_ms: int = Field(default=0, ge=0, le=60_000)
    min_ms: int = Field(default=20, ge=0, le=60_000)
    max_ms: int = Field(default=150, ge=0, le=60_000)
    seed: int = Field(default=42, description="Deterministic PRNG seed when mode=DETERMINISTIC_RANDOM")


class FeedFreshnessConfig(BaseModel):
    """Freshness and stale-data protection policies for MarketFeedAdapter."""
    max_quote_age_seconds: int = Field(default=300, ge=1)
    stale_new_order_policy: Literal["BLOCK"] = "BLOCK"
    stale_pending_order_policy: Literal["HOLD", "CANCEL"] = "HOLD"
    stale_stop_policy: Literal["PAUSE_TRIGGERS", "WARN_ONLY"] = "PAUSE_TRIGGERS"
    stale_valuation_policy: Literal["LAST_VALID_MARK"] = "LAST_VALID_MARK"
    allow_delayed_fallback: bool = Field(default=True)
    require_live_session_for_regular_orders: bool = Field(default=True)


class PaperExecutionConfig(BaseModel):
    """Execution realism parameters for PaperExecutionEngine & MockBroker."""
    execution_model_version: str = Field(default=EXECUTION_MODEL_VERSION)
    max_volume_participation_rate: float = Field(default=0.05, gt=0.0, le=1.0)
    allow_partial_fills: bool = Field(default=True)
    unavailable_volume_policy: Literal["HOLD_NO_FILL", "CONSERVATIVE_FIXED_CAP"] = Field(
        default="HOLD_NO_FILL",
        description="Safe policy when feed volume is unavailable: HOLD_NO_FILL avoids fabricating liquidity",
    )
    conservative_fallback_max_shares: int = Field(default=10, ge=1)
    default_tick_size: float = Field(default=0.05, gt=0.0)
    price_precision_decimals: int = Field(default=2, ge=0, le=4)
    enable_conservative_limit_fill: bool = Field(
        default=True,
        description="LTP <= limit_price fills BUY LIMIT (LTP >= limit_price for SELL LIMIT) without claiming queue priority",
    )
    limit_fill_requires_strict_improvement: bool = Field(
        default=False,
        description="When True, requires price strictly better than limit_price to account for queue priority",
    )
    allow_gtc_orders: bool = Field(default=True)
    gtc_max_calendar_days: int = Field(default=30, ge=1, le=365)
    latency: LatencyConfig = Field(default_factory=LatencyConfig)


class PaperAccountConfig(BaseModel):
    """Per-account configuration and strategy/risk parameter links."""
    account_config_version: str = Field(default="v1.0")
    universe: Literal["NIFTY_50", "NIFTY_100"] = Field(default="NIFTY_50")
    initial_capital: float = Field(default=1_000_000.0, gt=0.0)
    risk_profile: Literal["CONSERVATIVE", "BALANCED", "AGGRESSIVE"] = Field(default="BALANCED")
    risk_config: RiskConfig = Field(default_factory=RiskConfig)
    strategy_config: StrategyConfig = Field(default_factory=StrategyConfig)
    watchlist_config: WatchlistConfig = Field(default_factory=WatchlistConfig)
    execution_config: PaperExecutionConfig = Field(default_factory=PaperExecutionConfig)
    slippage_config: SlippageConfig = Field(default_factory=SlippageConfig)
    cost_config: TransactionCostConfig = Field(default_factory=TransactionCostConfig)
    cost_effective_date: str = Field(default="2024-10-01", description="Effective date of statutory NSE delivery schedule")
    feed_config: FeedFreshnessConfig = Field(default_factory=FeedFreshnessConfig)
    buy_reservation_buffer_pct: float = Field(default=0.25, ge=0.0, le=5.0)
    auto_attach_protective_stops: bool = Field(
        default=True,
        description="Application-level coordinator placing/adjusting SELL STOP_MARKET orders after BUY fills",
    )
    block_new_buys_when_unprotected: bool = Field(
        default=True,
        description="Prevent additional BUY exposure while any open position lacks protective stop coverage",
    )


class PaperTradingConfig(BaseModel):
    """Top-level orchestration config for a PaperTradingEngine session."""
    default_execution_mode: PaperExecutionMode = Field(default=PaperExecutionMode.SIGNAL_ONLY)
    max_risk_increasing_orders_when_reconcile_critical: int = Field(default=0, ge=0)
    enable_eod_day_order_expiry: bool = Field(default=True)
    require_explicit_confirm_for_automated: bool = Field(default=True)

    def build_config_fingerprint(self, account_cfg: PaperAccountConfig, data_source: str) -> Dict[str, Any]:
        """Produce structured configuration fingerprint matching backtesting comparison contracts."""
        payload = {
            "paper_engine_version": PAPER_ENGINE_VERSION,
            "account_config_version": account_cfg.account_config_version,
            "execution_model_version": account_cfg.execution_config.execution_model_version,
            "universe": account_cfg.universe,
            "initial_capital": account_cfg.initial_capital,
            "risk_profile": account_cfg.risk_profile,
            "risk_config_hash": account_cfg.risk_config.compute_hash(),
            "strategy_config_hash": account_cfg.strategy_config.compute_hash(),
            "slippage_config": account_cfg.slippage_config.model_dump(),
            "cost_config": account_cfg.cost_config.model_dump(),
            "cost_effective_date": account_cfg.cost_effective_date,
            "market_data_source": data_source,
        }
        raw = json.dumps(payload, sort_keys=True, default=str)
        payload["fingerprint_hash"] = hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]
        return payload

