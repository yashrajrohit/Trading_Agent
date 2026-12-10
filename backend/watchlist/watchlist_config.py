"""
Configuration Module for PS-02 Pre-Market Watchlist Builder.
Defines scoring weights, profiles, screening thresholds, setup detection rules,
risk/level estimation parameters, and deterministic SHA-256 config hashing.
"""

import hashlib
import json
from typing import List, Dict, Optional, Literal, Any
from pydantic import BaseModel, Field, model_validator

WATCHLIST_BUILDER_VERSION = "1.0.0"


class WatchlistConfig(BaseModel):
    """Centralized, validated configuration for Pre-Market Watchlist Generation."""

    builder_version: str = Field(default=WATCHLIST_BUILDER_VERSION, description="Watchlist Builder version")
    config_version: str = Field(default="v1.0", description="Config schema version")
    scoring_profile: Literal["balanced", "trend_momentum", "breakout_focus", "mean_reversion"] = Field(
        default="balanced", description="Strategy scoring profile"
    )
    strategy_profile: str = Field(default="intraday_swing_long", description="Active strategy profile identifier")

    # Universe & Benchmark
    universe: str = Field(default="NIFTY_50", description="Active equity universe")
    benchmark: str = Field(default="^NSEI", description="Benchmark index symbol")
    timezone: str = Field(default="Asia/Kolkata", description="Market timezone")
    market_data_cutoff_ist: str = Field(default="09:00", description="Pre-market cutoff time in IST (HH:MM)")

    # Selection & Diversification Rules
    max_watchlist_size: int = Field(default=10, ge=1, le=100, description="Maximum number of stocks selected")
    min_candidate_score: float = Field(default=45.0, ge=0.0, le=100.0, description="Minimum overall score required")
    max_stocks_per_sector: Optional[int] = Field(default=3, ge=1, description="Max candidates allowed per sector")
    max_stocks_per_setup: Optional[int] = Field(default=6, ge=1, description="Max candidates per setup category")
    allowed_setups: List[str] = Field(
        default=["TREND_CONTINUATION", "BREAKOUT", "PULLBACK", "MEAN_REVERSION"],
        description="Setups permitted into final watchlist",
    )
    excluded_symbols: List[str] = Field(default_factory=list, description="Explicit exclusion list of symbols")

    # Data Quality & Freshness Thresholds
    min_history_sessions: int = Field(default=200, ge=35, description="Minimum finalized sessions required")
    max_stale_trading_days: int = Field(default=3, ge=0, description="Max trading days behind expected session before STALE")
    allow_partially_valid: bool = Field(default=True, description="Allow PARTIALLY_VALID stocks if required indicators exist")
    max_single_day_jump_pct: float = Field(default=40.0, gt=0.0, description="Flag single-session price discontinuities above %")

    # Stage A & E: Liquidity Thresholds
    min_daily_volume: int = Field(default=50_000, ge=0, description="Minimum 20-day average daily share volume")
    min_average_traded_value_cr: float = Field(default=5.0, ge=0.0, description="Minimum 20-day average traded value (₹ Cr)")
    min_recent_traded_value_cr: float = Field(default=2.0, ge=0.0, description="Minimum latest session traded value (₹ Cr)")

    # Stage B: Trend Screening Thresholds (Individually configurable, not all mandatory)
    require_close_above_sma20: bool = Field(default=False)
    require_close_above_sma50: bool = Field(default=False)
    require_close_above_sma200: bool = Field(default=False)
    require_sma20_above_sma50: bool = Field(default=False)
    require_positive_ma_slope: bool = Field(default=False)
    min_ma_slope_pct: float = Field(default=0.0, description="Minimum 5-day SMA20 slope % if required")

    # Stage C: Momentum Screening Thresholds
    rsi_min_filter: float = Field(default=20.0, ge=0.0, le=100.0)
    rsi_max_filter: float = Field(default=85.0, ge=0.0, le=100.0, description="Reject extremely overbought RSI above this")
    rsi_overbought_warning: float = Field(default=72.0, ge=50.0, le=100.0)
    rsi_oversold_threshold: float = Field(default=32.0, ge=0.0, le=50.0)

    # Stage D: Volatility Screening Thresholds
    min_atr_pct: float = Field(default=0.4, ge=0.0, description="Minimum ATR % (avoid dead stocks)")
    max_atr_pct: float = Field(default=6.0, gt=0.0, description="Maximum ATR % (reject erratic volatility)")
    max_historical_volatility: float = Field(default=65.0, gt=0.0, description="Maximum annualized HV %")

    # Stage F: Relative Strength Windows
    relative_strength_windows: List[int] = Field(default=[5, 20, 60], description="RS windows in trading days")

    # Market Regime Detection Thresholds
    regime_high_vol_atr_pct: float = Field(default=2.2, description="Benchmark ATR % threshold for HIGH_VOLATILITY")
    regime_high_vol_hv: float = Field(default=28.0, description="Benchmark HV % threshold for HIGH_VOLATILITY")
    regime_rsi_bullish: float = Field(default=55.0)
    regime_rsi_bearish: float = Field(default=45.0)
    regime_breadth_bullish_pct: float = Field(default=55.0, description="% constituents above SMA50 for bullish breadth")
    regime_breadth_bearish_pct: float = Field(default=40.0, description="% constituents above SMA50 for bearish breadth")

    # Setup Detection Thresholds
    breakout_lookback: int = Field(default=20, ge=5, description="Lookback window for historical resistance")
    breakout_proximity_pct: float = Field(default=1.5, ge=0.0, description="Close within % of N-day high/resistance")
    breakout_min_rvol: float = Field(default=1.1, ge=0.0, description="Minimum RVOL for breakout confirmation")
    pullback_ma_proximity_pct: float = Field(default=3.0, ge=0.1, description="Max % distance from SMA20/EMA20 for pullback")
    pullback_rsi_low: float = Field(default=38.0)
    pullback_rsi_high: float = Field(default=58.0)
    mean_reversion_rsi_low: float = Field(default=35.0)
    mean_reversion_bb_pct_b_low: float = Field(default=0.15)
    disable_mean_reversion_in_bearish: bool = Field(default=True, description="Suppress mean-reversion in BEARISH/HIGH_VOL")

    # Level Estimation (Hypothetical Long-Only)
    enable_level_estimation: bool = Field(default=True)
    atr_stop_multiplier: float = Field(default=1.5, gt=0.0)
    swing_lookback: int = Field(default=10, ge=3)
    min_risk_reward_ratio: float = Field(default=1.5, gt=0.5)
    target_rr_multiplier: float = Field(default=2.0, gt=0.5)
    max_stop_distance_pct: float = Field(default=8.0, gt=0.5)
    max_target_distance_pct: float = Field(default=20.0, gt=1.0)

    # Scoring Weights (must sum to 100.0)
    weight_trend_strength: float = Field(default=25.0, ge=0.0, le=100.0)
    weight_momentum: float = Field(default=20.0, ge=0.0, le=100.0)
    weight_relative_strength: float = Field(default=20.0, ge=0.0, le=100.0)
    weight_liquidity: float = Field(default=15.0, ge=0.0, le=100.0)
    weight_volatility: float = Field(default=10.0, ge=0.0, le=100.0)
    weight_setup_quality: float = Field(default=10.0, ge=0.0, le=100.0)

    regime_aware_scoring: bool = Field(default=True, description="Apply deterministic regime score adjustments")

    @model_validator(mode="after")
    def apply_profile_and_validate_weights(self) -> "WatchlistConfig":
        total = (
            self.weight_trend_strength
            + self.weight_momentum
            + self.weight_relative_strength
            + self.weight_liquidity
            + self.weight_volatility
            + self.weight_setup_quality
        )
        if abs(total - 100.0) > 1e-4:
            raise ValueError(f"Watchlist scoring weights must sum to 100.0. Current sum: {total:.4f}")
        return self

    @classmethod
    def from_profile(cls, profile: str, **overrides: Any) -> "WatchlistConfig":
        """Factory creating preset weight configurations for specific strategy families."""
        presets: Dict[str, Dict[str, Any]] = {
            "balanced": {
                "weight_trend_strength": 25.0,
                "weight_momentum": 20.0,
                "weight_relative_strength": 20.0,
                "weight_liquidity": 15.0,
                "weight_volatility": 10.0,
                "weight_setup_quality": 10.0,
            },
            "trend_momentum": {
                "weight_trend_strength": 30.0,
                "weight_momentum": 25.0,
                "weight_relative_strength": 20.0,
                "weight_liquidity": 10.0,
                "weight_volatility": 5.0,
                "weight_setup_quality": 10.0,
            },
            "breakout_focus": {
                "weight_trend_strength": 20.0,
                "weight_momentum": 20.0,
                "weight_relative_strength": 20.0,
                "weight_liquidity": 15.0,
                "weight_volatility": 10.0,
                "weight_setup_quality": 15.0,
                "allowed_setups": ["BREAKOUT", "TREND_CONTINUATION"],
            },
            "mean_reversion": {
                "weight_trend_strength": 10.0,
                "weight_momentum": 20.0,
                "weight_relative_strength": 15.0,
                "weight_liquidity": 20.0,
                "weight_volatility": 15.0,
                "weight_setup_quality": 20.0,
                "allowed_setups": ["MEAN_REVERSION", "PULLBACK"],
                "disable_mean_reversion_in_bearish": False,
            },
        }
        if profile not in presets:
            raise ValueError(f"Unknown scoring profile '{profile}'. Available: {list(presets.keys())}")
        params = {**presets[profile], "scoring_profile": profile, **overrides}
        return cls(**params)

    @property
    def weights_dict(self) -> Dict[str, float]:
        return {
            "trend_strength": self.weight_trend_strength,
            "momentum": self.weight_momentum,
            "relative_strength": self.weight_relative_strength,
            "liquidity": self.weight_liquidity,
            "volatility": self.weight_volatility,
            "setup_quality": self.weight_setup_quality,
        }

    def compute_hash(self) -> str:
        """Compute deterministic SHA-256 hash of configuration parameters."""
        data = self.model_dump(exclude={"builder_version", "config_version"})
        serialized = json.dumps(data, sort_keys=True)
        return hashlib.sha256(serialized.encode("utf-8")).hexdigest()[:16]

