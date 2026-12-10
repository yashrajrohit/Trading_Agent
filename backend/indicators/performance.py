"""
Price Performance & Benchmark Relative Strength Module.
Calculates session-based stock returns (1d, 1w, 1m, 3m, 6m, 1y) and strictly date-aligned
relative performance against the Nifty 50 benchmark index (^NSEI).
"""

from typing import Optional, Dict, Any, Tuple
import pandas as pd
import numpy as np

from backend.indicators.indicator_config import IndicatorConfig, DEFAULT_INDICATOR_CONFIG


def calculate_session_returns(
    series: pd.Series,
    periods: Dict[str, int],
) -> pd.DataFrame:
    """
    Calculate percentage returns across specified completed trading session windows.
    Formula: ((Close[t] / Close[t-n]) - 1) * 100
    """
    out = pd.DataFrame(index=series.index)
    prices = series.astype(float)

    for label, n in periods.items():
        shifted = prices.shift(n)
        ret = np.where(shifted > 0.0, ((prices / shifted) - 1.0) * 100.0, np.nan)
        out[f"return_{label}"] = ret

    return out


def calculate_benchmark_relative_performance(
    stock_df: pd.DataFrame,
    benchmark_df: pd.DataFrame,
    periods: Optional[list] = None,
    stock_date_col: str = "date",
    stock_price_col: str = "close",
    bench_date_col: str = "date",
    bench_price_col: str = "close",
) -> pd.DataFrame:
    """
    Calculate relative performance (Stock Return - Benchmark Return) over matched dates.

    STRICT BENCHMARK ALIGNMENT RULES:
    1. Inner join stock and benchmark on exact trading 'date'.
    2. Zero forward-filling of missing benchmark observations.
    3. Exactly matched return observation windows.
    4. Records observation start and end dates.
    """
    compare_periods = periods or [20, 60, 120]
    out = pd.DataFrame(index=stock_df.index)

    # Initialize columns
    for p in compare_periods:
        out[f"relative_strength_{p}d"] = np.nan
        out[f"benchmark_start_date_{p}d"] = None
        out[f"benchmark_end_date_{p}d"] = None

    if stock_df.empty or benchmark_df is None or benchmark_df.empty:
        return out

    # Prepare merged aligned series
    s_sub = stock_df[[stock_date_col, stock_price_col]].copy()
    s_sub.columns = ["date", "stock_close"]
    s_sub["stock_idx"] = s_sub.index

    b_sub = benchmark_df[[bench_date_col, bench_price_col]].copy()
    b_sub.columns = ["date", "bench_close"]

    # Drop any null prices or duplicates before merging
    s_sub.dropna(inplace=True)
    b_sub.dropna(inplace=True)
    s_sub.drop_duplicates(subset=["date"], keep="last", inplace=True)
    b_sub.drop_duplicates(subset=["date"], keep="last", inplace=True)

    # Strict Inner Join on Date
    merged = pd.merge(s_sub, b_sub, on="date", how="inner")
    merged.sort_values(by="date", ascending=True, inplace=True)
    merged.reset_index(drop=True, inplace=True)

    n_merged = len(merged)
    if n_merged == 0:
        return out

    s_close = merged["stock_close"].values
    b_close = merged["bench_close"].values
    dates = merged["date"].values
    orig_indices = merged["stock_idx"].values

    for p in compare_periods:
        if n_merged <= p:
            continue

        rs_arr = np.full(n_merged, np.nan, dtype=np.float64)
        start_dates = [None] * n_merged
        end_dates = [None] * n_merged

        for i in range(p, n_merged):
            s_prev = s_close[i - p]
            s_curr = s_close[i]
            b_prev = b_close[i - p]
            b_curr = b_close[i]

            if s_prev > 0 and b_prev > 0:
                s_ret = ((s_curr / s_prev) - 1.0) * 100.0
                b_ret = ((b_curr / b_prev) - 1.0) * 100.0
                rs_arr[i] = s_ret - b_ret
                start_dates[i] = str(dates[i - p])
                end_dates[i] = str(dates[i])

        # Map back to original stock_df index
        out.loc[orig_indices, f"relative_strength_{p}d"] = rs_arr
        out.loc[orig_indices, f"benchmark_start_date_{p}d"] = start_dates
        out.loc[orig_indices, f"benchmark_end_date_{p}d"] = end_dates

    return out


def calculate_performance_indicators(
    stock_df: pd.DataFrame,
    benchmark_df: Optional[pd.DataFrame] = None,
    price_col: str = "close",
    date_col: str = "date",
    config: Optional[IndicatorConfig] = None,
) -> pd.DataFrame:
    """Calculate absolute and benchmark-relative performance indicators."""
    cfg = config or DEFAULT_INDICATOR_CONFIG
    closes = stock_df[price_col].astype(float)

    # Absolute Session Returns
    returns_df = calculate_session_returns(closes, periods=cfg.return_periods)

    # Benchmark Relative Performance
    if benchmark_df is not None and not benchmark_df.empty:
        bench_df = calculate_benchmark_relative_performance(
            stock_df=stock_df,
            benchmark_df=benchmark_df,
            periods=cfg.benchmark_relative_periods,
            stock_date_col=date_col,
            stock_price_col=price_col,
        )
        out = pd.concat([returns_df, bench_df], axis=1)
    else:
        out = returns_df.copy()
        for p in cfg.benchmark_relative_periods:
            out[f"relative_strength_{p}d"] = np.nan
            out[f"benchmark_start_date_{p}d"] = None
            out[f"benchmark_end_date_{p}d"] = None

    return out

