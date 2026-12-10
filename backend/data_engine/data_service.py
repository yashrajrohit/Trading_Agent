"""
Data Service Module - Central Public Interface.
The definitive entrypoint for downstream AI agents (Market Regime, Technical Analysis,
Fundamental Analysis, Strategy, Portfolio) and backtesting systems.
Strictly reads from local validated storage by default without invoking external network APIs.
"""

from datetime import datetime, date
from typing import List, Dict, Any, Optional
import pandas as pd

from backend.config.settings import settings
from backend.config.stock_universe import UNIVERSE_CONFIGS
from backend.data_engine.universe_manager import StockUniverseManager
from backend.data_engine.data_storage import StorageEngine
from backend.data_engine.data_validator import DataValidator
from backend.data_engine.data_freshness import DataFreshnessManager
from backend.data_engine.price_collector import HistoricalPriceCollector
from backend.data_engine.fundamental_collector import FundamentalCollector
from backend.data_engine.financial_statement_collector import FinancialStatementCollector
from backend.database.connection import get_db_session
from backend.database.repositories import (
    StockRepository,
    FundamentalRepository,
    CollectionRunRepository,
    DataQualityRepository,
)
from backend.schemas.company_schema import StockSchema, DataQualityReportSchema
from backend.schemas.fundamental_schema import CompanyFundamentalSchema
from backend.utils.logger import get_logger

logger = get_logger("data_service")


class MarketDataService:
    """
    Central Data Service providing query interfaces and explicit refresh triggers
    for market prices, fundamentals, statements, and quality diagnostics.
    """

    def __init__(self, active_universe: Optional[str] = None):
        self.active_universe = active_universe or settings.active_universe
        self.universe_mgr = StockUniverseManager(self.active_universe)
        self.storage = StorageEngine()
        self.freshness = DataFreshnessManager(self.storage)
        self.validator = DataValidator()

        # Collectors for explicit refresh operations
        self.price_collector = HistoricalPriceCollector(self.storage)
        self.fundamental_collector = FundamentalCollector(self.storage)
        self.statement_collector = FinancialStatementCollector(self.storage)

    # 1. UNIVERSE AND CONSTITUENTS
    def get_active_universe(self) -> Dict[str, Any]:
        """
        Return the currently configured stock universe details.
        """
        config = UNIVERSE_CONFIGS.get(self.active_universe, {})
        return {
            "active_universe": self.active_universe,
            "index_name": config.get("index_name", self.active_universe),
            "benchmark": config.get("benchmark", settings.benchmark_symbol),
            "historical_period": settings.historical_period,
            "interval": settings.price_interval,
            "expected_constituents": config.get("expected_count", 50),
        }

    def get_constituents(self, index_name: Optional[str] = None) -> List[StockSchema]:
        """
        Return constituent metadata for the active universe or specified index.
        Reads from local database.
        """
        idx_name = index_name or self.universe_mgr.config["index_name"]
        with get_db_session() as session:
            stocks = StockRepository.get_active_constituents(session, idx_name)
            if not stocks:
                # If database not initialized with constituents, sync once
                logger.info(f"Constituents not present for '{idx_name}'. Syncing universe...")
                self.universe_mgr.sync_universe_to_database()
                stocks = StockRepository.get_active_constituents(session, idx_name)
            return [StockSchema.model_validate(s) for s in stocks]

    def get_active_symbols(self) -> List[str]:
        """Return list of active Yahoo Finance symbols in active universe."""
        return [c.symbol for c in self.get_constituents()]

    # 2. HISTORICAL PRICES
    def get_historical_prices(
        self,
        symbol: str,
        start_date: Optional[date] = None,
        end_date: Optional[date] = None,
    ) -> pd.DataFrame:
        """
        Fetch normalized OHLCV price DataFrame for a symbol from local Parquet storage.
        Columns: [date, symbol, open, high, low, close, adj_close, volume, adjustment_basis]
        """
        return self.storage.load_prices(
            symbol=symbol,
            start_date=start_date,
            end_date=end_date,
            is_benchmark=False,
        )

    def get_multiple_historical_prices(
        self,
        symbols: Optional[List[str]] = None,
        start_date: Optional[date] = None,
        end_date: Optional[date] = None,
    ) -> Dict[str, pd.DataFrame]:
        """
        Retrieve historical prices for multiple symbols as a dictionary of DataFrames.
        """
        target_symbols = symbols or self.get_active_symbols()
        result: Dict[str, pd.DataFrame] = {}
        for sym in target_symbols:
            df = self.get_historical_prices(sym, start_date=start_date, end_date=end_date)
            result[sym] = df
        return result

    def get_benchmark_data(
        self,
        start_date: Optional[date] = None,
        end_date: Optional[date] = None,
    ) -> pd.DataFrame:
        """
        Fetch historical price data for the benchmark index (e.g., '^NSEI') from local storage.
        """
        bench = self.universe_mgr.get_benchmark_symbol()
        return self.storage.load_prices(
            symbol=bench,
            start_date=start_date,
            end_date=end_date,
            is_benchmark=True,
        )

    def get_latest_available_price(self, symbol: str) -> Optional[Dict[str, Any]]:
        """
        Return the most recent available price bar for a given symbol from local storage.
        """
        df = self.get_historical_prices(symbol)
        if df.empty:
            return None
        last_row = df.iloc[-1]
        return {
            "symbol": symbol,
            "date": last_row["date"],
            "open": float(last_row["open"]),
            "high": float(last_row["high"]),
            "low": float(last_row["low"]),
            "close": float(last_row["close"]),
            "adj_close": float(last_row["adj_close"]),
            "volume": int(last_row["volume"]),
        }

    # 3. COMPANY FUNDAMENTALS
    def get_company_fundamentals(self, symbol: str) -> Optional[CompanyFundamentalSchema]:
        """
        Retrieve latest stored fundamental metrics snapshot for a symbol.
        """
        return self.storage.load_latest_fundamentals(symbol)

    def get_all_fundamentals(
        self, symbols: Optional[List[str]] = None
    ) -> Dict[str, Optional[CompanyFundamentalSchema]]:
        """
        Retrieve latest fundamentals for all specified symbols or entire active universe.
        """
        target_symbols = symbols or self.get_active_symbols()
        result: Dict[str, Optional[CompanyFundamentalSchema]] = {}
        for sym in target_symbols:
            result[sym] = self.get_company_fundamentals(sym)
        return result

    # 4. FINANCIAL STATEMENTS
    def get_financial_statements(
        self,
        symbol: str,
        statement_type: str,  # 'income_statement', 'balance_sheet', 'cash_flow'
        period: str = "annual",  # 'annual' or 'quarterly'
    ) -> List[Dict[str, Any]]:
        """
        Retrieve historical annual or quarterly financial statement items from SQLite.
        """
        is_quarterly = period.lower().startswith("quarter")
        return self.storage.load_financial_statements(
            symbol=symbol, statement_type=statement_type, is_quarterly=is_quarterly
        )

    # 5. DATA QUALITY AND STATUS
    def get_data_quality_report(self, symbol: str) -> DataQualityReportSchema:
        """
        Generate consolidated quality report for a symbol based on stored data.
        """
        price_df = self.get_historical_prices(symbol)
        fund = self.get_company_fundamentals(symbol)
        return self.validator.generate_symbol_quality_report(
            symbol=symbol, price_df=price_df, fundamental=fund
        )

    def get_collection_status(self) -> Dict[str, Any]:
        """
        Return system-wide data collection status, freshness summary, and recent runs.
        """
        symbols = self.get_active_symbols()
        bench = self.universe_mgr.get_benchmark_symbol()

        fresh_prices = 0
        missing_prices = 0
        stale_prices = 0

        for s in symbols:
            f = self.freshness.check_price_freshness(s)
            if f["status"] == "FRESH":
                fresh_prices += 1
            elif f["status"] == "MISSING":
                missing_prices += 1
            else:
                stale_prices += 1

        bench_freshness = self.freshness.check_price_freshness(bench, is_benchmark=True)

        with get_db_session() as session:
            recent_runs = CollectionRunRepository.get_latest_runs(session, limit=5)
            runs_summary = [
                {
                    "run_id": r.run_id,
                    "task_name": r.task_name,
                    "universe": r.universe,
                    "started_at": r.started_at.isoformat(),
                    "duration_seconds": r.duration_seconds,
                    "status": r.status,
                    "records_count": r.records_count,
                }
                for r in recent_runs
            ]

        return {
            "active_universe": self.active_universe,
            "total_constituents": len(symbols),
            "price_data": {
                "fresh": fresh_prices,
                "stale_or_behind": stale_prices,
                "missing": missing_prices,
            },
            "benchmark": {
                "symbol": bench,
                "freshness": bench_freshness,
            },
            "recent_runs": runs_summary,
        }

    # 6. EXPLICIT REFRESH OPERATIONS
    def refresh_prices(self, symbols: Optional[List[str]] = None, force_full: bool = False) -> Dict[str, Any]:
        """Explicitly download and update price data from Yahoo Finance."""
        target_symbols = symbols or self.get_active_symbols()
        logger.info(f"Triggered explicit price refresh for {len(target_symbols)} symbols...")
        # Collect benchmark first
        self.price_collector.collect_benchmark_price(force_full=force_full)
        # Collect stocks
        return self.price_collector.collect_batch_symbols(target_symbols, force_full=force_full)

    def refresh_fundamentals(self, symbols: Optional[List[str]] = None, force: bool = False) -> Dict[str, Any]:
        """Explicitly fetch and update company fundamentals."""
        target_symbols = symbols or self.get_active_symbols()
        logger.info(f"Triggered explicit fundamentals refresh for {len(target_symbols)} symbols...")
        return self.fundamental_collector.collect_batch_fundamentals(target_symbols, force=force)

    def refresh_financial_statements(
        self,
        symbols: Optional[List[str]] = None,
        collect_annual: bool = True,
        collect_quarterly: bool = True,
    ) -> Dict[str, Any]:
        """Explicitly fetch and update annual and quarterly statements."""
        target_symbols = symbols or self.get_active_symbols()
        logger.info(f"Triggered explicit financial statements refresh for {len(target_symbols)} symbols...")
        return self.statement_collector.collect_batch_statements(
            target_symbols, collect_annual=collect_annual, collect_quarterly=collect_quarterly
        )

    def refresh_all_data(self, universe: Optional[str] = None, force_full: bool = False) -> Dict[str, Any]:
        """
        Execute full pipeline: Universe Sync -> Benchmark -> Prices -> Fundamentals -> Statements.
        """
        logger.info(f"Executing full data refresh for universe: {self.active_universe}")
        run_id = f"run_{datetime.utcnow().strftime('%Y%m%d_%H%M%S')}"

        # 1. Sync universe
        u_info = self.universe_mgr.sync_universe_to_database()
        symbols = u_info["symbols"]

        with get_db_session() as session:
            CollectionRunRepository.start_run(
                session=session,
                run_id=run_id,
                task_name="FETCH_ALL_DATA",
                universe=self.active_universe,
                total_symbols=len(symbols),
            )

        # 2. Benchmark & Prices
        self.price_collector.collect_benchmark_price(force_full=force_full)
        price_summary = self.price_collector.collect_batch_symbols(symbols, force_full=force_full)

        # 3. Fundamentals
        fund_summary = self.fundamental_collector.collect_batch_fundamentals(symbols, force=force_full)

        # 4. Statements
        stmt_summary = self.statement_collector.collect_batch_statements(symbols)

        # Finish run log
        total_records = price_summary["records_count"] + fund_summary["records_count"] + stmt_summary["records_count"]
        with get_db_session() as session:
            CollectionRunRepository.finish_run(
                session=session,
                run_id=run_id,
                successful=price_summary["successful"],
                partial=0,
                failed=price_summary["failed"],
                records_count=total_records,
                status="COMPLETED" if price_summary["failed"] == 0 else "PARTIAL_SUCCESS",
            )

        return {
            "run_id": run_id,
            "universe": self.active_universe,
            "prices": price_summary,
            "fundamentals": fund_summary,
            "statements": stmt_summary,
        }

