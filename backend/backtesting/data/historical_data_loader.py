"""
Batch Historical Data Loader & In-Memory Point-in-Time Caching Proxies
for PS-02 Event-Driven Backtesting Engine.
Reuses MarketDataService and IndicatorService without duplicating providers
and eliminates redundant Parquet/SQLite reads inside simulation event loops.
"""

from datetime import datetime, date
from typing import Dict, List, Optional, Any
import pandas as pd

from backend.data_engine.data_service import MarketDataService
from backend.indicators.indicator_service import IndicatorService
from backend.schemas.company_schema import StockSchema
from backend.utils.helpers import clean_numeric
from backend.backtesting.data.historical_universe import HistoricalUniverseProvider


class CachedMarketDataProxy:
    """
    Drop-in read-only MarketDataService proxy backed by pre-loaded DataFrames
    and HistoricalUniverseProvider, enforcing strict `<= end_date` boundaries.
    """

    def __init__(
        self,
        universe: str,
        price_cache: Dict[str, pd.DataFrame],
        benchmark_df: pd.DataFrame,
        constituent_schemas: Dict[str, StockSchema],
        universe_provider: HistoricalUniverseProvider,
    ):
        self.active_universe = universe
        self._price_cache = price_cache
        self._benchmark_df = benchmark_df
        self._constituent_schemas = constituent_schemas
        self._universe_provider = universe_provider
        self._current_as_of_date: Optional[str] = None

    def set_as_of_date(self, date_str: str) -> None:
        """Restrict constituent resolution and default queries strictly <= date_str."""
        self._current_as_of_date = date_str

    def get_constituents(self, index_name: Optional[str] = None) -> List[StockSchema]:
        if self._current_as_of_date:
            active_syms = self._universe_provider.get_constituents(self._current_as_of_date)
            return [
                self._constituent_schemas[s]
                for s in active_syms
                if s in self._constituent_schemas
            ]
        return list(self._constituent_schemas.values())

    def get_active_symbols(self) -> List[str]:
        return [c.symbol for c in self.get_constituents()]

    def get_historical_prices(
        self,
        symbol: str,
        start_date: Optional[date] = None,
        end_date: Optional[date] = None,
    ) -> pd.DataFrame:
        df = self._price_cache.get(symbol)
        if df is None or df.empty:
            return pd.DataFrame()
        cap_date = end_date.isoformat() if end_date is not None else self._current_as_of_date
        mask = pd.Series(True, index=df.index)
        if start_date is not None:
            mask &= df["date"].astype(str) >= start_date.isoformat()
        if cap_date is not None:
            mask &= df["date"].astype(str) <= cap_date
        return df[mask]

    def get_multiple_historical_prices(
        self,
        symbols: Optional[List[str]] = None,
        start_date: Optional[date] = None,
        end_date: Optional[date] = None,
    ) -> Dict[str, pd.DataFrame]:
        targets = symbols if symbols is not None else self.get_active_symbols()
        return {s: self.get_historical_prices(s, start_date=start_date, end_date=end_date) for s in targets}

    def get_benchmark_data(
        self,
        start_date: Optional[date] = None,
        end_date: Optional[date] = None,
    ) -> pd.DataFrame:
        df = self._benchmark_df
        if df is None or df.empty:
            return pd.DataFrame()
        cap_date = end_date.isoformat() if end_date is not None else self._current_as_of_date
        mask = pd.Series(True, index=df.index)
        if start_date is not None:
            mask &= df["date"].astype(str) >= start_date.isoformat()
        if cap_date is not None:
            mask &= df["date"].astype(str) <= cap_date
        return df[mask]


class CachedIndicatorProxy:
    """Drop-in read-only IndicatorService proxy backed by pre-loaded DataFrames."""

    def __init__(self, indicator_cache: Dict[str, pd.DataFrame]):
        self._indicator_cache = indicator_cache
        self._current_as_of_date: Optional[str] = None

    def set_as_of_date(self, date_str: str) -> None:
        self._current_as_of_date = date_str

    def get_historical_indicators(
        self,
        symbol: str,
        start_date: Optional[date] = None,
        end_date: Optional[date] = None,
    ) -> pd.DataFrame:
        df = self._indicator_cache.get(symbol)
        if df is None or df.empty:
            return pd.DataFrame()
        cap_date = end_date.isoformat() if end_date is not None else self._current_as_of_date
        mask = pd.Series(True, index=df.index)
        if start_date is not None:
            mask &= df["date"].astype(str) >= start_date.isoformat()
        if cap_date is not None:
            mask &= df["date"].astype(str) <= cap_date
        return df[mask]


class HistoricalDataLoader:
    """Batch loads OHLCV, indicators, benchmark, and constituent schemas once per backtest."""

    def __init__(
        self,
        market_data_service: Optional[MarketDataService] = None,
        indicator_service: Optional[IndicatorService] = None,
    ):
        self.market_data_service = market_data_service or MarketDataService()
        self.indicator_service = indicator_service or IndicatorService(market_service=self.market_data_service)

    def load_backtest_dataset(
        self,
        universe: str,
        symbols: List[str],
        warmup_start_date: str,
        end_date: str,
    ) -> Dict[str, Any]:
        """Batch-fetch prices, indicators, benchmark, and O(1) daily bar dictionary."""
        w_dt = datetime.strptime(warmup_start_date, "%Y-%m-%d").date()
        e_dt = datetime.strptime(end_date, "%Y-%m-%d").date()

        raw_prices = self.market_data_service.get_multiple_historical_prices(
            symbols=symbols, start_date=w_dt, end_date=e_dt
        )
        benchmark_df = self.market_data_service.get_benchmark_data(start_date=w_dt, end_date=e_dt)
        if not benchmark_df.empty and "date" in benchmark_df.columns:
            benchmark_df = benchmark_df.sort_values("date").drop_duplicates(subset=["date"]).reset_index(drop=True)

        price_cache: Dict[str, pd.DataFrame] = {}
        indicator_cache: Dict[str, pd.DataFrame] = {}
        bars_index: Dict[str, Dict[str, Dict[str, Any]]] = {}

        for sym in symbols:
            p_df = raw_prices.get(sym, pd.DataFrame())
            if not p_df.empty and "date" in p_df.columns:
                p_df = p_df.sort_values("date").drop_duplicates(subset=["date"]).reset_index(drop=True)
            price_cache[sym] = p_df

            # Build O(1) lookup by date string
            sym_bars: Dict[str, Dict[str, Any]] = {}
            if not p_df.empty:
                for row in p_df.to_dict("records"):
                    d_str = str(row["date"])
                    sym_bars[d_str] = {
                        "date": d_str,
                        "open": clean_numeric(row.get("open")),
                        "high": clean_numeric(row.get("high")),
                        "low": clean_numeric(row.get("low")),
                        "close": clean_numeric(row.get("close")),
                        "adj_close": clean_numeric(row.get("adj_close")),
                        "volume": clean_numeric(row.get("volume")),
                    }
            bars_index[sym] = sym_bars

            i_df = self.indicator_service.get_historical_indicators(sym, start_date=w_dt, end_date=e_dt)
            if not i_df.empty and "date" in i_df.columns:
                i_df = i_df.sort_values("date").drop_duplicates(subset=["date"]).reset_index(drop=True)
            indicator_cache[sym] = i_df

        # Load constituent master metadata
        idx_display = universe.replace("_", " ")
        consts = self.market_data_service.get_constituents(index_name=idx_display)
        if not consts:
            consts = self.market_data_service.get_constituents()
        const_map: Dict[str, StockSchema] = {c.symbol: c for c in consts}
        for sym in symbols:
            if sym not in const_map:
                const_map[sym] = StockSchema(
                    symbol=sym,
                    nse_symbol=sym.replace(".NS", ""),
                    company_name=sym,
                    is_active=True,
                )

        return {
            "price_cache": price_cache,
            "indicator_cache": indicator_cache,
            "benchmark_df": benchmark_df,
            "bars_index": bars_index,
            "constituent_schemas": const_map,
        }

