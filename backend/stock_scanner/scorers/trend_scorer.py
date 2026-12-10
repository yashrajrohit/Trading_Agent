"""
Trend Scorer for Stock Scanner.
Evaluates Moving Average positioning (SMA 20/50/200, EMA 20/50)
and composite 6-regime trend classification.
Allocates up to 20 raw points (20% total portfolio weight).
"""

from typing import Dict, Any, List, Optional
import pandas as pd
import numpy as np

from backend.stock_scanner.scorers.base_scorer import BaseScorer
from backend.stock_scanner.schemas.scanner_schema import ComponentScore


class TrendScorer(BaseScorer):
    """
    Evaluates multi-timeframe trend alignment and moving average structure.
    """

    def __init__(self, weight: float = 0.20):
        super().__init__(name="trend", weight=weight, max_score=20.0)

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

        if indicators is None or not hasattr(indicators, "trend") or indicators.trend is None:
            return self.build_component_score(
                raw_score=0.0,
                max_possible=self.max_score,
                evaluated_fields=[],
                missing_fields=["sma_20", "sma_50", "sma_200", "ema_20", "ema_50", "trend_classification"],
                positive_factors=[],
                negative_factors=["Trend indicators unavailable"],
                sub_metrics={},
            )

        t = indicators.trend

        # ---------------------------------------------------------------------
        # 1. Price vs Moving Averages (8.0 pts max)
        # ---------------------------------------------------------------------
        # Close vs SMA 20 (2.5 pts)
        max_possible += 2.5
        c_above_sma20 = getattr(t, "close_above_sma20", None)
        if c_above_sma20 is not None:
            evaluated_fields.append("close_above_sma20")
            sub_metrics["close_above_sma20"] = bool(c_above_sma20)
            if c_above_sma20:
                raw_score += 2.5
                positive_factors.append("Price trading above short-term 20-day SMA")
            else:
                negative_factors.append("Price trading below 20-day SMA")
        else:
            missing_fields.append("close_above_sma20")

        # Close vs SMA 50 (2.5 pts)
        max_possible += 2.5
        c_above_sma50 = getattr(t, "close_above_sma50", None)
        if c_above_sma50 is not None:
            evaluated_fields.append("close_above_sma50")
            sub_metrics["close_above_sma50"] = bool(c_above_sma50)
            if c_above_sma50:
                raw_score += 2.5
                positive_factors.append("Price trading above intermediate 50-day SMA")
            else:
                negative_factors.append("Price trading below 50-day SMA")
        else:
            missing_fields.append("close_above_sma50")

        # Close vs SMA 200 (3.0 pts)
        max_possible += 3.0
        c_above_sma200 = getattr(t, "close_above_sma200", None)
        if c_above_sma200 is not None:
            evaluated_fields.append("close_above_sma200")
            sub_metrics["close_above_sma200"] = bool(c_above_sma200)
            if c_above_sma200:
                raw_score += 3.0
                positive_factors.append("Price established in long-term secular bull regime above 200-day SMA")
            else:
                negative_factors.append("Price trading below 200-day SMA (bearish macro regime)")
        else:
            missing_fields.append("close_above_sma200")

        # ---------------------------------------------------------------------
        # 2. Moving Average Alignment (6.0 pts max)
        # ---------------------------------------------------------------------
        # SMA 20 > SMA 50 (2.0 pts)
        max_possible += 2.0
        sma20_gt_50 = getattr(t, "sma20_above_sma50", None)
        if sma20_gt_50 is not None:
            evaluated_fields.append("sma20_above_sma50")
            sub_metrics["sma20_above_sma50"] = bool(sma20_gt_50)
            if sma20_gt_50:
                raw_score += 2.0
                positive_factors.append("Bullish moving average alignment: SMA 20 > SMA 50")
            else:
                negative_factors.append("Bearish short-term alignment: SMA 20 < SMA 50")
        else:
            missing_fields.append("sma20_above_sma50")

        # SMA 50 > SMA 200 (Golden Cross regime: 2.0 pts)
        max_possible += 2.0
        sma50_gt_200 = getattr(t, "sma50_above_sma200", None)
        if sma50_gt_200 is not None:
            evaluated_fields.append("sma50_above_sma200")
            sub_metrics["sma50_above_sma200"] = bool(sma50_gt_200)
            if sma50_gt_200:
                raw_score += 2.0
                positive_factors.append("Golden Cross environment: SMA 50 sustained above SMA 200")
            else:
                negative_factors.append("Death Cross environment: SMA 50 below SMA 200")
        else:
            missing_fields.append("sma50_above_sma200")

        # EMA 20 > EMA 50 (Short-term exponential alignment: 2.0 pts)
        max_possible += 2.0
        ema20_gt_50 = getattr(t, "ema20_above_ema50", None)
        if ema20_gt_50 is not None:
            evaluated_fields.append("ema20_above_ema50")
            sub_metrics["ema20_above_ema50"] = bool(ema20_gt_50)
            if ema20_gt_50:
                raw_score += 2.0
                positive_factors.append("Exponential momentum alignment: EMA 20 > EMA 50")
            else:
                negative_factors.append("EMA 20 trading below EMA 50")
        else:
            missing_fields.append("ema20_above_ema50")

        # ---------------------------------------------------------------------
        # 3. Trend Classification Regime (6.0 pts max)
        # ---------------------------------------------------------------------
        max_possible += 6.0
        trend_class = getattr(t, "trend_classification", None)
        if trend_class is not None:
            evaluated_fields.append("trend_classification")
            tc_str = str(trend_class).upper()
            sub_metrics["trend_classification"] = tc_str

            if "STRONG_UPTREND" in tc_str:
                raw_score += 6.0
                positive_factors.append("Confirmed Strong Uptrend across multiple moving average timeframes")
            elif "UPTREND" in tc_str:
                raw_score += 5.0
                positive_factors.append("Confirmed Uptrend structure")
            elif "NEUTRAL" in tc_str:
                raw_score += 3.0
                positive_factors.append("Consolidation / Neutral trend regime")
            elif "DOWNTREND" in tc_str:
                raw_score += 0.5
                negative_factors.append(f"Technical Downtrend warning ({tc_str})")
            else:
                raw_score += 2.0
        else:
            missing_fields.append("trend_classification")

        return self.build_component_score(
            raw_score=raw_score,
            max_possible=max_possible,
            evaluated_fields=evaluated_fields,
            missing_fields=missing_fields,
            positive_factors=positive_factors,
            negative_factors=negative_factors,
            sub_metrics=sub_metrics,
        )

