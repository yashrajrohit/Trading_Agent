"""
Central Technical Indicator Service Module.
Definitive public interface for Technical Analysis Agent, Market Regime Agent,
Stock Scanner, Strategy Engine, and Backtesting Engine.
Provides high-performance local queries and explicit batch calculation routines.
"""

from datetime import datetime, date
from typing import List, Dict, Any, Optional, Tuple
import pandas as pd
import numpy as np

from backend.config.settings import settings
from backend.data_engine.data_service import MarketDataService
from backend.indicators.indicator_config import IndicatorConfig, DEFAULT_INDICATOR_CONFIG
from backend.indicators.indicator_calculator import IndicatorCalculator
from backend.indicators.indicator_validator import IndicatorValidator
from backend.indicators.indicator_storage import IndicatorStorage
from backend.schemas.indicator_schema import (
    StockLatestIndicatorSummary,
    TrendIndicators,
    MomentumIndicators,
    VolatilityIndicators,
    VolumeIndicators,
    PerformanceIndicators,
    IndicatorMetadata,
    IndicatorValidationReport,
    IndicatorExecutionSummary,
)
from backend.utils.logger import get_logger

logger = get_logger("indicator_service")


class IndicatorService:
    """
    Public Service Interface for technical indicators.
    Consumes historical OHLCV from MarketDataService, manages local Parquet indicator storage,
    and exposes standardized query functions.
    """

    def __init__(
        self,
        market_service: Optional[MarketDataService] = None,
        config: Optional[IndicatorConfig] = None,
        storage: Optional[IndicatorStorage] = None,
    ):
        self.market_service = market_service or MarketDataService()
        self.config = config or DEFAULT_INDICATOR_CONFIG
        self.storage = storage or IndicatorStorage()
        self.calculator = IndicatorCalculator(self.config)
        self.validator = IndicatorValidator()

    # 1. QUERIES (STRICTLY READ LOCAL PARQUET STORAGE)
    def get_historical_indicators(
        self,
        symbol: str,
        start_date: Optional[date] = None,
        end_date: Optional[date] = None,
    ) -> pd.DataFrame:
        """
        Query historical technical indicator time-series from local Parquet storage.
        Does NOT trigger external network requests or recalculation.
        """
        return self.storage.load_indicators(
            symbol=symbol,
            start_date=start_date,
            end_date=end_date,
        )

    def get_latest_indicators(self, symbol: str) -> Optional[StockLatestIndicatorSummary]:
        """
        Retrieve standardized latest-indicator snapshot for a single stock.
        """
        df = self.get_historical_indicators(symbol)
        if df.empty:
            return None

        last_row = df.iloc[-1]
        date_str = str(last_row["date"])

        # Construct Pydantic schemas safely converting NaNs to None
        def _get(col: str) -> Any:
            if col not in last_row:
                return None
            val = last_row[col]
            if pd.isna(val):
                return None
            return val

        trend = TrendIndicators(
            sma_20=_get("sma_20"),
            sma_50=_get("sma_50"),
            sma_200=_get("sma_200"),
            ema_20=_get("ema_20"),
            ema_50=_get("ema_50"),
            close_above_sma20=_get("close_above_sma20"),
            close_above_sma50=_get("close_above_sma50"),
            close_above_sma200=_get("close_above_sma200"),
            sma20_above_sma50=_get("sma20_above_sma50"),
            sma50_above_sma200=_get("sma50_above_sma200"),
            ema20_above_ema50=_get("ema20_above_ema50"),
            trend_classification=_get("trend_classification") or "INSUFFICIENT_DATA",
        )

        momentum = MomentumIndicators(
            rsi_14=_get(f"rsi_{self.config.rsi_period}"),
            rsi_classification=_get("rsi_classification") or "INSUFFICIENT_DATA",
            macd=_get("macd"),
            macd_signal=_get("macd_signal"),
            macd_histogram=_get("macd_histogram"),
            macd_bullish_crossover=bool(_get("macd_bullish_crossover") or False),
            macd_bearish_crossover=bool(_get("macd_bearish_crossover") or False),
            roc_10=_get("roc_10"),
            roc_20=_get("roc_20"),
        )

        volatility = VolatilityIndicators(
            atr_14=_get(f"atr_{self.config.atr_period}"),
            bollinger_upper=_get("bollinger_upper"),
            bollinger_middle=_get("bollinger_middle"),
            bollinger_lower=_get("bollinger_lower"),
            bollinger_bandwidth=_get("bollinger_bandwidth"),
            bollinger_percent_b=_get("bollinger_percent_b"),
            historical_volatility=_get("historical_volatility"),
        )

        volume = VolumeIndicators(
            volume_sma_20=_get(f"volume_sma_{self.config.volume_sma_period}"),
            relative_volume=_get("relative_volume"),
            volume_classification=_get("volume_classification") or "INSUFFICIENT_DATA",
            price_up_volume_up=bool(_get("price_up_volume_up") or False),
            price_down_volume_up=bool(_get("price_down_volume_up") or False),
            price_up_volume_down=bool(_get("price_up_volume_down") or False),
            price_down_volume_down=bool(_get("price_down_volume_down") or False),
        )

        performance = PerformanceIndicators(
            return_1d=_get("return_1d"),
            return_1w=_get("return_1w"),
            return_1m=_get("return_1m"),
            return_3m=_get("return_3m"),
            return_6m=_get("return_6m"),
            return_1y=_get("return_1y"),
            relative_strength_20d=_get("relative_strength_20d"),
            relative_strength_60d=_get("relative_strength_60d"),
            relative_strength_120d=_get("relative_strength_120d"),
            benchmark_start_date_20d=_get("benchmark_start_date_20d"),
            benchmark_end_date_20d=_get("benchmark_end_date_20d"),
        )

        metadata = IndicatorMetadata(
            price_basis=_get("price_basis") or self.config.price_basis,
            engine_version=_get("engine_version") or self.config.engine_version,
            configuration_version=_get("configuration_version") or self.config.config_version,
            configuration_hash=_get("config_hash") or self.config.compute_hash(),
            calculated_at=_get("calculated_at") or datetime.utcnow().isoformat(),
        )

        # Quick validation check on last row
        report = self.validator.validate_indicator_dataframe(df.tail(30), symbol=symbol)

        return StockLatestIndicatorSummary(
            symbol=symbol,
            date=date_str,
            metadata=metadata,
            trend=trend,
            momentum=momentum,
            volatility=volatility,
            volume=volume,
            performance=performance,
            data_quality=report.indicator_status,
        )

    def get_multiple_latest_indicators(
        self, symbols: Optional[List[str]] = None
    ) -> Dict[str, Optional[StockLatestIndicatorSummary]]:
        """Retrieve latest indicator summary for multiple stocks."""
        target_symbols = symbols or self.market_service.get_active_symbols()
        result: Dict[str, Optional[StockLatestIndicatorSummary]] = {}
        for s in target_symbols:
            result[s] = self.get_latest_indicators(s)
        return result

    def get_trend_indicators(self, symbol: str) -> Optional[TrendIndicators]:
        """Convenience method for Trend Analysis Agent."""
        summary = self.get_latest_indicators(symbol)
        return summary.trend if summary else None

    def get_momentum_indicators(self, symbol: str) -> Optional[MomentumIndicators]:
        """Convenience method for Momentum Analysis."""
        summary = self.get_latest_indicators(symbol)
        return summary.momentum if summary else None

    def get_volatility_indicators(self, symbol: str) -> Optional[VolatilityIndicators]:
        """Convenience method for Volatility Analysis & Sizing."""
        summary = self.get_latest_indicators(symbol)
        return summary.volatility if summary else None

    def get_volume_indicators(self, symbol: str) -> Optional[VolumeIndicators]:
        """Convenience method for Volume Profiling."""
        summary = self.get_latest_indicators(symbol)
        return summary.volume if summary else None

    def get_performance_indicators(self, symbol: str) -> Optional[PerformanceIndicators]:
        """Convenience method for Relative Strength Screening."""
        summary = self.get_latest_indicators(symbol)
        return summary.performance if summary else None

    def get_latest_crossover_events(self, symbol: str) -> Dict[str, bool]:
        """Check for active bullish/bearish MACD crossovers on the most recent completed bar."""
        summary = self.get_latest_indicators(symbol)
        if not summary:
            return {"macd_bullish_crossover": False, "macd_bearish_crossover": False}
        return {
            "macd_bullish_crossover": summary.momentum.macd_bullish_crossover,
            "macd_bearish_crossover": summary.momentum.macd_bearish_crossover,
        }

    def get_indicator_quality_report(self, symbol: str) -> IndicatorValidationReport:
        """Run full validation audit on stored indicators for a symbol."""
        df = self.get_historical_indicators(symbol)
        return self.validator.validate_indicator_dataframe(df, symbol=symbol)

    def get_calculation_status(self) -> Dict[str, Any]:
        """Return system-wide indicator status across all universe symbols."""
        symbols = self.market_service.get_active_symbols()
        total = len(symbols)
        calculated_count = 0
        missing_count = 0
        latest_dates = []

        for s in symbols:
            latest = self.storage.get_latest_indicator_date(s)
            if latest:
                calculated_count += 1
                latest_dates.append(str(latest))
            else:
                missing_count += 1

        most_recent_date = max(latest_dates) if latest_dates else None

        return {
            "engine_version": self.config.engine_version,
            "configuration_version": self.config.config_version,
            "config_hash": self.config.compute_hash(),
            "price_basis": self.config.price_basis,
            "total_universe_symbols": total,
            "calculated_symbols": calculated_count,
            "missing_symbols": missing_count,
            "latest_calculated_date": most_recent_date,
        }

    # 2. CALCULATION ENGINE (EXPLICIT REFRESH / INCREMENTAL / RECALCULATION)
    def calculate_stock_indicators(
        self,
        symbol: str,
        force_full: bool = False,
    ) -> Tuple[bool, int, str]:
        """
        Calculate indicators for a single stock using local MarketDataService OHLCV.
        Supports incremental updates: only calculates newly arrived sessions if already calculated.
        """
        try:
            # 1. Load historical price data from MarketDataService
            price_df = self.market_service.get_historical_prices(symbol)
            if price_df.empty:
                return False, 0, f"No price data available in MarketDataService for {symbol}."

            # 2. Load benchmark data (^NSEI)
            bench_df = self.market_service.get_benchmark_data()

            # 3. Check existing indicator storage
            latest_ind_date = None if force_full else self.storage.get_latest_indicator_date(symbol)

            # 4. Execute calculation
            if latest_ind_date is not None:
                # Incremental calculation
                calc_df = self.calculator.calculate_incremental_window(
                    symbol=symbol,
                    full_price_df=price_df,
                    benchmark_df=bench_df,
                    latest_stored_date=latest_ind_date,
                )
            else:
                # Full calculation
                calc_df = self.calculator.calculate_all(
                    symbol=symbol,
                    price_df=price_df,
                    benchmark_df=bench_df,
                )

            if calc_df.empty:
                return False, 0, f"Calculated indicator DataFrame is empty for {symbol}."

            # 5. Validate calculated output
            val_report = self.validator.validate_indicator_dataframe(calc_df, symbol=symbol)
            if val_report.indicator_status == "INVALID":
                logger.warning(f"Indicator validation flagged critical issues for {symbol}: {val_report.issues}")

            # 6. Save atomically into Parquet
            saved_count = self.storage.save_indicators(
                symbol=symbol,
                new_df=calc_df,
                config=self.config,
                incremental=not force_full,
            )

            return True, saved_count, f"Saved {saved_count} indicator bars (Status: {val_report.indicator_status})."
        except Exception as exc:
            err_msg = f"Failed to calculate indicators for {symbol}: {exc}"
            logger.error(err_msg, exc_info=True)
            return False, 0, err_msg

    def update_stock_indicators(self, symbol: str) -> Tuple[bool, int, str]:
        """Incremental update alias for a single stock."""
        return self.calculate_stock_indicators(symbol=symbol, force_full=False)

    def recalculate_stock_indicators(self, symbol: str) -> Tuple[bool, int, str]:
        """Full recalculation alias for a single stock."""
        return self.calculate_stock_indicators(symbol=symbol, force_full=True)

    def calculate_universe_indicators(
        self,
        force_full: bool = False,
    ) -> IndicatorExecutionSummary:
        """
        Execute indicator calculations across the entire active stock universe.
        Isolates individual stock errors to guarantee full batch completion.
        """
        symbols = self.market_service.get_active_symbols()
        total = len(symbols)
        logger.info(f"Starting indicator calculation for {total} universe symbols (force_full={force_full})...")
        start_time = datetime.utcnow()

        successful = 0
        failed = 0
        total_records = 0
        errors: List[str] = []

        bench_df = self.market_service.get_benchmark_data()
        bench_status = "Available" if not bench_df.empty else "Missing"

        for idx, sym in enumerate(symbols, 1):
            logger.debug(f"Calculating indicators [{idx}/{total}]: {sym}")
            success, count, msg = self.calculate_stock_indicators(sym, force_full=force_full)
            if success:
                successful += 1
                total_records += count
            else:
                failed += 1
                errors.append(f"{sym}: {msg}")

        duration = (datetime.utcnow() - start_time).total_seconds()

        summary = IndicatorExecutionSummary(
            task_name="UNIVERSE_INDICATOR_CALCULATION",
            universe=self.market_service.active_universe,
            total_symbols=total,
            successful=successful,
            partial=0,
            failed=failed,
            total_indicator_records=total_records,
            benchmark_processed=bench_status,
            duration_seconds=round(duration, 2),
            errors=errors,
        )

        logger.info(
            f"Indicator calculation complete: {successful}/{total} successful, "
            f"{failed} failed. Total records: {total_records} in {duration:.2f}s"
        )
        return summary

    def update_universe_indicators(self) -> IndicatorExecutionSummary:
        """Incremental update alias for entire active universe."""
        return self.calculate_universe_indicators(force_full=False)

