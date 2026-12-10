"""
Strategy-Aware Target Estimator for PS-02 Trade Planning Engine.
Supports reward-to-risk targets, mean-reversion SMA20 targets, and max target caps.
"""

from typing import Tuple, Optional
import math
from backend.utils.helpers import clean_numeric
from backend.strategy.strategy_config import StrategyConfig
from backend.strategy.schemas.signal_schema import StrategySignal


class TargetEstimator:
    """Calculates validated long-only target prices strictly above entry."""

    def __init__(self, config: Optional[StrategyConfig] = None):
        self.config = config or StrategyConfig()

    def _get_target_rr(self, strategy_id: str) -> float:
        mapping = {
            "trend_following": self.config.trend_target_rr,
            "momentum": self.config.mom_target_rr,
            "breakout": self.config.breakout_target_rr,
            "pullback": self.config.pullback_target_rr,
            "mean_reversion": self.config.mr_target_rr,
        }
        return mapping.get(strategy_id.lower(), 2.0)

    def estimate_target(
        self,
        entry_price: float,
        stop_loss: float,
        signal: StrategySignal,
    ) -> Tuple[Optional[float], str, Optional[str]]:
        """Return (target_price, target_method, error_if_invalid)."""
        risk = entry_price - stop_loss
        if risk <= 0:
            return None, "NONE", "NON_POSITIVE_RISK"

        rr_mult = self._get_target_rr(signal.strategy_id)
        rr_target = entry_price + (rr_mult * risk)
        method = f"RR_{rr_mult}X"

        # Mean reversion targets SMA20 if SMA20 provides valid >= min_reward_risk_ratio
        if signal.strategy_id.lower() == "mean_reversion":
            sma_20 = clean_numeric(signal.supporting_indicators.get("sma_20"))
            if sma_20 is not None and sma_20 > entry_price:
                sma_rr = (sma_20 - entry_price) / risk
                if sma_rr >= self.config.min_reward_risk_ratio:
                    rr_target = sma_20
                    method = "MEAN_REVERSION_SMA20_TARGET"

        max_target = entry_price * (1.0 + self.config.max_target_distance_pct / 100.0)
        if rr_target > max_target:
            # Cap at realistic max target distance; R:R check later decides if capped target still clears min R:R
            target = round(max_target, 2)
            method = f"{method}_CAPPED_{self.config.max_target_distance_pct}PCT"
        else:
            target = round(rr_target, 2)

        if target <= entry_price or math.isnan(target) or math.isinf(target):
            return None, method, f"INVALID_TARGET: {target} <= entry {entry_price}"

        return target, method, None

