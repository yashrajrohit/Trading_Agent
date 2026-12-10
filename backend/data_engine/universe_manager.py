"""
Stock Universe Manager Module.
Responsible for fetching, validating, syncing, and tracking index constituents
for NIFTY 50 and NIFTY 100 with official source downloads and reliable fallback snapshots.
"""

import csv
import io
import json
from datetime import datetime, date
from pathlib import Path
from typing import List, Dict, Any, Optional, Tuple
import requests

from backend.config.settings import settings
from backend.config.stock_universe import (
    UNIVERSE_CONFIGS,
    FALLBACK_SNAPSHOT_DATE,
    FALLBACK_SNAPSHOT_SOURCE,
    BUNDLED_NIFTY50_CONSTITUENTS,
    nse_to_yahoo_symbol,
    yahoo_to_nse_symbol,
)
from backend.database.connection import get_db_session
from backend.database.repositories import StockRepository
from backend.schemas.company_schema import StockSchema
from backend.utils.logger import get_logger
from backend.utils.retry import retry_with_backoff

logger = get_logger("universe_manager")


class StockUniverseManager:
    """
    Manages stock index universe configuration, constituent fetching,
    Yahoo symbol mapping, database synchronization, and historical membership.
    """

    def __init__(self, active_universe: Optional[str] = None):
        self.active_universe = active_universe or settings.active_universe
        if self.active_universe not in UNIVERSE_CONFIGS:
            raise ValueError(
                f"Unsupported universe '{self.active_universe}'. Supported: {list(UNIVERSE_CONFIGS.keys())}"
            )
        self.config = UNIVERSE_CONFIGS[self.active_universe]

    def get_benchmark_symbol(self) -> str:
        """Return benchmark ticker for the active universe (e.g., '^NSEI')."""
        return self.config["benchmark"]

    @retry_with_backoff(max_retries=3, backoff_factor=1.5)
    def _fetch_official_constituents(self, url: str) -> List[Dict[str, str]]:
        """
        Fetch constituents directly from official NSE Indices CSV download.
        """
        headers = {
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/120.0.0.0 Safari/537.36"
            ),
            "Accept": "text/csv,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "en-US,en;q=0.5",
        }
        response = requests.get(url, headers=headers, timeout=settings.request_timeout)
        response.raise_for_status()

        # Parse CSV
        reader = csv.DictReader(io.StringIO(response.text))
        constituents: List[Dict[str, str]] = []
        for row in reader:
            sym = row.get("Symbol") or row.get("symbol")
            name = row.get("Company Name") or row.get("company_name") or sym
            industry = row.get("Industry") or row.get("industry")
            isin = row.get("ISIN Code") or row.get("isin") or row.get("ISIN")
            if sym:
                constituents.append({
                    "symbol": sym.strip(),
                    "company_name": name.strip() if name else sym.strip(),
                    "industry": industry.strip() if industry else "",
                    "isin": isin.strip() if isin else "",
                })
        return constituents

    def _load_snapshot_file(self, filename: str) -> Optional[List[Dict[str, str]]]:
        """Load constituent snapshot from disk if present."""
        path = settings.raw_data_dir / filename
        if path.exists():
            try:
                with open(path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                parsed = []
                for item in data:
                    sym = item.get("Symbol") or item.get("symbol")
                    name = item.get("Company Name") or item.get("company_name") or sym
                    industry = item.get("Industry") or item.get("industry", "")
                    isin = item.get("ISIN Code") or item.get("isin", "")
                    if sym:
                        parsed.append({
                            "symbol": sym.strip(),
                            "company_name": name.strip() if name else sym.strip(),
                            "industry": industry.strip() if industry else "",
                            "isin": isin.strip() if isin else "",
                        })
                return parsed
            except Exception as e:
                logger.warning(f"Failed to read snapshot file {path}: {e}")
        return None

    def fetch_constituents(self) -> Tuple[List[Dict[str, Any]], str, str]:
        """
        Retrieve constituent list using multi-tiered fallback:
        1. Official NSE Indices URL
        2. Alternative NSE Indices URL
        3. Local snapshot JSON file
        4. Bundled in-memory snapshot
        Returns: (constituents_list, source_name, retrieval_timestamp)
        """
        now_str = datetime.utcnow().isoformat()
        expected = self.config["expected_count"]

        # Tier 1: Primary Official URL
        official_url = self.config.get("official_url")
        if official_url:
            try:
                logger.info(f"Attempting official constituent fetch from: {official_url}")
                raw_list = self._fetch_official_constituents(official_url)
                if len(raw_list) >= expected * 0.9:  # Accept if near expected count
                    logger.info(
                        f"Successfully retrieved {len(raw_list)} constituents from official NSE source."
                    )
                    return raw_list, f"NSE Official Archive ({official_url})", now_str
            except Exception as exc:
                logger.warning(f"Primary official constituent URL failed: {exc}")

        # Tier 2: Alternative URL
        alt_url = self.config.get("alternative_url")
        if alt_url:
            try:
                logger.info(f"Attempting alternative constituent fetch from: {alt_url}")
                raw_list = self._fetch_official_constituents(alt_url)
                if len(raw_list) >= expected * 0.9:
                    logger.info(
                        f"Successfully retrieved {len(raw_list)} constituents from alternative NSE source."
                    )
                    return raw_list, f"NSE Indices Alternative ({alt_url})", now_str
            except Exception as exc:
                logger.warning(f"Alternative constituent URL failed: {exc}")

        # Tier 3: Local disk snapshot
        snapshot_filename = self.config.get("snapshot_filename")
        if snapshot_filename:
            file_snapshot = self._load_snapshot_file(snapshot_filename)
            if file_snapshot and len(file_snapshot) >= expected * 0.9:
                logger.info(
                    f"Loaded {len(file_snapshot)} constituents from local snapshot file: {snapshot_filename}"
                )
                return (
                    file_snapshot,
                    f"Local Snapshot File ({snapshot_filename}, dated {FALLBACK_SNAPSHOT_DATE})",
                    now_str,
                )

        # Tier 4: In-memory bundled fallback for NIFTY_50
        if self.active_universe == "NIFTY_50":
            logger.info("Using bundled in-memory snapshot for NIFTY 50.")
            return (
                BUNDLED_NIFTY50_CONSTITUENTS,
                f"Bundled Authoritative Snapshot ({FALLBACK_SNAPSHOT_SOURCE}, dated {FALLBACK_SNAPSHOT_DATE})",
                now_str,
            )

        raise RuntimeError(
            f"Unable to retrieve constituents for universe {self.active_universe} from any source."
        )

    def sync_universe_to_database(self, effective_date: Optional[date] = None) -> Dict[str, Any]:
        """
        Fetch constituents, convert symbols to Yahoo format, validate,
        and synchronize with SQLite database preserving historical records.
        """
        raw_constituents, source, timestamp = self.fetch_constituents()
        index_name = self.config["index_name"]

        mapped_symbols = []
        with get_db_session() as session:
            for item in raw_constituents:
                nse_symbol = item["symbol"].strip().upper()
                yahoo_symbol = nse_to_yahoo_symbol(nse_symbol)
                company_name = item.get("company_name") or nse_symbol
                isin = item.get("isin")
                industry = item.get("industry")

                # Upsert stock master
                StockRepository.upsert_stock(
                    session=session,
                    symbol=yahoo_symbol,
                    nse_symbol=nse_symbol,
                    company_name=company_name,
                    isin=isin,
                    industry=industry,
                    is_active=True,
                )
                mapped_symbols.append(yahoo_symbol)

            # Sync index membership
            synced_count = StockRepository.sync_index_membership(
                session=session,
                index_name=index_name,
                constituent_symbols=mapped_symbols,
                source=source,
                effective_date=effective_date,
            )

        logger.info(
            f"Synced {synced_count} active constituents for '{index_name}' into database. Source: {source}"
        )

        return {
            "universe": self.active_universe,
            "index_name": index_name,
            "constituents_count": len(mapped_symbols),
            "source": source,
            "retrieved_at": timestamp,
            "symbols": mapped_symbols,
        }

    def get_active_constituents(self) -> List[StockSchema]:
        """Retrieve active constituent records from the database."""
        index_name = self.config["index_name"]
        with get_db_session() as session:
            db_stocks = StockRepository.get_active_constituents(session, index_name)
            if not db_stocks:
                # If database empty, sync first
                logger.info(f"No constituents found in database for '{index_name}'. Syncing now...")
                self.sync_universe_to_database()
                db_stocks = StockRepository.get_active_constituents(session, index_name)

            return [StockSchema.model_validate(s) for s in db_stocks]

    def get_active_symbols(self) -> List[str]:
        """Retrieve list of active Yahoo Finance symbols (e.g. ['RELIANCE.NS', ...])."""
        constituents = self.get_active_constituents()
        return [c.symbol for c in constituents]

