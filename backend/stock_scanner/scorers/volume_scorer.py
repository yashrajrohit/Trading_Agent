"""
Volume & Liquidity Scorer for Stock Scanner.
Evaluates Relative Volume (RVOL 20), Volume-Price confirmations,
turnover liquidity proxy (Crores/day), and volume moving averages.
Allocates up to 15 raw points (15% total portfolio weight).
"""

from typing import Dict, Any, List, Optional
import pandas as pd
import numpy as np

from backend.stock_scanner.scorers.base_scorer import BaseScorer
from backend.stock_scanner.schemas.scanner_schema import ComponentScore


class VolumeScorer(BaseScorer):
    """
    Evaluates institutional volume participation, accumulation/distribution, and liquidity depth.
    """

    def __init__(self, weight: float = 0.15):
        super().__init__(name="volume_liquidity", weight=weight, max_score=15.0)

    def calculate(
        self,
        symbol: str,
        indicators: Optional[Any],
        fundamentals: Optional[Any] = None,
        price_df: Optional[pd.DataFrame] = None,
    ) -> ComponentScore:
        evaluated_fields = []
        missing_fields = []
        positive_factors = []
        negative_factors = []
        sub_metrics = {}

        raw_score = 0.0
        max_possible = 0.0

        if indicators is None or not hasattr(indicators, "volume") or indicators.volume is None:
            return self.build_component_score(
                raw_score=0.0,
                max_possible=self.max_score,
                evaluated_fields=[],
                missing_fields=["relative_volume", "volume_price_confirmation", "traded_value", "volume_classification"],
                positive_factors=[],
                negative_factors=["Volume indicators unavailable"],
                sub_metrics={},
            )

        v = indicators.volume

        # ---------------------------------------------------------------------
        # 1. Relative Volume (RVOL) Evaluation (5.0 pts max)
        # ---------------------------------------------------------------------
        max_possible += 5.0
        rvol = getattr(v, "relative_volume", None)
        if rvol is not None and not np.isnan(rvol):
            evaluated_fields.append("relative_volume")
            sub_metrics["relative_volume"] = round(float(rvol), 2)
            if rvol >= 1.5:
                raw_score += 5.0
                positive_factors.append(f"Strong institutional participation: RVOL at {rvol:.2f}x 20-day baseline")
            elif rvol >= 1.0:
                raw_score += 4.0
                positive_factors.append(f"Healthy above-average volume activity (RVOL: {rvol:.2f}x)")
            elif rvol >= 0.7:
                raw_score += 2.5
                positive_factors.append(f"Normal baseline volume (RVOL: {rvol:.2f}x)")
            else:
                raw_score += 1.0
                negative_factors.append(f"Subdued trading interest: low volume (RVOL: {rvol:.2f}x)")
        else:
            missing_fields.append("relative_volume")

        # ---------------------------------------------------------------------
        # 2. Volume-Price Confirmation (4.0 pts max)
        # ---------------------------------------------------------------------
        max_possible += 4.0
        up_up = getattr(v, "price_up_volume_up", False)
        down_down = getattr(v, "price_down_volume_down", False)
        up_down = getattr(v, "price_up_volume_down", False)
        down_up = getattr(v, "price_down_volume_up", False)

        evaluated_fields.append("volume_price_confirmation")
        if up_up:
            raw_score += 4.0
            sub_metrics["volume_price_behavior"] = "ACCUMULATION"
            positive_factors.append("Bullish accumulation pattern: Price advancing on expanding volume")
        elif down_down:
            raw_score += 3.0
            sub_metrics["volume_price_behavior"] = "DRY_PULLBACK"
            positive_factors.append("Constructive pullback: Price retracing on contracting/drying volume")
        elif up_down:
            raw_score += 1.5
            sub_metrics["volume_price_behavior"] = "WEAK_ADVANCE"
            negative_factors.append("Price rising on declining volume (divergence in buying conviction)")
        elif down_up:
            raw_score += 0.0
            sub_metrics["volume_price_behavior"] = "DISTRIBUTION"
            negative_factors.append("Distribution alert: Price falling on heavy volume")
        else:
            raw_score += 2.0
            sub_metrics["volume_price_behavior"] = "NEUTRAL"

        # ---------------------------------------------------------------------
        # 3. Liquidity Proxy: Traded Value (₹ Crores / day) (3.0 pts max)
        # ---------------------------------------------------------------------
        max_possible += 3.0
        if price_df is not None and not price_df.empty:
            evaluated_fields.append("traded_value_cr")
            lookback = min(20, len(price_df))
            recent = price_df.iloc[-lookback:]
            turnover_cr = float((recent["close"] * recent["volume"]).mean() / 1e7)
            sub_metrics["average_turnover_cr"] = round(turnover_cr, 2)

            if turnover_cr >= 100.0:
                raw_score += 3.0
                positive_factors.append(f"Top-tier institutional liquidity (₹{turnover_cr:.1f} Cr/day)")
            elif turnover_cr >= 25.0:
                raw_score += 2.5
                positive_factors.append(f"High daily liquidity (₹{turnover_cr:.1f} Cr/day)")
            elif turnover_cr >= 5.0:
                raw_score += 2.0
                positive_factors.append(f"Adequate liquidity for trading (₹{turnover_cr:.1f} Cr/day)")
            else:
                raw_score += 1.0
                negative_factors.append(f"Modest liquidity depth (₹{turnover_cr:.1f} Cr/day)")
        else:
            missing_fields.append("traded_value_cr")

        # ---------------------------------------------------------------------
        # 4. Volume Classification & Trend (3.0 pts max)
        # ---------------------------------------------------------------------
        max_possible += 3.0
        vol_class = getattr(v, "volume_classification", None)
        if vol_class is not None:
            evaluated_fields.append("volume_classification")
            vc_str = str(vol_class).upper()
            sub_metrics["volume_classification"] = vc_str

            if "HIGH" in vc_str or "ABOVE_AVERAGE" in vc_str:
                raw_score += 3.0
                positive_factors.append(f"Volume regime: {vc_str}")
            elif "AVERAGE" in vc_str:
                raw_score += 2.0
            else:
                raw_score += 1.0
        else:
            missing_fields.append("volume_classification")

        return self.build_component_score(
            raw_score=raw_score,
            max_possible=max_possible,
            evaluated_fields=evaluated_fields,
            missing_fields=missing_fields,
            positive_factors=positive_factors,
            negative_factors=negative_factors,
            sub_metrics=sub_metrics,
        )

