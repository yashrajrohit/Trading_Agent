"""
Deterministic Hypothetical Level Estimator for PS-02 Pre-Market Watchlist Builder.
Computes optional, long-only hypothetical entry, stop-loss, and target references
using ATR and recent historical swing lows, enforcing strict risk-reward invariants.
This module NEVER places orders or authorizes trades.
"""

from typing import Optional
import pandas as pd

from backend.utils.helpers import clean_numeric
from backend.watchlist.watchlist_config import WatchlistConfig
from backend.watchlist.schemas.watchlist_schema import LevelEstimation, SetupType


class LevelEstimator:
    """Calculates validated hypothetical price levels for long-only setups."""

    def __init__(self, config: Optional[WatchlistConfig] = None):
        self.config = config or WatchlistConfig()

    def estimate_levels(
        self,
        price_df: pd.DataFrame,
        atr_14: Optional[float],
        setup_type: SetupType,
        resistance_level: Optional[float] = None,
    ) -> LevelEstimation:
        """
        Compute hypothetical entry, stop, and target for long-only candidate.
        Returns None levels with explanation if disabled, NO_SETUP, or mathematically invalid.
        """
        if not self.config.enable_level_estimation:
            return LevelEstimation(
                is_valid=False,
                explanation="Hypothetical level estimation is disabled in configuration.",
            )

        if setup_type == SetupType.NO_SETUP:
            return LevelEstimation(
                is_valid=False,
                explanation="No actionable trading setup detected (NO_SETUP); hypothetical levels omitted.",
            )

        if price_df is None or price_df.empty:
            return LevelEstimation(is_valid=False, explanation="Price history unavailable for level estimation.")

        latest_close = clean_numeric(price_df["close"].iloc[-1])
        if latest_close is None or latest_close <= 0:
            return LevelEstimation(is_valid=False, explanation="Invalid latest close price.")

        if atr_14 is None or atr_14 <= 0:
            return LevelEstimation(
                is_valid=False,
                explanation="Valid ATR(14) unavailable; cannot compute volatility-calibrated stop-loss.",
            )

        # Hypothetical Entry:
        # For BREAKOUT if close is slightly below resistance, entry trigger is near max(close, resistance);
        # otherwise use previous close as hypothetical reference anchor.
        if setup_type == SetupType.BREAKOUT and resistance_level is not None and resistance_level > latest_close:
            hyp_entry = round(resistance_level, 2)
        else:
            hyp_entry = round(latest_close, 2)

        # Candidate Stop-Loss Methods:
        # 1. ATR-based stop: entry - atr_stop_multiplier * ATR
        atr_stop = hyp_entry - (self.config.atr_stop_multiplier * atr_14)

        # 2. Recent historical swing-low stop (strictly using prior lookback bars)
        lookback = min(self.config.swing_lookback, len(price_df))
        swing_low = clean_numeric(price_df["low"].tail(lookback).min())
        if swing_low is not None and 0 < swing_low < hyp_entry:
            # Place stop slightly below swing low (0.25 ATR buffer)
            swing_stop = swing_low - (0.25 * atr_14)
            # Choose tighter valid stop if swing_stop is still at least 0.75 ATR away, else ATR stop
            if (hyp_entry - swing_stop) <= (self.config.max_stop_distance_pct / 100.0) * hyp_entry and (hyp_entry - swing_stop) >= 0.5 * atr_14:
                hyp_stop = round(swing_stop, 2)
                stop_method = f"SWING_LOW_{lookback}D_MINUS_0.25ATR"
            else:
                hyp_stop = round(atr_stop, 2)
                stop_method = f"ATR_{self.config.atr_stop_multiplier}X"
        else:
            hyp_stop = round(atr_stop, 2)
            stop_method = f"ATR_{self.config.atr_stop_multiplier}X"

        # Validate long-only stop invariant: Stop < Entry and positive
        if hyp_stop <= 0 or hyp_stop >= hyp_entry:
            return LevelEstimation(
                is_valid=False,
                explanation=f"Calculated stop ({hyp_stop}) is not strictly below entry ({hyp_entry}).",
            )

        risk_per_share = hyp_entry - hyp_stop
        stop_dist_pct = round((risk_per_share / hyp_entry) * 100.0, 2)

        if stop_dist_pct > self.config.max_stop_distance_pct:
            return LevelEstimation(
                is_valid=False,
                explanation=(
                    f"Stop distance {stop_dist_pct:.2f}% exceeds maximum configured limit "
                    f"of {self.config.max_stop_distance_pct:.2f}%."
                ),
            )

        # Target Calculation: Entry + R:R Multiplier * Risk
        raw_target = hyp_entry + (self.config.target_rr_multiplier * risk_per_share)
        max_allowed_target = hyp_entry * (1.0 + self.config.max_target_distance_pct / 100.0)
        hyp_target = round(min(raw_target, max_allowed_target), 2)
        target_method = f"RR_{self.config.target_rr_multiplier}X_CAPPED_{self.config.max_target_distance_pct}PCT"

        if hyp_target <= hyp_entry:
            return LevelEstimation(
                is_valid=False,
                explanation=f"Calculated target ({hyp_target}) is not strictly above entry ({hyp_entry}).",
            )

        reward_per_share = hyp_target - hyp_entry
        target_dist_pct = round((reward_per_share / hyp_entry) * 100.0, 2)
        rr_ratio = round(reward_per_share / risk_per_share, 2) if risk_per_share > 0 else 0.0

        if rr_ratio < self.config.min_risk_reward_ratio:
            return LevelEstimation(
                is_valid=False,
                explanation=(
                    f"Calculated Risk-Reward ratio ({rr_ratio:.2f}) is below minimum threshold "
                    f"of {self.config.min_risk_reward_ratio:.2f}."
                ),
            )

        invalidation = f"Daily close or sustained breakdown below hypothetical stop reference ₹{hyp_stop:.2f}"

        return LevelEstimation(
            hypothetical_entry=hyp_entry,
            hypothetical_stop=hyp_stop,
            hypothetical_target=hyp_target,
            risk_reward_ratio=rr_ratio,
            stop_method=stop_method,
            target_method=target_method,
            stop_distance_pct=stop_dist_pct,
            target_distance_pct=target_dist_pct,
            invalidation_condition=invalidation,
            is_valid=True,
            explanation=(
                f"Hypothetical levels anchored at ₹{hyp_entry:.2f}, stop ₹{hyp_stop:.2f} "
                f"(-{stop_dist_pct:.1f}% via {stop_method}), target ₹{hyp_target:.2f} "
                f"(+{target_dist_pct:.1f}%, R:R {rr_ratio:.2f}x)."
            ),
        )

