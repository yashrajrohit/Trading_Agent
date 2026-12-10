"""
Risk Management Configuration Module for PS-02.
Supports CONSERVATIVE, BALANCED, and AGGRESSIVE risk profiles with strict
non-bypassable safety validation and deterministic SHA-256 config hashing.
"""

import hashlib
import json
from typing import Literal, Dict, Any
from pydantic import BaseModel, Field, model_validator

RISK_ENGINE_VERSION = "1.0.0"


class RiskConfig(BaseModel):
    """Centralized validated configuration for the Risk Management Engine."""

    engine_version: str = Field(default=RISK_ENGINE_VERSION)
    config_version: str = Field(default="v1.0")
    risk_profile: Literal["CONSERVATIVE", "BALANCED", "AGGRESSIVE"] = Field(default="BALANCED")

    # Capital & Per-Trade Risk Defaults (INR Paper Portfolio)
    starting_paper_capital: float = Field(default=1_000_000.0, gt=0.0, description="Starting capital ₹10,00,000")
    max_risk_per_trade_pct: float = Field(default=0.5, gt=0.0, le=5.0, description="Max equity risk % per trade (0.5%)")
    max_daily_loss_pct: float = Field(default=2.0, gt=0.0, le=10.0, description="Max daily loss % triggering kill switch")

    # Exposure & Concentration Limits
    max_portfolio_exposure_pct: float = Field(default=80.0, gt=0.0, le=100.0, description="Max invested capital %")
    max_single_position_pct: float = Field(default=15.0, gt=0.0, le=50.0, description="Max single-stock capital allocation %")
    max_open_positions: int = Field(default=10, ge=1, le=50)
    max_sector_exposure_pct: float = Field(default=30.0, gt=0.0, le=100.0, description="Max exposure % in one sector")
    max_positions_per_sector: int = Field(default=3, ge=1, le=20)
    allow_pyramiding_same_symbol: bool = Field(default=False, description="Disallow duplicate open position on same symbol")

    # Trade-Level Guardrails (Mandatory regardless of profile)
    min_reward_risk_ratio: float = Field(default=1.5, ge=1.0, description="Mandatory minimum R:R ratio")
    max_stop_distance_pct: float = Field(default=8.0, gt=0.0, le=25.0, description="Mandatory max stop distance %")
    min_trade_quantity: int = Field(default=1, ge=1)

    # Missing Sector Policy (Phase 9.6)
    missing_sector_policy: Literal["ALLOW_WITH_WARNING", "CAP_AS_UNKNOWN", "REJECT"] = Field(
        default="ALLOW_WITH_WARNING",
        description="Explicit handling rule when authoritative Stock.sector is missing",
    )
    max_unknown_sector_exposure_pct: float = Field(default=30.0, gt=0.0, le=100.0)

    # Correlation Exposure Control (optional, strictly historical)
    enable_correlation_check: bool = Field(default=True)
    correlation_lookback_days: int = Field(default=60, ge=20)
    max_correlation_threshold: float = Field(default=0.85, gt=0.0, le=1.0)

    # Kill Switch Behavior
    kill_switch_auto_reset_new_date: bool = Field(
        default=True,
        description="Reset HALTED state only on a new valid trading date (never mid-session)",
    )

    @model_validator(mode="after")
    def validate_safety_invariants(self) -> "RiskConfig":
        if self.max_single_position_pct > self.max_portfolio_exposure_pct:
            raise ValueError("max_single_position_pct cannot exceed max_portfolio_exposure_pct")
        if self.max_risk_per_trade_pct > self.max_daily_loss_pct:
            raise ValueError("max_risk_per_trade_pct cannot exceed max_daily_loss_pct")
        return self

    @classmethod
    def from_profile(cls, profile: str, **overrides: Any) -> "RiskConfig":
        """Create validated RiskConfig preset for CONSERVATIVE, BALANCED, or AGGRESSIVE."""
        p = profile.strip().upper()
        presets: Dict[str, Dict[str, Any]] = {
            "CONSERVATIVE": {
                "max_risk_per_trade_pct": 0.25,
                "max_daily_loss_pct": 1.0,
                "max_portfolio_exposure_pct": 60.0,
                "max_single_position_pct": 10.0,
                "max_open_positions": 8,
                "max_sector_exposure_pct": 25.0,
                "max_positions_per_sector": 2,
                "min_reward_risk_ratio": 2.0,
            },
            "BALANCED": {
                "max_risk_per_trade_pct": 0.5,
                "max_daily_loss_pct": 2.0,
                "max_portfolio_exposure_pct": 80.0,
                "max_single_position_pct": 15.0,
                "max_open_positions": 10,
                "max_sector_exposure_pct": 30.0,
                "max_positions_per_sector": 3,
                "min_reward_risk_ratio": 1.5,
            },
            "AGGRESSIVE": {
                "max_risk_per_trade_pct": 1.0,
                "max_daily_loss_pct": 3.0,
                "max_portfolio_exposure_pct": 90.0,
                "max_single_position_pct": 20.0,
                "max_open_positions": 12,
                "max_sector_exposure_pct": 35.0,
                "max_positions_per_sector": 4,
                "min_reward_risk_ratio": 1.5,  # Mandatory safety check preserved!
            },
        }
        if p not in presets:
            raise ValueError(f"Unknown risk profile '{profile}'. Available: {list(presets.keys())}")
        params = {**presets[p], "risk_profile": p, **overrides}
        return cls(**params)

    def compute_hash(self) -> str:
        """Compute deterministic SHA-256 hash of risk parameters."""
        data = self.model_dump(exclude={"engine_version", "config_version"})
        serialized = json.dumps(data, sort_keys=True)
        return hashlib.sha256(serialized.encode("utf-8")).hexdigest()[:16]

