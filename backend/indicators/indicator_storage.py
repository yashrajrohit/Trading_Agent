"""
Indicator Storage Module.
Provides atomic Parquet storage, incremental merge, version tracking,
and query filtering for calculated technical indicator series.
"""

from datetime import datetime, date
from pathlib import Path
from typing import Optional, List, Dict, Any
import pandas as pd
import pyarrow.parquet as pq

from backend.config.settings import settings
from backend.indicators.indicator_config import IndicatorConfig, DEFAULT_INDICATOR_CONFIG
from backend.utils.helpers import atomic_write
from backend.utils.logger import get_logger

logger = get_logger("indicator_storage")


class IndicatorStorage:
    """Manages Parquet files for technical indicator time-series with atomic write safety."""

    def __init__(self, indicators_dir: Optional[Path] = None):
        self.indicators_dir = indicators_dir or (settings.data_dir / "indicators")
        self.indicators_dir.mkdir(parents=True, exist_ok=True)

    def _get_parquet_path(self, symbol: str) -> Path:
        """Resolve Parquet file destination path for a given symbol."""
        clean_name = symbol.replace("^", "INDEX_").replace("/", "_")
        return self.indicators_dir / f"{clean_name}.parquet"

    def get_latest_indicator_date(self, symbol: str) -> Optional[date]:
        """
        Check the most recent date stored in indicator Parquet for a symbol.
        Returns None if file does not exist or is empty.
        """
        path = self._get_parquet_path(symbol)
        if not path.exists():
            return None

        try:
            table = pq.read_table(path, columns=["date"])
            if table.num_rows == 0:
                return None
            df_dates = table.to_pandas()
            latest_str = df_dates["date"].max()
            return pd.to_datetime(latest_str).date()
        except Exception as exc:
            logger.warning(f"Error checking latest indicator date for {symbol}: {exc}")
            return None

    def get_stored_config_hash(self, symbol: str) -> Optional[str]:
        """Retrieve the configuration hash of existing stored calculations."""
        path = self._get_parquet_path(symbol)
        if not path.exists():
            return None

        try:
            table = pq.read_table(path, columns=["config_hash"])
            if table.num_rows == 0:
                return None
            df_hashes = table.to_pandas()
            return str(df_hashes["config_hash"].iloc[-1])
        except Exception:
            return None

    def save_indicators(
        self,
        symbol: str,
        new_df: pd.DataFrame,
        config: Optional[IndicatorConfig] = None,
        incremental: bool = True,
    ) -> int:
        """
        Persist or merge calculated indicators into a Parquet file atomically.
        Embeds configuration version and calculation timestamp.
        """
        if new_df is None or new_df.empty:
            logger.debug(f"No indicators to save for {symbol}.")
            return 0

        cfg = config or DEFAULT_INDICATOR_CONFIG
        target_path = self._get_parquet_path(symbol)

        df_to_save = new_df.copy()
        now_str = datetime.utcnow().isoformat()

        # Add/update metadata columns
        df_to_save["symbol"] = symbol
        df_to_save["engine_version"] = cfg.engine_version
        df_to_save["config_version"] = cfg.config_version
        df_to_save["config_hash"] = cfg.compute_hash()
        df_to_save["price_basis"] = cfg.price_basis
        df_to_save["calculated_at"] = now_str

        if incremental and target_path.exists():
            try:
                # Check if stored configuration hash matches current config hash
                stored_hash = self.get_stored_config_hash(symbol)
                if stored_hash and stored_hash != cfg.compute_hash():
                    logger.warning(
                        f"Configuration hash mismatch for {symbol} ({stored_hash} != {cfg.compute_hash()}). "
                        f"Triggering full recalculation overwrite to avoid mixing parameters."
                    )
                    final_df = df_to_save.sort_values(by="date", ascending=True).reset_index(drop=True)
                else:
                    existing_df = pd.read_parquet(target_path)
                    combined = pd.concat([existing_df, df_to_save], ignore_index=True)
                    combined.drop_duplicates(subset=["date"], keep="last", inplace=True)
                    combined.sort_values(by="date", ascending=True, inplace=True)
                    combined.reset_index(drop=True, inplace=True)
                    final_df = combined
            except Exception as e:
                logger.warning(
                    f"Failed to merge existing indicator Parquet for {symbol} ({e}). Overwriting with new data."
                )
                final_df = df_to_save.sort_values(by="date", ascending=True).reset_index(drop=True)
        else:
            final_df = df_to_save.sort_values(by="date", ascending=True).reset_index(drop=True)

        # Atomic write
        def _write(temp_path: Path):
            final_df.to_parquet(
                temp_path,
                engine="pyarrow",
                compression="snappy",
                index=False,
            )

        atomic_write(target_path, _write)
        row_count = len(final_df)
        logger.debug(f"Saved {row_count} indicator records for {symbol} at {target_path}")
        return row_count

    def load_indicators(
        self,
        symbol: str,
        start_date: Optional[date] = None,
        end_date: Optional[date] = None,
    ) -> pd.DataFrame:
        """
        Load historical indicators from Parquet with optional date filtering.
        """
        target_path = self._get_parquet_path(symbol)
        if not target_path.exists():
            logger.debug(f"Indicator Parquet file does not exist for {symbol} at {target_path}")
            return pd.DataFrame()

        try:
            df = pd.read_parquet(target_path)
            if df.empty:
                return df

            if start_date:
                start_str = start_date.strftime("%Y-%m-%d") if isinstance(start_date, date) else str(start_date)
                df = df[df["date"] >= start_str]
            if end_date:
                end_str = end_date.strftime("%Y-%m-%d") if isinstance(end_date, date) else str(end_date)
                df = df[df["date"] <= end_str]

            return df.sort_values(by="date", ascending=True).reset_index(drop=True)
        except Exception as exc:
            logger.error(f"Error loading indicator Parquet for {symbol}: {exc}")
            return pd.DataFrame()

