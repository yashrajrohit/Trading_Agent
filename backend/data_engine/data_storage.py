"""
Storage Engine Module.
Coordinates Parquet storage for OHLCV price histories and SQLite for structured entities.
Implements safe atomic file writes and incremental Parquet file updates.
"""

from datetime import datetime, date
from pathlib import Path
from typing import Optional, List, Dict, Any
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq

from backend.config.settings import settings
from backend.database.connection import get_db_session
from backend.database.repositories import (
    StockRepository,
    FundamentalRepository,
    FinancialStatementRepository,
)
from backend.schemas.fundamental_schema import CompanyFundamentalSchema
from backend.utils.helpers import atomic_write
from backend.utils.logger import get_logger

logger = get_logger("data_storage")


class StorageEngine:
    """Manages Parquet files for price time-series and SQLite for fundamental/relational data."""

    def __init__(
        self,
        prices_dir: Optional[Path] = None,
        benchmarks_dir: Optional[Path] = None,
    ):
        self.prices_dir = prices_dir or settings.prices_dir
        self.benchmarks_dir = benchmarks_dir or settings.benchmarks_dir
        self.prices_dir.mkdir(parents=True, exist_ok=True)
        self.benchmarks_dir.mkdir(parents=True, exist_ok=True)

    def _get_parquet_path(self, symbol: str, is_benchmark: bool = False) -> Path:
        """Resolve destination path for Parquet file."""
        clean_name = symbol.replace("^", "INDEX_").replace("/", "_")
        target_dir = self.benchmarks_dir if is_benchmark else self.prices_dir
        return target_dir / f"{clean_name}.parquet"

    def get_latest_stored_date(self, symbol: str, is_benchmark: bool = False) -> Optional[date]:
        """
        Quickly check the most recent trading date stored in Parquet for a symbol.
        Returns None if file does not exist or has no records.
        """
        path = self._get_parquet_path(symbol, is_benchmark=is_benchmark)
        if not path.exists():
            return None

        try:
            # Read only the 'date' column for speed
            table = pq.read_table(path, columns=["date"])
            if table.num_rows == 0:
                return None
            df_dates = table.to_pandas()
            latest_str = df_dates["date"].max()
            return pd.to_datetime(latest_str).date()
        except Exception as exc:
            logger.warning(f"Error checking latest date for {symbol}: {exc}")
            return None

    def save_prices(
        self,
        symbol: str,
        new_df: pd.DataFrame,
        is_benchmark: bool = False,
        incremental: bool = True,
    ) -> int:
        """
        Save or merge price records into a Parquet file atomically.
        If incremental=True and file exists, merges and deduplicates by date.
        Returns total number of rows stored.
        """
        if new_df is None or new_df.empty:
            logger.debug(f"No price data to save for {symbol}.")
            return 0

        target_path = self._get_parquet_path(symbol, is_benchmark=is_benchmark)

        if incremental and target_path.exists():
            try:
                existing_df = pd.read_parquet(target_path)
                combined = pd.concat([existing_df, new_df], ignore_index=True)
                combined.drop_duplicates(subset=["date"], keep="last", inplace=True)
                combined.sort_values(by="date", ascending=True, inplace=True)
                combined.reset_index(drop=True, inplace=True)
                final_df = combined
            except Exception as e:
                logger.warning(
                    f"Failed to read existing Parquet for {symbol} ({e}). Overwriting with new data."
                )
                final_df = new_df.sort_values(by="date", ascending=True).reset_index(drop=True)
        else:
            final_df = new_df.sort_values(by="date", ascending=True).reset_index(drop=True)

        # Atomic write to Parquet
        def _write(temp_path: Path):
            final_df.to_parquet(
                temp_path,
                engine="pyarrow",
                compression="snappy",
                index=False,
            )

        atomic_write(target_path, _write)
        row_count = len(final_df)
        logger.debug(f"Saved {row_count} price records for {symbol} at {target_path}")
        return row_count

    def load_prices(
        self,
        symbol: str,
        start_date: Optional[date] = None,
        end_date: Optional[date] = None,
        is_benchmark: bool = False,
    ) -> pd.DataFrame:
        """
        Load historical price DataFrame from Parquet with optional date filtering.
        """
        target_path = self._get_parquet_path(symbol, is_benchmark=is_benchmark)
        if not target_path.exists():
            logger.debug(f"Parquet file does not exist for {symbol} at {target_path}")
            return pd.DataFrame()

        try:
            df = pd.read_parquet(target_path)
            if df.empty:
                return df

            # Filter by date range if provided
            if start_date:
                start_str = start_date.strftime("%Y-%m-%d") if isinstance(start_date, date) else str(start_date)
                df = df[df["date"] >= start_str]
            if end_date:
                end_str = end_date.strftime("%Y-%m-%d") if isinstance(end_date, date) else str(end_date)
                df = df[df["date"] <= end_str]

            return df.sort_values(by="date", ascending=True).reset_index(drop=True)
        except Exception as exc:
            logger.error(f"Error loading price Parquet for {symbol}: {exc}")
            return pd.DataFrame()

    # Relational Storage Interface
    @staticmethod
    def save_fundamentals(symbol: str, fund: CompanyFundamentalSchema, raw_info_json: Optional[str] = None) -> None:
        """Persist company fundamentals into SQLite."""
        fund_dict = fund.model_dump()
        fund_dict["raw_info_json"] = raw_info_json
        with get_db_session() as session:
            FundamentalRepository.save_fundamentals(session, symbol, fund_dict)
        logger.debug(f"Persisted fundamental snapshot for {symbol} in SQLite.")

    @staticmethod
    def load_latest_fundamentals(symbol: str) -> Optional[CompanyFundamentalSchema]:
        """Fetch most recent fundamental snapshot for a symbol from SQLite."""
        with get_db_session() as session:
            db_fund = FundamentalRepository.get_latest_fundamentals(session, symbol)
            if not db_fund:
                return None
            return CompanyFundamentalSchema.model_validate(db_fund)

    @staticmethod
    def save_financial_statements(records: List[Dict[str, Any]], is_quarterly: bool = False) -> int:
        """Persist financial statement records into SQLite."""
        with get_db_session() as session:
            return FinancialStatementRepository.save_statement_records(session, records, is_quarterly=is_quarterly)

    @staticmethod
    def load_financial_statements(
        symbol: str, statement_type: str, is_quarterly: bool = False
    ) -> List[Dict[str, Any]]:
        """Fetch financial statement items for a symbol from SQLite."""
        with get_db_session() as session:
            rows = FinancialStatementRepository.get_statements(session, symbol, statement_type, is_quarterly=is_quarterly)
            return [
                {
                    "symbol": r.symbol,
                    "statement_type": r.statement_type,
                    "period_ending": str(r.period_ending),
                    "metric_name": r.metric_name,
                    "metric_value": r.metric_value,
                    "currency": r.currency,
                    "retrieved_at": r.retrieved_at.isoformat(),
                }
                for r in rows
            ]

