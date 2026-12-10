"""
Indicator Calculation Engine Module.
Orchestrates trend, momentum, volatility, volume, and performance indicators across
historical time-series with strict price-adjustment consistency and lookahead bias prevention.
"""

from datetime import datetime, date, timedelta
from typing import Optional, Tuple, Dict, Any
import pandas as pd
import numpy as np

from backend.indicators.indicator_config import IndicatorConfig, DEFAULT_INDICATOR_CONFIG
from backend.indicators.trend import calculate_trend_indicators
from backend.indicators.momentum import calculate_momentum_indicators
from backend.indicators.volatility import calculate_volatility_indicators
from backend.indicators.volume import calculate_volume_indicators
from backend.indicators.performance import calculate_performance_indicators
from backend.indicators.indicator_registry import get_minimum_required_observations
from backend.utils.helpers import is_market_closed_now, get_current_ist_time
from backend.utils.logger import get_logger

logger = get_logger("indicator_calculator")


class IndicatorCalculator:
    """Calculates all technical indicators on standardized price DataFrames."""

    def __init__(self, config: Optional[IndicatorConfig] = None):
        self.config = config or DEFAULT_INDICATOR_CONFIG

    def prepare_adjusted_price_dataframe(self, df: pd.DataFrame) -> pd.DataFrame:
        """
        Prepare mathematically consistent price dataset according to configured price_basis.
        If 'adjusted': scales Open, High, Low by (Adj Close / Close) ratio so all OHLC
        components are on the identical split/dividend-adjusted price basis.
        """
        calc_df = df.copy()

        # Validate required columns
        for col in ["date", "open", "high", "low", "close", "volume"]:
            if col not in calc_df.columns:
                raise ValueError(f"Missing required price column '{col}' for indicator calculation.")

        calc_df.sort_values(by="date", ascending=True, inplace=True)
        calc_df.reset_index(drop=True, inplace=True)

        if self.config.price_basis == "adjusted" and "adj_close" in calc_df.columns:
            close = calc_df["close"].astype(float)
            adj_close = calc_df["adj_close"].astype(float)

            # Avoid division by zero
            factor = np.where(close > 0.0, adj_close / close, 1.0)

            calc_df["calc_open"] = calc_df["open"].astype(float) * factor
            calc_df["calc_high"] = calc_df["high"].astype(float) * factor
            calc_df["calc_low"] = calc_df["low"].astype(float) * factor
            calc_df["calc_close"] = adj_close
        else:
            calc_df["calc_open"] = calc_df["open"].astype(float)
            calc_df["calc_high"] = calc_df["high"].astype(float)
            calc_df["calc_low"] = calc_df["low"].astype(float)
            calc_df["calc_close"] = calc_df["close"].astype(float)

        calc_df["calc_volume"] = calc_df["volume"].astype(float)
        return calc_df

    def calculate_all(
        self,
        symbol: str,
        price_df: pd.DataFrame,
        benchmark_df: Optional[pd.DataFrame] = None,
    ) -> pd.DataFrame:
        """
        Execute full technical indicator calculation pipeline for a symbol.
        Returns a single unified DataFrame indexed chronologically by date.
        """
        if price_df is None or price_df.empty:
            logger.warning(f"Empty price DataFrame provided for {symbol}.")
            return pd.DataFrame()

        # Prepare price dataset
        df = self.prepare_adjusted_price_dataframe(price_df)

        # 1. Trend Indicators
        trend_df = calculate_trend_indicators(
            df=df,
            price_col="calc_close",
            config=self.config,
        )

        # 2. Momentum Indicators
        momentum_df = calculate_momentum_indicators(
            df=df,
            price_col="calc_close",
            config=self.config,
        )

        # 3. Volatility Indicators
        volatility_df = calculate_volatility_indicators(
            df=df,
            high_col="calc_high",
            low_col="calc_low",
            price_col="calc_close",
            config=self.config,
        )

        # 4. Volume Indicators
        volume_df = calculate_volume_indicators(
            df=df,
            price_col="calc_close",
            volume_col="calc_volume",
            config=self.config,
        )

        # 5. Performance Indicators (Absolute and Benchmark-Relative)
        bench_prepared = None
        if benchmark_df is not None and not benchmark_df.empty:
            bench_prepared = self.prepare_adjusted_price_dataframe(benchmark_df)

        performance_df = calculate_performance_indicators(
            stock_df=df,
            benchmark_df=bench_prepared,
            price_col="calc_close",
            date_col="date",
            config=self.config,
        )

        # Combine all modules into master indicator DataFrame
        base_cols = pd.DataFrame({
            "date": df["date"],
            "symbol": symbol,
            "close": df["calc_close"],
            "volume": df["calc_volume"],
        }, index=df.index)

        combined = pd.concat([
            base_cols,
            trend_df,
            momentum_df,
            volatility_df,
            volume_df,
            performance_df,
        ], axis=1)

        combined.sort_values(by="date", ascending=True, inplace=True)
        combined.reset_index(drop=True, inplace=True)

        return combined

    def calculate_incremental_window(
        self,
        symbol: str,
        full_price_df: pd.DataFrame,
        benchmark_df: Optional[pd.DataFrame] = None,
        latest_stored_date: Optional[date] = None,
        warmup_sessions: int = 300,
    ) -> pd.DataFrame:
        """
        Calculate indicators incrementally by loading only required warm-up history.
        Preserves lookahead safety and Wilder smoothing convergence.
        """
        if full_price_df is None or full_price_df.empty:
            return pd.DataFrame()

        if latest_stored_date is None:
            # Full initial run
            return self.calculate_all(symbol, full_price_df, benchmark_df)

        # Identify index of latest stored date
        full_price_df = full_price_df.sort_values(by="date", ascending=True).reset_index(drop=True)
        date_series = pd.to_datetime(full_price_df["date"]).dt.date

        mask_upto = date_series <= latest_stored_date
        if not mask_upto.any():
            return self.calculate_all(symbol, full_price_df, benchmark_df)

        last_idx = mask_upto[mask_upto].index[-1]

        # Slicing from (last_idx - warmup_sessions) to the end
        start_idx = max(0, last_idx - warmup_sessions)
        window_prices = full_price_df.iloc[start_idx:].copy().reset_index(drop=True)

        # Calculate on this window
        calc_window = self.calculate_all(symbol, window_prices, benchmark_df)

        return calc_window

