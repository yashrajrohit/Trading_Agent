"""
Volatility Suitability Scorer for Stock Scanner.
Evaluates ATR percentage, Annualized Historical Volatility (20-day),
and Bollinger Bandwidth to assess trading suitability.
Allocates up to 10 raw points (10% total portfolio weight).
"""

from typing import Dict, Any, List, Optional
import pandas as pd
import numpy as np

from backend.stock_scanner.scorers.base_scorer import BaseScorer
from backend.stock_scanner.schemas.scanner_schema import ComponentScore


class VolatilityScorer(BaseScorer):
    """
    Evaluates volatility characteristics to reward healthy trading setups
    while penalizing extreme erratic risk or dead, dormant stocks.
    """

    def __init__(self, weight: float = 0.10):
        super().__init__(name="volatility", weight=weight, max_score=10.0)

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

        if indicators is None or not hasattr(indicators, "volatility") or indicators.volatility is None:
            return self.build_component_score(
                raw_score=0.0,
                max_possible=self.max_score,
                evaluated_fields=[],
                missing_fields=["atr_14", "historical_volatility", "bollinger_bandwidth"],
                positive_factors=[],
                negative_factors=["Volatility indicators unavailable"],
                sub_metrics={},
            )

        v = indicators.volatility

        # ---------------------------------------------------------------------
        # 1. ATR Percentage of Close (4.0 pts max)
        # ---------------------------------------------------------------------
        max_possible += 4.0
        atr = getattr(v, "atr_14", None)
        latest_close = None
        if price_df is not None and not price_df.empty:
            latest_close = float(price_df["close"].iloc[-1])

        if atr is not None and not np.isnan(atr) and latest_close and latest_close > 0:
            evaluated_fields.append("atr_pct")
            atr_pct = (float(atr) / latest_close) * 100.0
            sub_metrics["atr_14"] = round(float(atr), 2)
            sub_metrics["atr_pct"] = round(atr_pct, 2)

            if 1.2 <= atr_pct <= 3.0:
                raw_score += 4.0
                positive_factors.append(f"Optimal trading volatility: ATR at {atr_pct:.2f}% of price")
            elif 0.8 <= atr_pct < 1.2:
                raw_score += 3.0
                positive_factors.append(f"Low-volatility consolidation regime (ATR: {atr_pct:.2f}%)")
            elif 3.0 < atr_pct <= 4.5:
                raw_score += 2.5
                positive_factors.append(f"Active volatility environment (ATR: {atr_pct:.2f}%)")
            elif atr_pct > 4.5:
                raw_score += 1.0
                negative_factors.append(f"High volatility risk: ATR at {atr_pct:.2f}% of price")
            else:
                raw_score += 1.5
                negative_factors.append(f"Dormant price action (ATR: {atr_pct:.2f}%)")
        else:
            missing_fields.append("atr_pct")

        # ---------------------------------------------------------------------
        # 2. Annualized Historical Volatility (3.0 pts max)
        # ---------------------------------------------------------------------
        max_possible += 3.0
        hv = getattr(v, "historical_volatility", None)
        if hv is not None and not np.isnan(hv):
            evaluated_fields.append("historical_volatility")
            # In indicator calculator, historical volatility may be decimal e.g. 0.25 or percentage 25.0
            hv_pct = float(hv) * 100.0 if float(hv) < 1.0 else float(hv)
            sub_metrics["historical_volatility_pct"] = round(hv_pct, 2)

            if 15.0 <= hv_pct <= 35.0:
                raw_score += 3.0
                positive_factors.append(f"Ideal annualized historical volatility ({hv_pct:.1f}%)")
            elif 10.0 <= hv_pct < 15.0:
                raw_score += 2.5
                positive_factors.append(f"Moderate low annualized volatility ({hv_pct:.1f}%)")
            elif hv_pct > 35.0:
                raw_score += 1.0
                negative_factors.append(f"Elevated price dispersion (HV: {hv_pct:.1f}%)")
            else:
                raw_score += 1.5
        else:
            missing_fields.append("historical_volatility")

        # ---------------------------------------------------------------------
        # 3. Bollinger Bandwidth (3.0 pts max)
        # ---------------------------------------------------------------------
        max_possible += 3.0
        bw = getattr(v, "bollinger_bandwidth", None)
        if bw is not None and not np.isnan(bw):
            evaluated_fields.append("bollinger_bandwidth")
            bw_val = float(bw)
            sub_metrics["bollinger_bandwidth"] = round(bw_val, 4)

            if 0.05 <= bw_val <= 0.16:
                raw_score += 3.0
                positive_factors.append(f"Healthy Bollinger Band expansion ({bw_val:.3f})")
            elif bw_val < 0.05:
                raw_score += 2.5
                positive_factors.append(f"Bollinger Band squeeze in progress ({bw_val:.3f}), potential breakout pending")
            elif 0.16 < bw_val <= 0.25:
                raw_score += 2.0
            else:
                raw_score += 1.0
                negative_factors.append(f"Excessive band dispersion / wide range ({bw_val:.3f})")
        else:
            missing_fields.append("bollinger_bandwidth")

        return self.build_component_score(
            raw_score=raw_score,
            max_possible=max_possible,
            evaluated_fields=evaluated_fields,
            missing_fields=missing_fields,
            positive_factors=positive_factors,
            negative_factors=negative_factors,
            sub_metrics=sub_metrics,
        )

