"""
Strategy-Aware Stop-Loss Estimator for PS-02 Trade Planning Engine.
Supports ATR-based stops, historical swing-low stops, and support-based stops.
"""

from typing import Tuple, Optional
import math
from backend.utils.helpers import clean_numeric
from backend.watchlist.schemas.watchlist_schema import WatchlistCandidate
from backend.strategy.strategy_config import StrategyConfig
from backend.strategy.schemas.signal_schema import StrategySignal
from backend.strategy.schemas.strategy_schema import MarketContext


class StopLossEstimator:
    """Calculates and validates long-only stop-loss levels strictly below entry."""

    def __init__(self, config: Optional[StrategyConfig] = None):
        self.config = config or StrategyConfig()

    def _get_atr_mult(self, strategy_id: str) -> float:
        mapping = {
            "trend_following": self.config.trend_stop_atr_mult,
            "momentum": self.config.mom_stop_atr_mult,
            "breakout": self.config.breakout_stop_atr_mult,
            "pullback": self.config.pullback_stop_atr_mult,
            "mean_reversion": self.config.mr_stop_atr_mult,
        }
        return mapping.get(strategy_id.lower(), 1.5)

    def estimate_stop_loss(
        self,
        entry_price: float,
        signal: StrategySignal,
        candidate: WatchlistCandidate,
        market_context: MarketContext,
    ) -> Tuple[Optional[float], str, Optional[str]]:
        """Return (stop_loss, stop_method, error_if_invalid)."""
        atr_14 = clean_numeric(signal.supporting_indicators.get("atr_14"))
        if atr_14 is None:
            atr_14 = clean_numeric(candidate.volatility_metrics.get("atr_14"))

        if atr_14 is None or math.isnan(atr_14) or math.isinf(atr_14) or atr_14 <= 0:
            return None, "NONE", "INVALID_OR_MISSING_ATR_FOR_STOP"

        atr_mult = self._get_atr_mult(signal.strategy_id)
        atr_stop = round(entry_price - (atr_mult * atr_14), 2)
        chosen_stop = atr_stop
        stop_method = f"ATR_{atr_mult}X"

        p_df = market_context.price_history_map.get(candidate.symbol)
        if p_df is not None and not p_df.empty:
            lookback = min(10, len(p_df))
            swing_low = clean_numeric(p_df["low"].tail(lookback).min())
            if swing_low is not None and 0 < swing_low < entry_price:
                swing_stop = round(swing_low - (0.25 * atr_14), 2)
                swing_dist_pct = ((entry_price - swing_stop) / entry_price) * 100.0
                # Use swing-low support stop if tighter than max stop distance and at least 0.5 ATR away
                if (entry_price - swing_stop) >= (0.5 * atr_14) and swing_dist_pct <= self.config.max_stop_distance_pct:
                    if signal.strategy_id.lower() in {"pullback", "trend_following"} and swing_stop > atr_stop:
                        chosen_stop = swing_stop
                        stop_method = f"SWING_LOW_{lookback}D_SUPPORT"

        # Breakout support check: avoid putting stop unnecessarily far below resistance if reasonable
        if signal.strategy_id.lower() == "breakout":
            res = clean_numeric(signal.supporting_indicators.get("prior_resistance"))
            if res is not None and res < entry_price:
                res_support_stop = round(res - (0.5 * atr_14), 2)
                if (entry_price - res_support_stop) >= (0.5 * atr_14) and res_support_stop > atr_stop:
                    chosen_stop = res_support_stop
                    stop_method = "BREAKOUT_RESISTANCE_RETEST_STOP"

        if chosen_stop <= 0 or chosen_stop >= entry_price:
            return None, stop_method, f"INVALID_STOP_ORDERING: stop {chosen_stop} >= entry {entry_price}"

        stop_dist_pct = ((entry_price - chosen_stop) / entry_price) * 100.0
        if stop_dist_pct > self.config.max_stop_distance_pct:
            return (
                None,
                stop_method,
                f"STOP_TOO_WIDE: {stop_dist_pct:.2f}% exceeds max {self.config.max_stop_distance_pct}%",
            )

        return chosen_stop, stop_method, None

