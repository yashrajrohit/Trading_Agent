"""
Configuration module for Stock Scanner & Quantitative Ranking Engine.
Defines component weights, coverage thresholds, ranking sizes, and cryptographic config hashes.
"""

import hashlib
import json
from typing import Dict, Any, Optional
from pydantic import BaseModel, Field, model_validator


class ScannerConfig(BaseModel):
    """
    Configuration parameters for universe scanning and ranking.
    Ensures weights sum to 1.0 and provides deterministic hash tracking.
    """

    universe: str = Field(default="NIFTY_50", description="Active universe code, e.g. NIFTY_50, NIFTY_100")
    shortlist_size: int = Field(default=10, ge=1, le=100, description="Number of top candidates to shortlist")

    # Component weights (must sum to 1.0)
    weight_momentum: float = Field(default=0.30, ge=0.0, le=1.0, description="Momentum component weight")
    weight_fundamental: float = Field(default=0.25, ge=0.0, le=1.0, description="Fundamental component weight")
    weight_trend: float = Field(default=0.20, ge=0.0, le=1.0, description="Trend component weight")
    weight_volume_liquidity: float = Field(default=0.15, ge=0.0, le=1.0, description="Volume & Liquidity weight")
    weight_volatility: float = Field(default=0.10, ge=0.0, le=1.0, description="Volatility suitability weight")

    # Coverage thresholds (percentages: 0.0 to 100.0)
    min_overall_coverage: float = Field(default=75.0, ge=0.0, le=100.0, description="Minimum overall coverage %")
    min_fundamental_coverage: float = Field(default=0.0, ge=0.0, le=100.0, description="Minimum fundamental coverage % (default 0.0 allows scoring across universe; 50.0 for strict fundamental filter)")
    min_technical_coverage: float = Field(default=80.0, ge=0.0, le=100.0, description="Minimum technical indicators coverage %")

    # Liquidity filtering
    min_average_daily_turnover_cr: float = Field(default=5.0, ge=0.0, description="Minimum 20-day turnover in Crore INR")

    # Lookback requirements
    min_historical_sessions: int = Field(default=100, ge=20, description="Minimum daily sessions required")

    @model_validator(mode="after")
    def validate_weights(self) -> "ScannerConfig":
        total_weight = (
            self.weight_momentum
            + self.weight_fundamental
            + self.weight_trend
            + self.weight_volume_liquidity
            + self.weight_volatility
        )
        if abs(total_weight - 1.0) > 1e-4:
            raise ValueError(f"Scanner weights must sum to 1.0. Current sum: {total_weight:.4f}")
        return self

    @property
    def weights_dict(self) -> Dict[str, float]:
        """Dictionary of component weights."""
        return {
            "momentum": self.weight_momentum,
            "fundamental": self.weight_fundamental,
            "trend": self.weight_trend,
            "volume_liquidity": self.weight_volume_liquidity,
            "volatility": self.weight_volatility,
        }

    def compute_hash(self) -> str:
        """
        Computes deterministic SHA-256 hash of configuration parameters.
        Used to track reproducibility of scan runs.
        """
        payload = {
            "universe": self.universe,
            "shortlist_size": self.shortlist_size,
            "weights": self.weights_dict,
            "min_overall_coverage": self.min_overall_coverage,
            "min_fundamental_coverage": self.min_fundamental_coverage,
            "min_technical_coverage": self.min_technical_coverage,
            "min_average_daily_turnover_cr": self.min_average_daily_turnover_cr,
            "min_historical_sessions": self.min_historical_sessions,
        }
        serialized = json.dumps(payload, sort_keys=True)
        return hashlib.sha256(serialized.encode("utf-8")).hexdigest()[:16]
