"""
Explainable Candidate Scorer for PS-02 Pre-Market Watchlist Builder.
Scores each candidate on a deterministic 0-100 scale across 6 configurable dimensions:
Trend Strength (25), Momentum (20), Relative Strength (20), Liquidity (15),
Volatility Suitability (10), and Setup Quality (10), with regime-aware adjustments.
Missing metrics contribute 0.0 to prevent artificial score inflation.
"""

from typing import Dict, Any, List, Optional
import math

from backend.utils.helpers import clean_numeric
from backend.watchlist.watchlist_config import WatchlistConfig
from backend.watchlist.schemas.watchlist_schema import (
    DimensionScore,
    ScoreBreakdown,
    SetupDetail,
    SetupType,
    ScreeningStageResult,
    MarketRegimeType,
)


class CandidateScorer:
    """Deterministic multi-dimensional candidate scorer."""

    def __init__(self, config: Optional[WatchlistConfig] = None):
        self.config = config or WatchlistConfig()

    @staticmethod
    def _clamp_0_100(val: float) -> float:
        if math.isnan(val) or math.isinf(val):
            return 0.0
        return round(max(0.0, min(100.0, val)), 2)

    def _score_trend(self, trend: Dict[str, Any]) -> DimensionScore:
        """
        Trend Strength (0-100) normalized against full 100-point rubric:
        - close > sma_20: 20 pts
        - close > sma_50: 20 pts
        - close > sma_200: 20 pts
        - sma_20 > sma_50: 15 pts
        - sma_50 > sma_200: 15 pts
        - positive 5d sma_20 slope: 10 pts
        Missing indicators yield 0 pts (no upward inflation).
        """
        pts = 0.0
        avail, missing, rationale = [], [], []

        checks = [
            ("close_above_sma20", 20.0, "Price > SMA20"),
            ("close_above_sma50", 20.0, "Price > SMA50"),
            ("close_above_sma200", 20.0, "Price > SMA200"),
            ("sma20_above_sma50", 15.0, "SMA20 > SMA50"),
            ("sma50_above_sma200", 15.0, "SMA50 > SMA200 (Golden Cross)"),
        ]
        for key, weight_pts, label in checks:
            val = trend.get(key)
            if val is None:
                missing.append(key)
            else:
                avail.append(key)
                if bool(val):
                    pts += weight_pts
                    rationale.append(label)

        slope = clean_numeric(trend.get("sma20_slope_5d_pct"))
        if slope is None:
            missing.append("sma20_slope_5d_pct")
        else:
            avail.append("sma20_slope_5d_pct")
            if slope >= 1.0:
                pts += 10.0
                rationale.append(f"Rising SMA20 slope (+{slope:.2f}%/5d)")
            elif slope > 0.0:
                pts += 6.0
                rationale.append(f"Positive SMA20 slope (+{slope:.2f}%/5d)")

        norm = self._clamp_0_100(pts)
        w = self.config.weight_trend_strength
        return DimensionScore(
            dimension="trend_strength",
            weight=w,
            raw_score_0_100=norm,
            weighted_contribution=round(norm * (w / 100.0), 2),
            available_metrics=avail,
            missing_metrics=missing,
            rationale=rationale,
        )

    def _score_momentum(self, mom: Dict[str, Any]) -> DimensionScore:
        """
        Momentum (0-100):
        - RSI(14) optimal zone [50..68]: 40 pts; [45..50) or (68..74]: 25 pts; oversold bounce [30..45): 15 pts; >75: 10 pts
        - MACD > MACD signal: 25 pts
        - MACD histogram > 0: 15 pts
        - ROC(10) > 0: 10 pts (+5 if >2%); ROC(20) > 0: 10 pts
        """
        pts = 0.0
        avail, missing, rationale = [], [], []

        rsi = clean_numeric(mom.get("rsi_14"))
        if rsi is None:
            missing.append("rsi_14")
        else:
            avail.append("rsi_14")
            if 50.0 <= rsi <= 68.0:
                pts += 40.0
                rationale.append(f"Optimal bullish RSI ({rsi:.1f})")
            elif (45.0 <= rsi < 50.0) or (68.0 < rsi <= 74.0):
                pts += 25.0
                rationale.append(f"Constructive RSI ({rsi:.1f})")
            elif 30.0 <= rsi < 45.0:
                pts += 15.0
            else:
                pts += 10.0

        macd = clean_numeric(mom.get("macd"))
        sig = clean_numeric(mom.get("macd_signal"))
        if macd is None or sig is None:
            missing.extend(["macd", "macd_signal"])
        else:
            avail.extend(["macd", "macd_signal"])
            if macd > sig:
                pts += 25.0
                rationale.append("MACD > Signal line")

        hist = clean_numeric(mom.get("macd_histogram"))
        if hist is None:
            missing.append("macd_histogram")
        else:
            avail.append("macd_histogram")
            if hist > 0:
                pts += 15.0
                rationale.append(f"Positive MACD histogram ({hist:+.2f})")

        roc10 = clean_numeric(mom.get("roc_10"))
        if roc10 is None:
            missing.append("roc_10")
        else:
            avail.append("roc_10")
            if roc10 > 2.0:
                pts += 10.0
                rationale.append(f"ROC-10 +{roc10:.1f}%")
            elif roc10 > 0:
                pts += 6.0

        roc20 = clean_numeric(mom.get("roc_20"))
        if roc20 is None:
            missing.append("roc_20")
        else:
            avail.append("roc_20")
            if roc20 > 3.0:
                pts += 10.0
                rationale.append(f"ROC-20 +{roc20:.1f}%")
            elif roc20 > 0:
                pts += 6.0

        norm = self._clamp_0_100(pts)
        w = self.config.weight_momentum
        return DimensionScore(
            dimension="momentum",
            weight=w,
            raw_score_0_100=norm,
            weighted_contribution=round(norm * (w / 100.0), 2),
            available_metrics=avail,
            missing_metrics=missing,
            rationale=rationale,
        )

    def _score_relative_strength(self, rs: Dict[str, Any]) -> DimensionScore:
        """
        Relative Strength vs Benchmark (0-100):
        - RS 20d (50 pts): >= +5% -> 50, >= +2% -> 40, > 0% -> 30, >= -2% -> 15, else 5
        - RS 60d (30 pts): >= +8% -> 30, >= +3% -> 24, > 0% -> 18, >= -3% -> 10, else 3
        - RS 5d  (20 pts): >= +2% -> 20, > 0% -> 14, >= -1.5% -> 8, else 2
        """
        pts = 0.0
        avail, missing, rationale = [], [], []

        rs20 = clean_numeric(rs.get("rs_20d"))
        if rs20 is None:
            missing.append("rs_20d")
        else:
            avail.append("rs_20d")
            if rs20 >= 5.0:
                pts += 50.0
            elif rs20 >= 2.0:
                pts += 40.0
            elif rs20 > 0.0:
                pts += 30.0
            elif rs20 >= -2.0:
                pts += 15.0
            else:
                pts += 5.0
            if rs20 > 0:
                rationale.append(f"Outperforming Nifty 50 over 20d ({rs20:+.2f}%)")

        rs60 = clean_numeric(rs.get("rs_60d"))
        if rs60 is None:
            missing.append("rs_60d")
        else:
            avail.append("rs_60d")
            if rs60 >= 8.0:
                pts += 30.0
            elif rs60 >= 3.0:
                pts += 24.0
            elif rs60 > 0.0:
                pts += 18.0
            elif rs60 >= -3.0:
                pts += 10.0
            else:
                pts += 3.0
            if rs60 > 0:
                rationale.append(f"60d RS: {rs60:+.2f}%")

        rs5 = clean_numeric(rs.get("rs_5d"))
        if rs5 is None:
            missing.append("rs_5d")
        else:
            avail.append("rs_5d")
            if rs5 >= 2.0:
                pts += 20.0
            elif rs5 > 0.0:
                pts += 14.0
            elif rs5 >= -1.5:
                pts += 8.0
            else:
                pts += 2.0

        norm = self._clamp_0_100(pts)
        w = self.config.weight_relative_strength
        return DimensionScore(
            dimension="relative_strength",
            weight=w,
            raw_score_0_100=norm,
            weighted_contribution=round(norm * (w / 100.0), 2),
            available_metrics=avail,
            missing_metrics=missing,
            rationale=rationale,
        )

    def _score_liquidity(self, liq: Dict[str, Any]) -> DimensionScore:
        """
        Liquidity & Participation (0-100):
        - Avg 20d traded value (50 pts): >= 500 Cr -> 50, >= 100 Cr -> 42, >= 25 Cr -> 32, >= 5 Cr -> 20
        - Relative volume (50 pts): >= 1.5x -> 50, >= 1.1x -> 40, >= 0.8x -> 28, else 15
        """
        pts = 0.0
        avail, missing, rationale = [], [], []

        val_cr = clean_numeric(liq.get("avg_traded_value_cr"))
        if val_cr is None:
            missing.append("avg_traded_value_cr")
        else:
            avail.append("avg_traded_value_cr")
            if val_cr >= 500.0:
                pts += 50.0
            elif val_cr >= 100.0:
                pts += 42.0
            elif val_cr >= 25.0:
                pts += 32.0
            elif val_cr >= 5.0:
                pts += 20.0
            else:
                pts += 8.0
            rationale.append(f"Avg turnover ₹{val_cr:.1f} Cr/day")

        rvol = clean_numeric(liq.get("relative_volume"))
        if rvol is None:
            missing.append("relative_volume")
        else:
            avail.append("relative_volume")
            if rvol >= 1.5:
                pts += 50.0
                rationale.append(f"Strong volume surge (RVOL {rvol:.2f}x)")
            elif rvol >= 1.1:
                pts += 40.0
                rationale.append(f"Above-average RVOL ({rvol:.2f}x)")
            elif rvol >= 0.8:
                pts += 28.0
            else:
                pts += 15.0

        norm = self._clamp_0_100(pts)
        w = self.config.weight_liquidity
        return DimensionScore(
            dimension="liquidity",
            weight=w,
            raw_score_0_100=norm,
            weighted_contribution=round(norm * (w / 100.0), 2),
            available_metrics=avail,
            missing_metrics=missing,
            rationale=rationale,
        )

    def _score_volatility(self, vol: Dict[str, Any]) -> DimensionScore:
        """
        Volatility Suitability (0-100):
        - ATR% (60 pts): Sweet spot [1.0%..2.8%] -> 60; [0.7..1.0) or (2.8..3.8] -> 42; erratic >4.5% or dead <0.5% -> 15
        - Historical Volatility (40 pts): [12%..32%] -> 40; (32%..42%] -> 25; >42% -> 12
        """
        pts = 0.0
        avail, missing, rationale = [], [], []

        atr_pct = clean_numeric(vol.get("atr_pct"))
        if atr_pct is None:
            missing.append("atr_pct")
        else:
            avail.append("atr_pct")
            if 1.0 <= atr_pct <= 2.8:
                pts += 60.0
                rationale.append(f"Ideal swing ATR% ({atr_pct:.2f}%)")
            elif (0.7 <= atr_pct < 1.0) or (2.8 < atr_pct <= 3.8):
                pts += 42.0
            elif 3.8 < atr_pct <= 4.8:
                pts += 25.0
            else:
                pts += 15.0

        hv = clean_numeric(vol.get("historical_volatility_pct"))
        if hv is None:
            missing.append("historical_volatility_pct")
        else:
            avail.append("historical_volatility_pct")
            if 12.0 <= hv <= 32.0:
                pts += 40.0
                rationale.append(f"Controlled HV20 ({hv:.1f}%)")
            elif (8.0 <= hv < 12.0) or (32.0 < hv <= 42.0):
                pts += 25.0
            else:
                pts += 12.0

        norm = self._clamp_0_100(pts)
        w = self.config.weight_volatility
        return DimensionScore(
            dimension="volatility_suitability",
            weight=w,
            raw_score_0_100=norm,
            weighted_contribution=round(norm * (w / 100.0), 2),
            available_metrics=avail,
            missing_metrics=missing,
            rationale=rationale,
        )

    def _score_setup(self, setup: SetupDetail) -> DimensionScore:
        """Setup Quality dimension directly from SetupDetector quality [0..100]."""
        norm = self._clamp_0_100(setup.setup_quality if setup.setup_type != SetupType.NO_SETUP else 0.0)
        w = self.config.weight_setup_quality
        rationale = [f"{setup.setup_type.value} (Quality: {norm:.1f}/100)"]
        return DimensionScore(
            dimension="setup_quality",
            weight=w,
            raw_score_0_100=norm,
            weighted_contribution=round(norm * (w / 100.0), 2),
            available_metrics=["setup_type", "setup_quality"],
            missing_metrics=[],
            rationale=rationale,
        )

    def score_candidate(
        self,
        symbol: str,
        screening: ScreeningStageResult,
        setup: SetupDetail,
        market_regime: MarketRegimeType = MarketRegimeType.UNKNOWN,
    ) -> ScoreBreakdown:
        """Compute normalized 0-100 score across 6 dimensions + regime adjustments."""
        details = screening.stage_details
        d_trend = self._score_trend(details.get("trend_metrics", {}))
        d_mom = self._score_momentum(details.get("momentum_metrics", {}))
        d_rs = self._score_relative_strength(details.get("relative_strength_metrics", {}))
        d_liq = self._score_liquidity(details.get("liquidity_metrics", {}))
        d_vol = self._score_volatility(details.get("volatility_metrics", {}))
        d_setup = self._score_setup(setup)

        pre_regime = self._clamp_0_100(
            d_trend.weighted_contribution
            + d_mom.weighted_contribution
            + d_rs.weighted_contribution
            + d_liq.weighted_contribution
            + d_vol.weighted_contribution
            + d_setup.weighted_contribution
        )

        # Deterministic regime-aware adjustment
        regime_adj = 0.0
        if self.config.regime_aware_scoring:
            atr_pct = clean_numeric(details.get("volatility_metrics", {}).get("atr_pct"))
            rs_20d = clean_numeric(details.get("relative_strength_metrics", {}).get("rs_20d"))

            if market_regime == MarketRegimeType.BULLISH:
                if setup.setup_type in {SetupType.TREND_CONTINUATION, SetupType.BREAKOUT}:
                    regime_adj += 3.0
            elif market_regime == MarketRegimeType.BEARISH:
                if setup.setup_type == SetupType.BREAKOUT:
                    regime_adj -= 5.0
                if rs_20d is not None and rs_20d > 4.0:
                    regime_adj += 2.0  # Relative outperformance resilience
            elif market_regime == MarketRegimeType.HIGH_VOLATILITY:
                if atr_pct is not None and atr_pct > 3.5:
                    regime_adj -= 5.0
                elif atr_pct is not None and atr_pct <= 2.2:
                    regime_adj += 2.0

        final_score = self._clamp_0_100(pre_regime + regime_adj)

        # Construct readable explanation
        top_reasons: List[str] = []
        for d in (d_trend, d_mom, d_rs, d_liq, d_setup):
            top_reasons.extend(d.rationale[:1])
        explanation = (
            f"Score {final_score:.1f}/100 ({self.config.scoring_profile} profile; "
            f"Regime={market_regime.value}, adj={regime_adj:+.1f}). Key drivers: "
            + "; ".join(top_reasons[:4])
        )

        return ScoreBreakdown(
            overall_score=final_score,
            pre_regime_score=pre_regime,
            regime_adjustment=round(regime_adj, 2),
            trend_score=d_trend.raw_score_0_100,
            momentum_score=d_mom.raw_score_0_100,
            relative_strength_score=d_rs.raw_score_0_100,
            liquidity_score=d_liq.raw_score_0_100,
            volatility_score=d_vol.raw_score_0_100,
            setup_score=d_setup.raw_score_0_100,
            dimensions={
                "trend_strength": d_trend,
                "momentum": d_mom,
                "relative_strength": d_rs,
                "liquidity": d_liq,
                "volatility_suitability": d_vol,
                "setup_quality": d_setup,
            },
            applied_weights=self.config.weights_dict,
            scoring_profile=self.config.scoring_profile,
            scoring_profile_version="v1.0",
            explanation=explanation,
        )

