"""
Market Regime Detector for PS-02 Pre-Market Watchlist Builder.
Provides deterministic, rule-based regime classification using Nifty 50 benchmark
technical structure, realized volatility, and constituent market breadth.
Reuses established math primitives from backend.indicators.
"""

from typing import Dict, Any, List, Optional
import pandas as pd
import numpy as np

from backend.indicators.trend import calculate_sma, calculate_ema
from backend.indicators.momentum import calculate_rsi
from backend.indicators.volatility import calculate_atr, calculate_historical_volatility
from backend.utils.helpers import clean_numeric, get_current_ist_time
from backend.watchlist.watchlist_config import WatchlistConfig
from backend.watchlist.schemas.watchlist_schema import (
    MarketRegimeType,
    MarketRegimeEvidence,
    MarketRegimeAssessment,
)


class MarketRegimeDetector:
    """Rule-based deterministic classifier for overall market regime."""

    def __init__(self, config: Optional[WatchlistConfig] = None):
        self.config = config or WatchlistConfig()

    def detect_regime(
        self,
        benchmark_df: Optional[pd.DataFrame],
        constituent_indicators: Optional[Dict[str, pd.DataFrame]] = None,
    ) -> MarketRegimeAssessment:
        """
        Classify current market regime strictly from historical benchmark data
        and constituent breadth up to cutoff date. Returns UNKNOWN if benchmark unavailable.
        """
        classified_ts = get_current_ist_time().isoformat()

        if benchmark_df is None or benchmark_df.empty or len(benchmark_df) < 20:
            return MarketRegimeAssessment(
                regime=MarketRegimeType.UNKNOWN,
                evidence=MarketRegimeEvidence(
                    benchmark_symbol=self.config.benchmark,
                    evidence_strength=0.0,
                    explanation="Benchmark data unavailable or insufficient (< 20 sessions); regime classified as UNKNOWN.",
                    classified_at=classified_ts,
                    configuration_version=self.config.config_version,
                ),
            )

        # Ensure chronological order without mutating caller DataFrame
        df = benchmark_df.sort_values("date") if "date" in benchmark_df.columns else benchmark_df
        close = df["close"].astype(float)
        high = df["high"].astype(float)
        low = df["low"].astype(float)

        latest_close = clean_numeric(close.iloc[-1])
        latest_date = str(df["date"].iloc[-1]) if "date" in df.columns else None

        if latest_close is None or latest_close <= 0:
            return MarketRegimeAssessment(
                regime=MarketRegimeType.UNKNOWN,
                evidence=MarketRegimeEvidence(
                    benchmark_symbol=self.config.benchmark,
                    latest_date=latest_date,
                    evidence_strength=0.0,
                    explanation="Invalid benchmark closing price; regime classified as UNKNOWN.",
                    classified_at=classified_ts,
                    configuration_version=self.config.config_version,
                ),
            )

        # Reuse exact indicator functions from backend.indicators
        sma_20 = clean_numeric(calculate_sma(close, 20).iloc[-1]) if len(df) >= 20 else None
        sma_50 = clean_numeric(calculate_sma(close, 50).iloc[-1]) if len(df) >= 50 else None
        sma_200 = clean_numeric(calculate_sma(close, 200).iloc[-1]) if len(df) >= 200 else None
        ema_20 = clean_numeric(calculate_ema(close, 20).iloc[-1]) if len(df) >= 20 else None
        ema_50 = clean_numeric(calculate_ema(close, 50).iloc[-1]) if len(df) >= 50 else None
        rsi_14 = clean_numeric(calculate_rsi(close, 14).iloc[-1]) if len(df) >= 15 else None
        atr_14 = clean_numeric(calculate_atr(high, low, close, 14).iloc[-1]) if len(df) >= 15 else None
        hv_20 = clean_numeric(calculate_historical_volatility(close, 20).iloc[-1]) if len(df) >= 21 else None

        atr_pct = round((atr_14 / latest_close) * 100.0, 2) if (atr_14 is not None and latest_close > 0) else None
        ret_5d = (
            round(((latest_close / float(close.iloc[-6])) - 1.0) * 100.0, 2)
            if len(df) >= 6 and float(close.iloc[-6]) > 0
            else None
        )
        ret_20d = (
            round(((latest_close / float(close.iloc[-21])) - 1.0) * 100.0, 2)
            if len(df) >= 21 and float(close.iloc[-21]) > 0
            else None
        )

        # Compute constituent market breadth if indicator snapshots provided
        breadth_sma20: Optional[float] = None
        breadth_sma50: Optional[float] = None
        breadth_mom: Optional[float] = None

        if constituent_indicators:
            c_sma20_tot, c_sma20_above = 0, 0
            c_sma50_tot, c_sma50_above = 0, 0
            c_mom_tot, c_mom_pos = 0, 0

            for sym, ind_df in constituent_indicators.items():
                if ind_df is None or ind_df.empty:
                    continue
                row = ind_df.iloc[-1]
                if "close_above_sma20" in row and pd.notna(row["close_above_sma20"]):
                    c_sma20_tot += 1
                    if bool(row["close_above_sma20"]):
                        c_sma20_above += 1
                if "close_above_sma50" in row and pd.notna(row["close_above_sma50"]):
                    c_sma50_tot += 1
                    if bool(row["close_above_sma50"]):
                        c_sma50_above += 1
                if "roc_20" in row and clean_numeric(row["roc_20"]) is not None:
                    c_mom_tot += 1
                    if float(row["roc_20"]) > 0:
                        c_mom_pos += 1

            if c_sma20_tot > 0:
                breadth_sma20 = round((c_sma20_above / c_sma20_tot) * 100.0, 1)
            if c_sma50_tot > 0:
                breadth_sma50 = round((c_sma50_above / c_sma50_tot) * 100.0, 1)
            if c_mom_tot > 0:
                breadth_mom = round((c_mom_pos / c_mom_tot) * 100.0, 1)

        # Rule-based classification
        is_high_vol = False
        if atr_pct is not None and atr_pct >= self.config.regime_high_vol_atr_pct:
            is_high_vol = True
        if hv_20 is not None and hv_20 >= self.config.regime_high_vol_hv:
            is_high_vol = True

        bull_votes = 0.0
        bear_votes = 0.0
        total_votes = 0.0
        reasons: List[str] = []

        if sma_50 is not None:
            total_votes += 1.5
            if latest_close > sma_50:
                bull_votes += 1.5
                reasons.append(f"Index close ({latest_close:.1f}) > SMA50 ({sma_50:.1f})")
            else:
                bear_votes += 1.5
                reasons.append(f"Index close ({latest_close:.1f}) < SMA50 ({sma_50:.1f})")

        if sma_200 is not None:
            total_votes += 1.5
            if latest_close > sma_200:
                bull_votes += 1.5
            else:
                bear_votes += 1.5

        if sma_20 is not None and sma_50 is not None:
            total_votes += 1.0
            if sma_20 > sma_50:
                bull_votes += 1.0
            else:
                bear_votes += 1.0

        if ema_20 is not None and ema_50 is not None:
            total_votes += 1.0
            if ema_20 > ema_50:
                bull_votes += 1.0
            else:
                bear_votes += 1.0

        if rsi_14 is not None:
            total_votes += 1.0
            if rsi_14 >= self.config.regime_rsi_bullish:
                bull_votes += 1.0
                reasons.append(f"Index RSI(14) bullish at {rsi_14:.1f}")
            elif rsi_14 <= self.config.regime_rsi_bearish:
                bear_votes += 1.0
                reasons.append(f"Index RSI(14) weak at {rsi_14:.1f}")

        if ret_20d is not None:
            total_votes += 1.0
            if ret_20d > 1.0:
                bull_votes += 1.0
            elif ret_20d < -1.0:
                bear_votes += 1.0

        if breadth_sma50 is not None:
            total_votes += 1.5
            if breadth_sma50 >= self.config.regime_breadth_bullish_pct:
                bull_votes += 1.5
                reasons.append(f"Healthy breadth: {breadth_sma50:.1f}% above SMA50")
            elif breadth_sma50 <= self.config.regime_breadth_bearish_pct:
                bear_votes += 1.5
                reasons.append(f"Weak breadth: {breadth_sma50:.1f}% above SMA50")

        bull_ratio = bull_votes / total_votes if total_votes > 0 else 0.0
        bear_ratio = bear_votes / total_votes if total_votes > 0 else 0.0

        # Sideways / compression check: close near SMA50 & neutral RSI
        near_sma50 = (abs(latest_close - sma_50) / sma_50) < 0.015 if sma_50 else False
        neutral_rsi = (self.config.regime_rsi_bearish < rsi_14 < self.config.regime_rsi_bullish) if rsi_14 else False

        if is_high_vol:
            regime = MarketRegimeType.HIGH_VOLATILITY
            strength = round(min(1.0, max(atr_pct or 0, (hv_20 or 0) / 10.0) / 3.0), 2)
            explanation = (
                f"High Volatility regime detected (ATR%: {atr_pct}%, HV20: {hv_20}%). "
                + "; ".join(reasons)
            )
        elif bull_ratio >= 0.65:
            regime = MarketRegimeType.BULLISH
            strength = round(bull_ratio, 2)
            explanation = f"Bullish trend regime ({bull_ratio*100:.0f}% bullish evidence). " + "; ".join(reasons)
        elif bear_ratio >= 0.65:
            regime = MarketRegimeType.BEARISH
            strength = round(bear_ratio, 2)
            explanation = f"Bearish trend regime ({bear_ratio*100:.0f}% bearish evidence). " + "; ".join(reasons)
        elif near_sma50 and neutral_rsi:
            regime = MarketRegimeType.SIDEWAYS
            strength = 0.65
            explanation = f"Sideways range-bound regime around SMA50 with neutral RSI ({rsi_14:.1f}). " + "; ".join(reasons)
        else:
            regime = MarketRegimeType.MIXED
            strength = round(max(bull_ratio, bear_ratio), 2)
            explanation = (
                f"Mixed transitional regime (Bullish {bull_ratio*100:.0f}% vs Bearish {bear_ratio*100:.0f}%). "
                + "; ".join(reasons)
            )

        evidence = MarketRegimeEvidence(
            benchmark_symbol=self.config.benchmark,
            latest_date=latest_date,
            benchmark_close=round(latest_close, 2),
            sma_20=round(sma_20, 2) if sma_20 is not None else None,
            sma_50=round(sma_50, 2) if sma_50 is not None else None,
            sma_200=round(sma_200, 2) if sma_200 is not None else None,
            ema_20=round(ema_20, 2) if ema_20 is not None else None,
            ema_50=round(ema_50, 2) if ema_50 is not None else None,
            rsi_14=round(rsi_14, 2) if rsi_14 is not None else None,
            atr_pct=atr_pct,
            historical_volatility=round(hv_20, 2) if hv_20 is not None else None,
            return_5d=ret_5d,
            return_20d=ret_20d,
            breadth_above_sma20_pct=breadth_sma20,
            breadth_above_sma50_pct=breadth_sma50,
            breadth_positive_momentum_pct=breadth_mom,
            evidence_strength=strength,
            explanation=explanation.strip(),
            classified_at=classified_ts,
            configuration_version=self.config.config_version,
        )

        return MarketRegimeAssessment(regime=regime, evidence=evidence)
