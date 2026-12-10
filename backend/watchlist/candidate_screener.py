"""
Candidate Screener for PS-02 Pre-Market Watchlist Builder.
Implements a deterministic 6-stage screening pipeline:
Stage A (Basic Eligibility), Stage B (Trend), Stage C (Momentum),
Stage D (Volatility), Stage E (Liquidity), and Stage F (Relative Strength).
"""

from typing import Dict, Any, List, Optional, Tuple
import pandas as pd
import numpy as np

from backend.utils.helpers import clean_numeric
from backend.watchlist.watchlist_config import WatchlistConfig
from backend.watchlist.schemas.watchlist_schema import (
    ScreeningStageResult,
    RejectionReason,
)


class CandidateScreener:
    """Multi-stage quantitative screening pipeline."""

    def __init__(self, config: Optional[WatchlistConfig] = None):
        self.config = config or WatchlistConfig()

    @staticmethod
    def _compute_aligned_relative_strength(
        price_df: pd.DataFrame,
        benchmark_df: Optional[pd.DataFrame],
        window: int,
    ) -> Optional[float]:
        """
        Compute Stock Return - Benchmark Return over `window` completed sessions
        using exact date alignment at start and end dates.
        """
        if benchmark_df is None or benchmark_df.empty or len(price_df) <= window:
            return None

        if "date" not in price_df.columns or "date" not in benchmark_df.columns:
            return None

        end_date = str(price_df["date"].iloc[-1])
        start_date = str(price_df["date"].iloc[-(window + 1)])

        s_end = clean_numeric(price_df["close"].iloc[-1])
        s_start = clean_numeric(price_df["close"].iloc[-(window + 1)])
        if s_end is None or s_start is None or s_start <= 0:
            return None

        stock_ret = ((s_end / s_start) - 1.0) * 100.0

        # Align benchmark strictly on or before start_date / end_date
        b_end_rows = benchmark_df[benchmark_df["date"] <= end_date]
        b_start_rows = benchmark_df[benchmark_df["date"] <= start_date]
        if b_end_rows.empty or b_start_rows.empty:
            return None

        b_end = clean_numeric(b_end_rows["close"].iloc[-1])
        b_start = clean_numeric(b_start_rows["close"].iloc[-1])
        if b_end is None or b_start is None or b_start <= 0:
            return None

        bench_ret = ((b_end / b_start) - 1.0) * 100.0
        return round(stock_ret - bench_ret, 2)

    def screen(
        self,
        symbol: str,
        price_df: pd.DataFrame,
        indicator_df: pd.DataFrame,
        benchmark_df: Optional[pd.DataFrame] = None,
    ) -> ScreeningStageResult:
        """Execute Stages A through F and extract structured screening metrics."""
        failed_stages: List[str] = []
        rejection_reasons: List[RejectionReason] = []
        warnings: List[str] = []

        last_price = price_df.iloc[-1]
        last_ind = indicator_df.iloc[-1]

        close = clean_numeric(last_price["close"])
        volume = clean_numeric(last_price["volume"])

        # ------------------------------------------------------------------
        # Stage A & Stage E: Basic Eligibility & Liquidity
        # ------------------------------------------------------------------
        excluded_upper = {s.strip().upper() for s in self.config.excluded_symbols}
        if symbol.strip().upper() in excluded_upper:
            failed_stages.append("Stage A: Exclusion List")
            rejection_reasons.append(RejectionReason.EXCLUDED_SYMBOL)

        if not symbol or close is None or close <= 0:
            failed_stages.append("Stage A: Price Validity")
            rejection_reasons.append(RejectionReason.INVALID_PRICE)
            return ScreeningStageResult(
                passed=False,
                failed_stages=failed_stages,
                rejection_reasons=rejection_reasons,
                warnings=warnings,
                stage_details={},
            )

        lookback_20 = price_df.tail(min(20, len(price_df)))
        avg_vol_20 = clean_numeric(lookback_20["volume"].mean()) or 0.0
        avg_traded_val_cr = clean_numeric((lookback_20["close"] * lookback_20["volume"]).mean() / 1e7) or 0.0
        recent_traded_val_cr = clean_numeric((close * (volume or 0.0)) / 1e7) or 0.0
        rvol = clean_numeric(last_ind.get("relative_volume"))
        vol_sma_20 = clean_numeric(last_ind.get("volume_sma_20"))

        if avg_vol_20 < self.config.min_daily_volume:
            failed_stages.append("Stage E: Min Daily Volume")
            rejection_reasons.append(RejectionReason.FAILED_LIQUIDITY)
        if avg_traded_val_cr < self.config.min_average_traded_value_cr:
            failed_stages.append("Stage E: Min Average Traded Value")
            rejection_reasons.append(RejectionReason.FAILED_LIQUIDITY)
        if recent_traded_val_cr < self.config.min_recent_traded_value_cr:
            failed_stages.append("Stage E: Min Recent Traded Value")
            rejection_reasons.append(RejectionReason.FAILED_LIQUIDITY)

        liquidity_metrics = {
            "latest_volume": int(volume) if volume is not None else None,
            "avg_volume_20d": round(avg_vol_20, 0),
            "volume_sma_20": round(vol_sma_20, 0) if vol_sma_20 is not None else None,
            "avg_traded_value_cr": round(avg_traded_val_cr, 2),
            "recent_traded_value_cr": round(recent_traded_val_cr, 2),
            "relative_volume": round(rvol, 2) if rvol is not None else None,
            "volume_classification": str(last_ind.get("volume_classification", "UNKNOWN")),
        }

        # ------------------------------------------------------------------
        # Stage B: Trend Screening
        # ------------------------------------------------------------------
        sma_20 = clean_numeric(last_ind.get("sma_20"))
        sma_50 = clean_numeric(last_ind.get("sma_50"))
        sma_200 = clean_numeric(last_ind.get("sma_200"))
        ema_20 = clean_numeric(last_ind.get("ema_20"))
        ema_50 = clean_numeric(last_ind.get("ema_50"))

        c_gt_sma20 = (close > sma_20) if sma_20 is not None else None
        c_gt_sma50 = (close > sma_50) if sma_50 is not None else None
        c_gt_sma200 = (close > sma_200) if sma_200 is not None else None
        sma20_gt_50 = (sma_20 > sma_50) if (sma_20 is not None and sma_50 is not None) else None
        sma50_gt_200 = (sma_50 > sma_200) if (sma_50 is not None and sma_200 is not None) else None
        ema20_gt_50 = (ema_20 > ema_50) if (ema_20 is not None and ema_50 is not None) else None

        # Compute 5-session SMA 20 slope (%)
        sma20_slope_5d = None
        if len(indicator_df) >= 6 and "sma_20" in indicator_df.columns:
            prev_sma20 = clean_numeric(indicator_df["sma_20"].iloc[-6])
            if sma_20 is not None and prev_sma20 is not None and prev_sma20 > 0:
                sma20_slope_5d = round(((sma_20 / prev_sma20) - 1.0) * 100.0, 2)

        if self.config.require_close_above_sma20 and c_gt_sma20 is False:
            failed_stages.append("Stage B: Close > SMA20")
            rejection_reasons.append(RejectionReason.FAILED_TREND_FILTER)
        if self.config.require_close_above_sma50 and c_gt_sma50 is False:
            failed_stages.append("Stage B: Close > SMA50")
            rejection_reasons.append(RejectionReason.FAILED_TREND_FILTER)
        if self.config.require_close_above_sma200 and c_gt_sma200 is False:
            failed_stages.append("Stage B: Close > SMA200")
            rejection_reasons.append(RejectionReason.FAILED_TREND_FILTER)
        if self.config.require_sma20_above_sma50 and sma20_gt_50 is False:
            failed_stages.append("Stage B: SMA20 > SMA50")
            rejection_reasons.append(RejectionReason.FAILED_TREND_FILTER)
        if self.config.require_positive_ma_slope and (sma20_slope_5d is None or sma20_slope_5d < self.config.min_ma_slope_pct):
            failed_stages.append("Stage B: MA Slope")
            rejection_reasons.append(RejectionReason.FAILED_TREND_FILTER)

        trend_metrics = {
            "sma_20": round(sma_20, 2) if sma_20 is not None else None,
            "sma_50": round(sma_50, 2) if sma_50 is not None else None,
            "sma_200": round(sma_200, 2) if sma_200 is not None else None,
            "ema_20": round(ema_20, 2) if ema_20 is not None else None,
            "ema_50": round(ema_50, 2) if ema_50 is not None else None,
            "close_above_sma20": c_gt_sma20,
            "close_above_sma50": c_gt_sma50,
            "close_above_sma200": c_gt_sma200,
            "sma20_above_sma50": sma20_gt_50,
            "sma50_above_sma200": sma50_gt_200,
            "ema20_above_ema50": ema20_gt_50,
            "sma20_slope_5d_pct": sma20_slope_5d,
            "trend_classification": str(last_ind.get("trend_classification", "UNKNOWN")),
        }

        # ------------------------------------------------------------------
        # Stage C: Momentum Screening
        # ------------------------------------------------------------------
        rsi_14 = clean_numeric(last_ind.get("rsi_14"))
        macd = clean_numeric(last_ind.get("macd"))
        macd_signal = clean_numeric(last_ind.get("macd_signal"))
        macd_hist = clean_numeric(last_ind.get("macd_histogram"))
        roc_10 = clean_numeric(last_ind.get("roc_10"))
        roc_20 = clean_numeric(last_ind.get("roc_20"))
        ret_5d = clean_numeric(last_ind.get("return_1w"))
        ret_21d = clean_numeric(last_ind.get("return_1m"))

        # Short-term acceleration: ROC 10 > ROC 20
        mom_accel = (roc_10 - roc_20) if (roc_10 is not None and roc_20 is not None) else None

        if rsi_14 is not None:
            if rsi_14 < self.config.rsi_min_filter or rsi_14 > self.config.rsi_max_filter:
                failed_stages.append(f"Stage C: RSI ({rsi_14:.1f}) out of [{self.config.rsi_min_filter}, {self.config.rsi_max_filter}]")
                rejection_reasons.append(RejectionReason.FAILED_MOMENTUM_FILTER)
            elif rsi_14 >= self.config.rsi_overbought_warning:
                warnings.append(f"Extended RSI(14) at {rsi_14:.1f} (>= {self.config.rsi_overbought_warning})")

        momentum_metrics = {
            "rsi_14": round(rsi_14, 2) if rsi_14 is not None else None,
            "macd": round(macd, 3) if macd is not None else None,
            "macd_signal": round(macd_signal, 3) if macd_signal is not None else None,
            "macd_histogram": round(macd_hist, 3) if macd_hist is not None else None,
            "macd_bullish_crossover": bool(last_ind.get("macd_bullish_crossover", False)),
            "roc_10": round(roc_10, 2) if roc_10 is not None else None,
            "roc_20": round(roc_20, 2) if roc_20 is not None else None,
            "return_5d": round(ret_5d, 2) if ret_5d is not None else None,
            "return_21d": round(ret_21d, 2) if ret_21d is not None else None,
            "momentum_acceleration": round(mom_accel, 2) if mom_accel is not None else None,
        }

        # ------------------------------------------------------------------
        # Stage D: Volatility Screening
        # ------------------------------------------------------------------
        atr_14 = clean_numeric(last_ind.get("atr_14"))
        atr_pct = round((atr_14 / close) * 100.0, 2) if (atr_14 is not None and close > 0) else None
        hv_raw = clean_numeric(last_ind.get("historical_volatility"))
        hv_pct = round(hv_raw * 100.0, 2) if (hv_raw is not None and hv_raw < 1.0) else (round(hv_raw, 2) if hv_raw is not None else None)
        bb_upper = clean_numeric(last_ind.get("bollinger_upper"))
        bb_lower = clean_numeric(last_ind.get("bollinger_lower"))
        bb_bw = clean_numeric(last_ind.get("bollinger_bandwidth"))
        bb_pct_b = clean_numeric(last_ind.get("bollinger_percent_b"))

        # Check volatility expansion / contraction (ATR vs 20-day ATR average)
        atr_expansion_ratio = None
        if "atr_14" in indicator_df.columns and len(indicator_df) >= 20 and atr_14 is not None:
            atr_mean_20 = clean_numeric(indicator_df["atr_14"].tail(20).mean())
            if atr_mean_20 and atr_mean_20 > 0:
                atr_expansion_ratio = round(atr_14 / atr_mean_20, 2)

        if atr_pct is not None:
            if atr_pct > self.config.max_atr_pct or atr_pct < self.config.min_atr_pct:
                failed_stages.append(f"Stage D: ATR% ({atr_pct:.2f}%) outside [{self.config.min_atr_pct}%, {self.config.max_atr_pct}%]")
                rejection_reasons.append(RejectionReason.FAILED_VOLATILITY_FILTER)

        if hv_pct is not None and hv_pct > self.config.max_historical_volatility:
            failed_stages.append(f"Stage D: Historical Volatility ({hv_pct:.1f}%) > {self.config.max_historical_volatility}%")
            rejection_reasons.append(RejectionReason.FAILED_VOLATILITY_FILTER)

        volatility_metrics = {
            "atr_14": round(atr_14, 2) if atr_14 is not None else None,
            "atr_pct": atr_pct,
            "historical_volatility_pct": hv_pct,
            "bollinger_upper": round(bb_upper, 2) if bb_upper is not None else None,
            "bollinger_lower": round(bb_lower, 2) if bb_lower is not None else None,
            "bollinger_bandwidth": round(bb_bw, 4) if bb_bw is not None else None,
            "bollinger_percent_b": round(bb_pct_b, 3) if bb_pct_b is not None else None,
            "atr_expansion_ratio": atr_expansion_ratio,
        }

        # ------------------------------------------------------------------
        # Stage F: Relative Strength vs Benchmark
        # ------------------------------------------------------------------
        rs_metrics: Dict[str, Any] = {}
        for win in self.config.relative_strength_windows:
            rs_val = self._compute_aligned_relative_strength(price_df, benchmark_df, win)
            rs_metrics[f"rs_{win}d"] = rs_val

        # Also preserve pre-calculated 20d/60d RS from Indicator Engine if aligned
        if "rs_20d" not in rs_metrics or rs_metrics["rs_20d"] is None:
            rs_metrics["rs_20d"] = clean_numeric(last_ind.get("relative_strength_20d"))
        if "rs_60d" not in rs_metrics or rs_metrics["rs_60d"] is None:
            rs_metrics["rs_60d"] = clean_numeric(last_ind.get("relative_strength_60d"))

        dedup_reasons = list(dict.fromkeys(rejection_reasons))
        passed = len(dedup_reasons) == 0

        return ScreeningStageResult(
            passed=passed,
            failed_stages=failed_stages,
            rejection_reasons=dedup_reasons,
            warnings=warnings,
            stage_details={
                "market_metrics": {
                    "latest_date": str(last_price["date"]),
                    "open": round(float(last_price["open"]), 2),
                    "high": round(float(last_price["high"]), 2),
                    "low": round(float(last_price["low"]), 2),
                    "close": round(close, 2),
                    "adj_close": round(float(last_price["adj_close"]), 2) if "adj_close" in last_price else round(close, 2),
                    "volume": int(volume) if volume is not None else 0,
                },
                "liquidity_metrics": liquidity_metrics,
                "trend_metrics": trend_metrics,
                "momentum_metrics": momentum_metrics,
                "volatility_metrics": volatility_metrics,
                "relative_strength_metrics": rs_metrics,
            },
        )

