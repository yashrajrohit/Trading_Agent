"""
Momentum Scorer for Stock Scanner.
Evaluates RSI(14), MACD(12,26,9) line/signal/histogram/crossovers, and ROC(10/20).
Allocates up to 30 raw points (30% total portfolio weight).
"""

from typing import Dict, Any, List, Optional
import pandas as pd
import numpy as np

from backend.stock_scanner.scorers.base_scorer import BaseScorer
from backend.stock_scanner.schemas.scanner_schema import ComponentScore


class MomentumScorer(BaseScorer):
    """
    Quantitative scorer for price momentum and velocity.
    """

    def __init__(self, weight: float = 0.30):
        super().__init__(name="momentum", weight=weight, max_score=30.0)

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

        if indicators is None or not hasattr(indicators, "momentum") or indicators.momentum is None:
            return self.build_component_score(
                raw_score=0.0,
                max_possible=self.max_score,
                evaluated_fields=[],
                missing_fields=["rsi_14", "macd", "macd_signal", "macd_histogram", "roc_10", "roc_20"],
                positive_factors=[],
                negative_factors=["Momentum indicators unavailable"],
                sub_metrics={},
            )

        m = indicators.momentum

        # ---------------------------------------------------------------------
        # 1. RSI (14) Evaluation (Max 10 pts)
        # ---------------------------------------------------------------------
        max_possible += 10.0
        rsi = getattr(m, "rsi_14", None)
        if rsi is not None and not np.isnan(rsi):
            evaluated_fields.append("rsi_14")
            sub_metrics["rsi_14"] = round(float(rsi), 2)

            if 55.0 <= rsi <= 65.0:
                raw_score += 10.0
                positive_factors.append(f"Optimal bullish momentum in RSI (14) at {rsi:.1f} without overbought strain")
            elif 65.0 < rsi <= 70.0:
                raw_score += 8.0
                positive_factors.append(f"Strong upward momentum in RSI (14) at {rsi:.1f}")
            elif 45.0 <= rsi < 55.0:
                raw_score += 6.0
                positive_factors.append(f"Constructive neutral-to-bullish RSI (14) at {rsi:.1f}")
            elif 30.0 <= rsi < 45.0:
                raw_score += 4.0
                negative_factors.append(f"Weak momentum / consolidation in RSI (14) at {rsi:.1f}")
            elif rsi > 70.0:
                raw_score += 3.0
                negative_factors.append(f"Overextended momentum: RSI (14) at {rsi:.1f} signals short-term overbought pullback risk")
            else:  # rsi < 30.0
                raw_score += 2.0
                negative_factors.append(f"Heavily oversold: RSI (14) at {rsi:.1f} indicates strong downward pressure")
        else:
            missing_fields.append("rsi_14")

        # ---------------------------------------------------------------------
        # 2. MACD Evaluation (Max 10 pts)
        # ---------------------------------------------------------------------
        max_possible += 10.0
        macd = getattr(m, "macd", None)
        signal = getattr(m, "macd_signal", None)
        hist = getattr(m, "macd_histogram", None)
        bullish_cross = getattr(m, "macd_bullish_crossover", False)
        bearish_cross = getattr(m, "macd_bearish_crossover", False)

        macd_available = (macd is not None and not np.isnan(macd)) and (signal is not None and not np.isnan(signal))
        if macd_available:
            evaluated_fields.extend(["macd", "macd_signal"])
            sub_metrics["macd"] = round(float(macd), 3)
            sub_metrics["macd_signal"] = round(float(signal), 3)

            macd_pts = 0.0
            # Condition A: MACD line > Signal line (Bullish condition: 4 pts)
            if macd > signal:
                macd_pts += 4.0
                positive_factors.append(f"Bullish MACD: MACD ({macd:.2f}) above signal ({signal:.2f})")
            else:
                negative_factors.append(f"Bearish MACD: MACD ({macd:.2f}) below signal ({signal:.2f})")

            # Condition B: Histogram > 0 (Upward acceleration: 3 pts)
            if hist is not None and not np.isnan(hist):
                evaluated_fields.append("macd_histogram")
                sub_metrics["macd_histogram"] = round(float(hist), 3)
                if hist > 0:
                    macd_pts += 3.0
                    positive_factors.append(f"Positive MACD histogram (+{hist:.2f}) indicates expanding bullish momentum")
                else:
                    negative_factors.append(f"Negative MACD histogram ({hist:.2f}) indicates deceleration")
            else:
                missing_fields.append("macd_histogram")

            # Condition C: Bullish Crossover bonus (3 pts)
            if bullish_cross:
                macd_pts += 3.0
                positive_factors.append("Fresh bullish MACD crossover trigger active")
            elif bearish_cross:
                negative_factors.append("Recent bearish MACD crossover warning")

            raw_score += min(10.0, macd_pts)
        else:
            missing_fields.extend(["macd", "macd_signal"])

        # ---------------------------------------------------------------------
        # 3. Rate of Change (ROC) (Max 10 pts)
        # ---------------------------------------------------------------------
        max_possible += 10.0
        roc_10 = getattr(m, "roc_10", None)
        roc_20 = getattr(m, "roc_20", None)

        roc_pts = 0.0
        if roc_10 is not None and not np.isnan(roc_10):
            evaluated_fields.append("roc_10")
            sub_metrics["roc_10"] = round(float(roc_10), 2)
            if roc_10 > 2.0:
                roc_pts += 5.0
                positive_factors.append(f"Strong 10-day price velocity (ROC-10: +{roc_10:.1f}%)")
            elif roc_10 > 0.0:
                roc_pts += 3.5
                positive_factors.append(f"Positive 10-day price velocity (ROC-10: +{roc_10:.1f}%)")
            else:
                negative_factors.append(f"Negative short-term momentum (ROC-10: {roc_10:.1f}%)")
        else:
            missing_fields.append("roc_10")

        if roc_20 is not None and not np.isnan(roc_20):
            evaluated_fields.append("roc_20")
            sub_metrics["roc_20"] = round(float(roc_20), 2)
            if roc_20 > 3.0:
                roc_pts += 5.0
                positive_factors.append(f"Strong 20-day momentum trend (ROC-20: +{roc_20:.1f}%)")
            elif roc_20 > 0.0:
                roc_pts += 3.5
                positive_factors.append(f"Positive 20-day momentum (ROC-20: +{roc_20:.1f}%)")
            else:
                negative_factors.append(f"Negative intermediate momentum (ROC-20: {roc_20:.1f}%)")
        else:
            missing_fields.append("roc_20")

        raw_score += min(10.0, roc_pts)

        return self.build_component_score(
            raw_score=raw_score,
            max_possible=max_possible,
            evaluated_fields=evaluated_fields,
            missing_fields=missing_fields,
            positive_factors=positive_factors,
            negative_factors=negative_factors,
            sub_metrics=sub_metrics,
        )

