"""
Configuration Module for PS-02 Strategy & Trade Planning Engine.
Defines regime-aware strategy selection matrix, per-strategy deterministic parameters,
trade planning limits, and configurable Indian equity execution-cost assumptions.
"""

import hashlib
import json
from typing import Dict, List, Optional, Literal, Any
from pydantic import BaseModel, Field, model_validator

STRATEGY_ENGINE_VERSION = "1.0.0"


class RegimeMatrixEntry(BaseModel):
    """Defines preferred and restricted strategy IDs for a given market regime."""
    preferred: List[str] = Field(default_factory=list)
    restricted: List[str] = Field(default_factory=list)
    allow_unlisted: bool = Field(default=False, description="Allow strategies not explicitly listed in preferred/restricted")


class ExecutionCostConfig(BaseModel):
    """
    Configurable Indian NSE Cash Equity transaction cost & slippage assumptions.
    Documented assumptions for paper-trading realism (never presented as exact broker guarantees).
    """
    cost_model_name: str = Field(default="NSE_CASH_DELIVERY_ASSUMED")
    brokerage_pct: float = Field(default=0.0, ge=0.0, description="Assumed brokerage % per side (e.g. 0.0 for zero-brokerage delivery)")
    stt_pct: float = Field(default=0.10, ge=0.0, description="Securities Transaction Tax % on delivery buy/sell")
    exchange_txn_pct: float = Field(default=0.00325, ge=0.0, description="NSE transaction charge %")
    sebi_turnover_pct: float = Field(default=0.0001, ge=0.0, description="SEBI turnover fee %")
    stamp_duty_buy_pct: float = Field(default=0.015, ge=0.0, description="Stamp duty % on buy side")
    gst_on_charges_pct: float = Field(default=18.0, ge=0.0, description="GST % on brokerage + exchange + SEBI")
    assumed_slippage_bps: float = Field(default=5.0, ge=0.0, description="Assumed execution slippage in basis points (1 bps = 0.01%)")


class StrategyConfig(BaseModel):
    """Centralized, validated configuration for Strategy Selection, Signal Generation & Trade Planning."""

    engine_version: str = Field(default=STRATEGY_ENGINE_VERSION)
    config_version: str = Field(default="v1.0")

    # Enabled strategies & tie-break priority (lower number = higher priority)
    enabled_strategies: List[str] = Field(
        default=[
            "breakout",
            "trend_following",
            "pullback",
            "momentum",
            "mean_reversion",
        ],
        description="Enabled strategy identifiers in StrategyRegistry",
    )
    strategy_priorities: Dict[str, int] = Field(
        default={
            "breakout": 1,
            "trend_following": 2,
            "pullback": 3,
            "momentum": 4,
            "mean_reversion": 5,
        }
    )

    # Regime-Aware Strategy Selection Matrix (Phase 6 defaults; configurable without code edits)
    regime_matrix: Dict[str, RegimeMatrixEntry] = Field(
        default_factory=lambda: {
            "BULLISH": RegimeMatrixEntry(
                preferred=["trend_following", "momentum", "breakout", "pullback"],
                restricted=["mean_reversion"],
                allow_unlisted=False,
            ),
            "BEARISH": RegimeMatrixEntry(
                preferred=[],
                restricted=["breakout", "momentum", "trend_following", "pullback", "mean_reversion"],
                allow_unlisted=False,
            ),
            "SIDEWAYS": RegimeMatrixEntry(
                preferred=["mean_reversion", "breakout", "pullback"],
                restricted=["trend_following"],
                allow_unlisted=False,
            ),
            "MIXED": RegimeMatrixEntry(
                preferred=["pullback", "momentum"],
                restricted=["breakout", "mean_reversion"],
                allow_unlisted=False,
            ),
            "HIGH_VOLATILITY": RegimeMatrixEntry(
                preferred=["pullback", "trend_following"],
                restricted=["mean_reversion", "breakout"],
                allow_unlisted=False,
            ),
            "UNKNOWN": RegimeMatrixEntry(
                preferred=[],
                restricted=["trend_following", "momentum", "breakout", "pullback", "mean_reversion"],
                allow_unlisted=False,
            ),
        }
    )

    # Common Signal & Planning Thresholds
    min_signal_strength: float = Field(default=55.0, ge=0.0, le=100.0)
    min_reward_risk_ratio: float = Field(default=1.5, gt=0.5)
    max_entry_deviation_pct: float = Field(default=5.0, gt=0.0, description="Reject stale entry if close moved > % from watchlist level")
    max_stop_distance_pct: float = Field(default=8.0, gt=0.5)
    max_target_distance_pct: float = Field(default=25.0, gt=1.0)
    daily_execution_assumption: Literal["NEXT_SESSION_OPEN_OR_TRIGGER", "THEORETICAL_REFERENCE_CLOSE"] = Field(
        default="NEXT_SESSION_OPEN_OR_TRIGGER",
        description="Explicit daily-bar execution assumption (historical closes are never treated as guaranteed fills)",
    )

    # 1. Trend Following Strategy Parameters
    trend_min_history: int = Field(default=200, ge=50)
    trend_min_conditions_met: int = Field(default=4, ge=2, le=6)
    trend_rsi_min: float = Field(default=48.0, ge=0.0, le=100.0)
    trend_rsi_max: float = Field(default=74.0, ge=0.0, le=100.0)
    trend_min_rs20d: float = Field(default=0.0)
    trend_min_turnover_cr: float = Field(default=5.0, ge=0.0)
    trend_stop_atr_mult: float = Field(default=1.5, gt=0.1)
    trend_target_rr: float = Field(default=2.0, gt=0.5)

    # 2. Momentum Strategy Parameters
    mom_min_history: int = Field(default=50, ge=25)
    mom_rsi_min: float = Field(default=52.0, ge=0.0, le=100.0)
    mom_rsi_max: float = Field(default=75.0, ge=0.0, le=100.0)
    mom_min_roc10: float = Field(default=1.5)
    mom_min_roc20: float = Field(default=2.5)
    mom_min_rvol: float = Field(default=1.1, ge=0.0)
    mom_max_atr_pct: float = Field(default=5.0, gt=0.0)
    mom_stop_atr_mult: float = Field(default=1.5, gt=0.1)
    mom_target_rr: float = Field(default=2.0, gt=0.5)

    # 3. Breakout Strategy Parameters
    breakout_min_history: int = Field(default=50, ge=25)
    breakout_lookback: int = Field(default=20, ge=5)
    breakout_buffer_pct: float = Field(default=0.15, ge=0.0, description="Buffer % above resistance for trigger confirmation")
    breakout_min_rvol: float = Field(default=1.2, ge=0.0)
    breakout_max_extension_pct: float = Field(default=6.0, gt=0.0, description="Max % above resistance to avoid chasing vertical spikes")
    breakout_max_atr_pct: float = Field(default=5.0, gt=0.0)
    breakout_stop_atr_mult: float = Field(default=1.5, gt=0.1)
    breakout_target_rr: float = Field(default=2.2, gt=0.5)

    # 4. Pullback Strategy Parameters
    pullback_min_history: int = Field(default=60, ge=50)
    pullback_ma_proximity_pct: float = Field(default=3.0, gt=0.0)
    pullback_rsi_low: float = Field(default=38.0, ge=0.0, le=100.0)
    pullback_rsi_high: float = Field(default=58.0, ge=0.0, le=100.0)
    pullback_max_rvol: float = Field(default=1.6, gt=0.0, description="Avoid high-volume breakdown distribution")
    pullback_stop_atr_mult: float = Field(default=1.5, gt=0.1)
    pullback_target_rr: float = Field(default=2.0, gt=0.5)

    # 5. Mean Reversion Strategy Parameters
    mr_min_history: int = Field(default=50, ge=25)
    mr_rsi_max: float = Field(default=36.0, ge=0.0, le=100.0)
    mr_bb_pct_b_max: float = Field(default=0.20, le=1.0)
    mr_max_atr_pct: float = Field(default=4.5, gt=0.0)
    mr_disallow_strong_downtrend: bool = Field(default=True, description="Reject if stock is in structural breakdown")
    mr_stop_atr_mult: float = Field(default=1.25, gt=0.1)
    mr_target_rr: float = Field(default=1.8, gt=0.5)

    # Execution Cost Assumptions
    execution_costs: ExecutionCostConfig = Field(default_factory=ExecutionCostConfig)

    def compute_hash(self) -> str:
        """Compute deterministic SHA-256 hash of strategy parameters."""
        data = self.model_dump(exclude={"engine_version", "config_version"})
        serialized = json.dumps(data, sort_keys=True)
        return hashlib.sha256(serialized.encode("utf-8")).hexdigest()[:16]

