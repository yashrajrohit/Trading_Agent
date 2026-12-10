"""
Deterministic Instrument & Symbol Resolver for PS-04 Market Feed Engine.
Sources expected constituents dynamically from StockRepository & universe config
(never hardcodes 50 symbols or fuzzy-guesses unknown tickers).
"""

from typing import Dict, List, Optional, Tuple
from backend.config.stock_universe import (
    SYMBOL_SPECIAL_MAPPINGS,
    nse_to_yahoo_symbol,
    yahoo_to_nse_symbol,
)
from backend.data_engine.data_service import MarketDataService
from backend.schemas.company_schema import StockSchema


class SymbolResolver:
    """Explicit mapping resolver across NSE canonical, Yahoo, ISIN, and known aliases."""

    def __init__(
        self,
        universe: str = "NIFTY_50",
        market_data_service: Optional[MarketDataService] = None,
        extra_aliases: Optional[Dict[str, str]] = None,
    ):
        self.universe = universe
        self.market_data_service = market_data_service or MarketDataService(active_universe=universe)
        self._aliases: Dict[str, str] = {
            "TATAMOTORS.NS": "TATAMOTORS.NS",
            "TMPV.NS": "TATAMOTORS.NS",
            **{k: v for k, v in SYMBOL_SPECIAL_MAPPINGS.items()},
        }
        if extra_aliases:
            self._aliases.update(extra_aliases)

        self._by_yahoo: Dict[str, StockSchema] = {}
        self._by_nse: Dict[str, StockSchema] = {}
        self.refresh_universe_metadata()

    def refresh_universe_metadata(self) -> None:
        consts = self.market_data_service.get_constituents()
        self._by_yahoo = {c.symbol.upper(): c for c in consts if c.is_active}
        self._by_nse = {c.nse_symbol.upper(): c for c in consts if c.is_active}

    def get_expected_universe_symbols(self) -> List[str]:
        if not self._by_yahoo:
            self.refresh_universe_metadata()
        return sorted(self._by_yahoo.keys())

    def resolve(self, provider_symbol: str) -> Tuple[bool, Optional[str], Optional[str], Optional[str], Optional[str]]:
        """
        Resolve provider symbol strictly without ambiguous fuzzy matching.
        Returns (resolved_ok, yahoo_symbol, canonical_nse_symbol, isin, issue_note).
        """
        raw = (provider_symbol or "").strip().upper()
        if not raw:
            return False, None, None, None, "EMPTY_PROVIDER_SYMBOL"

        mapped = self._aliases.get(raw, raw)
        if mapped in self._by_yahoo:
            st = self._by_yahoo[mapped]
            return True, st.symbol, st.nse_symbol, st.isin, None

        if mapped in self._by_nse:
            st = self._by_nse[mapped]
            return True, st.symbol, st.nse_symbol, st.isin, None

        # Strip common exchange prefixes like NSE:RELIANCE or .BO mismatch
        if raw.startswith("NSE:"):
            cand_nse = raw.split(":", 1)[1]
            if cand_nse in self._by_nse:
                st = self._by_nse[cand_nse]
                return True, st.symbol, st.nse_symbol, st.isin, None

        cand_yf = nse_to_yahoo_symbol(mapped)
        if cand_yf in self._by_yahoo:
            st = self._by_yahoo[cand_yf]
            return True, st.symbol, st.nse_symbol, st.isin, None

        return False, None, None, None, f"UNMAPPED_OR_INACTIVE_SYMBOL: '{provider_symbol}' not in {self.universe}"

