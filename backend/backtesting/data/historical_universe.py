"""
Historical Universe Provider for PS-02 Backtesting Engine.
Supports POINT_IN_TIME, CURRENT_UNIVERSE, and CUSTOM membership modes.
Explicitly flags survivorship bias when historical index rebalancing data is unavailable.
"""

from datetime import datetime, date
from typing import List, Dict, Optional, Tuple

from backend.data_engine.data_service import MarketDataService
from backend.database.connection import get_db_session
from backend.database.models import IndexMembership
from backend.backtesting.backtest_config import HistoricalUniverseMode


class HistoricalUniverseProvider:
    """Resolves constituent membership for a given historical date."""

    def __init__(
        self,
        universe: str = "NIFTY_50",
        mode: HistoricalUniverseMode = HistoricalUniverseMode.POINT_IN_TIME,
        allow_current_universe_fallback: bool = True,
        custom_symbols: Optional[List[str]] = None,
        market_data_service: Optional[MarketDataService] = None,
        point_in_time_records: Optional[List[Dict[str, Optional[str]]]] = None,
    ):
        self.universe = universe
        self.index_display_name = universe.replace("_", " ")
        self.mode = mode
        self.allow_current_universe_fallback = allow_current_universe_fallback
        self.custom_symbols = list(custom_symbols or [])
        self.market_data_service = market_data_service or MarketDataService(active_universe=universe)
        self._explicit_pit_records = point_in_time_records
        self._db_membership_cache: Optional[List[Dict[str, Optional[str]]]] = None
        self._current_symbols_cache: Optional[List[str]] = None

        # Survivorship-bias audit tracking
        self.used_current_fallback: bool = False
        self.is_survivorship_bias_free: bool = (mode == HistoricalUniverseMode.POINT_IN_TIME)
        self.methodology_label: str = mode.value

    def _load_membership_records(self) -> List[Dict[str, Optional[str]]]:
        if self._explicit_pit_records is not None:
            return self._explicit_pit_records

        if self._db_membership_cache is None:
            records: List[Dict[str, Optional[str]]] = []
            try:
                with get_db_session() as session:
                    rows = (
                        session.query(IndexMembership)
                        .filter_by(index_name=self.index_display_name)
                        .all()
                    )
                    for r in rows:
                        if str(r.source or "").strip().lower() == "test source":
                            continue
                        records.append({
                            "symbol": r.symbol,
                            "joined_date": r.joined_date.isoformat() if r.joined_date else None,
                            "left_date": r.left_date.isoformat() if r.left_date else None,
                            "is_active": bool(r.is_active),
                            "source": r.source,
                        })
            except Exception:
                records = []
            self._db_membership_cache = records
        return self._db_membership_cache

    def _get_current_symbols(self) -> List[str]:
        if self._current_symbols_cache is None:
            consts = self.market_data_service.get_constituents(index_name=self.index_display_name)
            if not consts:
                consts = self.market_data_service.get_constituents()
            self._current_symbols_cache = sorted([c.symbol for c in consts])
        return self._current_symbols_cache

    def get_constituents(self, as_of_date: str) -> List[str]:
        """Return sorted list of constituent symbols valid on `as_of_date` (YYYY-MM-DD)."""
        if self.mode == HistoricalUniverseMode.CUSTOM:
            self.is_survivorship_bias_free = False
            self.methodology_label = "CUSTOM"
            return sorted(self.custom_symbols)

        if self.mode == HistoricalUniverseMode.CURRENT_UNIVERSE:
            self.used_current_fallback = True
            self.is_survivorship_bias_free = False
            self.methodology_label = "CURRENT_UNIVERSE"
            return self._get_current_symbols()

        # POINT_IN_TIME resolution
        records = self._load_membership_records()
        matched: List[str] = []
        for r in records:
            j_date = r.get("joined_date")
            l_date = r.get("left_date")
            if j_date and j_date <= as_of_date:
                if l_date is None or l_date > as_of_date:
                    matched.append(str(r["symbol"]))

        matched_unique = sorted(list(dict.fromkeys(matched)))
        min_pit_size = 1 if self._explicit_pit_records is not None else 20
        if len(matched_unique) >= min_pit_size:
            return matched_unique

        # Historical archive absent for `as_of_date`
        if self.allow_current_universe_fallback:
            self.used_current_fallback = True
            self.is_survivorship_bias_free = False
            self.methodology_label = "CURRENT_UNIVERSE_FALLBACK (PIT archive unavailable for early dates)"
            return self._get_current_symbols()

        self.is_survivorship_bias_free = True
        return []

    def get_membership_history(self, start_date: str, end_date: str) -> Dict[str, List[str]]:
        """Return mapping of {start_date: [...], end_date: [...]} membership snapshots."""
        return {
            start_date: self.get_constituents(start_date),
            end_date: self.get_constituents(end_date),
        }

    def is_member(self, symbol: str, as_of_date: str) -> bool:
        return symbol in self.get_constituents(as_of_date)

    def get_all_candidate_symbols_for_range(self, start_date: str, end_date: str) -> List[str]:
        """Union of all symbols active at any point in [start_date, end_date] for batch pre-loading."""
        if self.mode == HistoricalUniverseMode.CUSTOM:
            return sorted(self.custom_symbols)
        if self.mode == HistoricalUniverseMode.CURRENT_UNIVERSE:
            return self._get_current_symbols()

        records = self._load_membership_records()
        syms = {
            str(r["symbol"])
            for r in records
            if r.get("joined_date") and str(r["joined_date"]) <= end_date
            and (r.get("left_date") is None or str(r["left_date"]) >= start_date)
        }
        min_pit_size = 1 if self._explicit_pit_records is not None else 20
        if len(syms) < min_pit_size and self.allow_current_universe_fallback:
            syms.update(self._get_current_symbols())
        return sorted(syms)

