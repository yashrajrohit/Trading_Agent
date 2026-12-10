"""
Modular Setup Detector for PS-02 Pre-Market Watchlist Builder.
Identifies Breakout, Pullback, Trend Continuation, Mean-Reversion, or NO_SETUP
with strict no-look-ahead resistance computation and clear separation of observed facts
vs hypothetical triggers and levels.
"""

from typing import Dict, Any, List, Optional
import pandas as pd

from backend.utils.helpers import clean_numeric, get_current_ist_time
from backend.watchlist.watchlist_config import WatchlistConfig
from backend.watchlist.level_estimator import LevelEstimator
from backend.watchlist.schemas.watchlist_schema import (
    SetupType,
    SetupDetail,
    MarketRegimeType,
    ScreeningStageResult,
    LevelEstimation,
)


class SetupDetector:
    """Detects deterministic trading setup classifications without generating orders."""

    def __init__(self, config: Optional[WatchlistConfig] = None):
        self.config = config or WatchlistConfig()
        self.level_estimator = LevelEstimator(self.config)

    def detect_setup(
        self,
        symbol: str,
        price_df: pd.DataFrame,
        screening: ScreeningStageResult,
        market_regime: MarketRegimeType = MarketRegimeType.UNKNOWN,
    ) -> tuple[SetupDetail, LevelEstimation]:
        """
        Evaluate setup detectors in priority order and compute hypothetical levels.
        """
        det_ts = get_current_ist_time().isoformat()
        details = screening.stage_details
        mkt = details.get("market_metrics", {})
        trend = details.get("trend_metrics", {})
        mom = details.get("momentum_metrics", {})
        vol = details.get("volatility_metrics", {})
        liq = details.get("liquidity_metrics", {})
        rs = details.get("relative_strength_metrics", {})

        close = clean_numeric(mkt.get("close"))
        atr_14 = clean_numeric(vol.get("atr_14"))
        atr_pct = clean_numeric(vol.get("atr_pct"))
        rsi = clean_numeric(mom.get("rsi_14"))
        macd_hist = clean_numeric(mom.get("macd_histogram"))
        rvol = clean_numeric(liq.get("relative_volume"))

        sma_20 = clean_numeric(trend.get("sma_20"))
        sma_50 = clean_numeric(trend.get("sma_50"))
        sma_200 = clean_numeric(trend.get("sma_200"))
        ema_20 = clean_numeric(trend.get("ema_20"))

        rs_20d = clean_numeric(rs.get("rs_20d"))
        bb_pct_b = clean_numeric(vol.get("bollinger_percent_b"))

        # Prior N-day historical resistance STRICTLY excluding any future bars
        # Use sessions [-(lookback+1) : -1] so we compare latest session against prior highs
        lookback = min(self.config.breakout_lookback, max(1, len(price_df) - 1))
        prior_window = price_df.iloc[-(lookback + 1):-1] if len(price_df) > 1 else price_df
        prior_resistance = clean_numeric(prior_window["high"].max()) if not prior_window.empty else None

        candidates: List[tuple[SetupType, float, List[str], Dict[str, Any], str, str, Optional[str], Optional[float]]] = []

        # ------------------------------------------------------------------
        # 1. BREAKOUT CANDIDATE
        # ------------------------------------------------------------------
        if close is not None and prior_resistance is not None and prior_resistance > 0:
            dist_to_res_pct = ((close / prior_resistance) - 1.0) * 100.0
            near_or_above_res = dist_to_res_pct >= -self.config.breakout_proximity_pct
            vol_confirm = (rvol is not None and rvol >= self.config.breakout_min_rvol)
            trend_ok = bool(trend.get("close_above_sma50")) or (macd_hist is not None and macd_hist > 0)

            if near_or_above_res and vol_confirm and trend_ok:
                quality = 65.0
                if dist_to_res_pct >= 0.0:
                    quality += 15.0  # Confirmed close above prior resistance
                if rvol is not None and rvol >= 1.5:
                    quality += 10.0
                if rs_20d is not None and rs_20d > 0:
                    quality += 10.0
                quality = min(100.0, quality)

                facts = [
                    f"Latest close ₹{close:.2f} vs {lookback}-day prior resistance ₹{prior_resistance:.2f} ({dist_to_res_pct:+.2f}%)",
                    f"Relative volume expanding at {rvol:.2f}x 20-day average" if rvol else "Volume expansion confirmed",
                ]
                if rs_20d is not None:
                    facts.append(f"20-day relative strength vs benchmark: {rs_20d:+.2f}%")

                trigger = f"Sustained hold or opening strength above ₹{max(close, prior_resistance):.2f} with above-average volume"
                invalidation = f"Failed breakout close back below ₹{prior_resistance - (0.5 * atr_14 if atr_14 else prior_resistance * 0.02):.2f}"
                entry_zone = f"₹{min(close, prior_resistance):.2f} - ₹{max(close, prior_resistance) * 1.005:.2f}"

                candidates.append((
                    SetupType.BREAKOUT,
                    quality,
                    facts,
                    {"prior_resistance": round(prior_resistance, 2), "dist_to_resistance_pct": round(dist_to_res_pct, 2), "rvol": rvol},
                    trigger,
                    invalidation,
                    entry_zone,
                    prior_resistance,
                ))

        # ------------------------------------------------------------------
        # 2. TREND CONTINUATION CANDIDATE
        # ------------------------------------------------------------------
        c_gt_20 = bool(trend.get("close_above_sma20"))
        c_gt_50 = bool(trend.get("close_above_sma50"))
        c_gt_200 = bool(trend.get("close_above_sma200")) if sma_200 is not None else True
        s20_gt_50 = bool(trend.get("sma20_above_sma50"))

        if c_gt_20 and c_gt_50 and s20_gt_50 and (rsi is not None and 48.0 <= rsi <= 72.0):
            if (rs_20d is None or rs_20d > -1.0) and (macd_hist is None or macd_hist >= -0.5):
                quality = 65.0
                if c_gt_200:
                    quality += 10.0
                if rs_20d is not None and rs_20d > 2.0:
                    quality += 10.0
                if 52.0 <= rsi <= 65.0:
                    quality += 10.0
                if rvol is not None and rvol >= 1.0:
                    quality += 5.0
                quality = min(100.0, quality)

                facts = [
                    f"Aligned uptrend: Close (₹{close:.2f}) > SMA20 (₹{sma_20:.2f}) > SMA50 (₹{sma_50:.2f})",
                    f"Constructive RSI(14) at {rsi:.1f} within controlled trend band",
                ]
                if rs_20d is not None:
                    facts.append(f"Relative strength 20d: {rs_20d:+.2f}% vs benchmark")

                trigger = f"Continuation above prior session close ₹{close:.2f} respecting SMA20 support"
                invalidation = f"Close below SMA20 (₹{sma_20:.2f}) or structural break under SMA50"
                entry_zone = f"₹{sma_20:.2f} - ₹{close * 1.005:.2f}" if sma_20 else f"₹{close:.2f}"

                candidates.append((
                    SetupType.TREND_CONTINUATION,
                    quality,
                    facts,
                    {"sma_20": sma_20, "sma_50": sma_50, "rsi_14": rsi, "rs_20d": rs_20d},
                    trigger,
                    invalidation,
                    entry_zone,
                    None,
                ))

        # ------------------------------------------------------------------
        # 3. PULLBACK CANDIDATE
        # ------------------------------------------------------------------
        if c_gt_50 and s20_gt_50 and close is not None and (sma_20 is not None or ema_20 is not None):
            ref_ma = ema_20 if ema_20 is not None else sma_20
            ma_dist_pct = abs((close / ref_ma) - 1.0) * 100.0 if ref_ma and ref_ma > 0 else 99.0
            near_ma = ma_dist_pct <= self.config.pullback_ma_proximity_pct
            rsi_cooled = (rsi is not None and self.config.pullback_rsi_low <= rsi <= self.config.pullback_rsi_high)

            if near_ma and rsi_cooled:
                quality = 65.0
                if c_gt_200:
                    quality += 15.0
                if ma_dist_pct <= 1.5:
                    quality += 10.0
                if rs_20d is not None and rs_20d > 0:
                    quality += 10.0
                quality = min(100.0, quality)

                facts = [
                    f"Primary uptrend intact above SMA50 (₹{sma_50:.2f}) with SMA20 > SMA50",
                    f"Controlled pullback within {ma_dist_pct:.2f}% of 20-period MA (₹{ref_ma:.2f})",
                    f"RSI(14) cooled to {rsi:.1f} without trend breakdown",
                ]
                trigger = f"Reversal stabilization / higher high above ₹{close:.2f} near MA support ₹{ref_ma:.2f}"
                invalidation = f"Decisive breakdown below SMA50 (₹{sma_50:.2f})"
                entry_zone = f"₹{min(close, ref_ma):.2f} - ₹{max(close, ref_ma) * 1.005:.2f}"

                candidates.append((
                    SetupType.PULLBACK,
                    quality,
                    facts,
                    {"ref_ma": round(ref_ma, 2), "ma_dist_pct": round(ma_dist_pct, 2), "rsi_14": rsi},
                    trigger,
                    invalidation,
                    entry_zone,
                    None,
                ))

        # ------------------------------------------------------------------
        # 4. MEAN-REVERSION CANDIDATE
        # ------------------------------------------------------------------
        mr_allowed = not (
            self.config.disable_mean_reversion_in_bearish
            and market_regime in {MarketRegimeType.BEARISH, MarketRegimeType.HIGH_VOLATILITY}
        )
        if mr_allowed and close is not None:
            is_oversold_rsi = (rsi is not None and rsi <= self.config.mean_reversion_rsi_low)
            is_oversold_bb = (bb_pct_b is not None and bb_pct_b <= self.config.mean_reversion_bb_pct_b_low)
            vol_acceptable = (atr_pct is None or atr_pct <= self.config.max_atr_pct)

            if (is_oversold_rsi or is_oversold_bb) and vol_acceptable:
                quality = 55.0
                if is_oversold_rsi and is_oversold_bb:
                    quality += 20.0
                if c_gt_200:
                    quality += 10.0  # Higher probability bounce in long-term uptrend
                quality = min(100.0, quality)

                facts = []
                if is_oversold_rsi:
                    facts.append(f"Oversold RSI(14) at {rsi:.1f} (<= {self.config.mean_reversion_rsi_low})")
                if is_oversold_bb:
                    facts.append(f"Extended near lower Bollinger Band (%B: {bb_pct_b:.2f})")

                trigger = f"Bullish reversal candle or reclaim above ₹{close:.2f} targeting mean reversion toward SMA20"
                invalidation = f"Continued momentum breakdown below recent swing low"
                entry_zone = f"₹{close * 0.995:.2f} - ₹{close * 1.005:.2f}"

                candidates.append((
                    SetupType.MEAN_REVERSION,
                    quality,
                    facts,
                    {"rsi_14": rsi, "bollinger_percent_b": bb_pct_b},
                    trigger,
                    invalidation,
                    entry_zone,
                    None,
                ))

        # Select highest-quality detected setup or NO_SETUP
        if not candidates:
            setup_detail = SetupDetail(
                setup_type=SetupType.NO_SETUP,
                setup_quality=0.0,
                observed_facts=[
                    f"Latest close ₹{close:.2f}" if close else "Close N/A",
                    f"Trend: {trend.get('trend_classification', 'UNKNOWN')}, RSI(14): {rsi}" if rsi else "Insufficient alignment for structured setup",
                ],
                calculated_metrics={"rsi_14": rsi, "atr_pct": atr_pct, "rs_20d": rs_20d},
                trigger_condition="None — no actionable setup criteria met",
                invalidation_condition="N/A",
                detection_timestamp=det_ts,
                is_hypothetical=True,
            )
            levels = self.level_estimator.estimate_levels(price_df, atr_14, SetupType.NO_SETUP)
            return setup_detail, levels

        # Choose top setup by setup quality (deterministic tie-break via enum priority order)
        best = max(candidates, key=lambda c: c[1])
        s_type, s_qual, facts, calc_metrics, trigger, invalidation, entry_zone, res_lvl = best

        levels = self.level_estimator.estimate_levels(
            price_df=price_df,
            atr_14=atr_14,
            setup_type=s_type,
            resistance_level=res_lvl,
        )

        setup_detail = SetupDetail(
            setup_type=s_type,
            setup_quality=round(s_qual, 2),
            observed_facts=facts,
            calculated_metrics=calc_metrics,
            trigger_condition=trigger,
            invalidation_condition=levels.invalidation_condition or invalidation,
            potential_entry_zone=entry_zone,
            hypothetical_stop_reference=levels.hypothetical_stop,
            hypothetical_target_reference=levels.hypothetical_target,
            risk_reward_estimate=levels.risk_reward_ratio,
            detection_timestamp=det_ts,
            is_hypothetical=True,
        )
        return setup_detail, levels

