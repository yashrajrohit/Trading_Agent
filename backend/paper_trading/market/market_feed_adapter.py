"""
Market Feed Adapter, Timestamped Price Cache, and Stale-Data Monitor for PS-03.
Connects cleanly to PS-02 MarketDataService without creating duplicate providers
or silently masking historical/stale bars as fresh live execution quotes.
"""

from datetime import datetime
from typing import Dict, List, Optional, Callable, Any

from backend.data_engine.data_service import MarketDataService
from backend.paper_trading.config.paper_config import FeedFreshnessConfig
from backend.paper_trading.market.market_session_manager import MarketSessionManager
from backend.paper_trading.schemas.fill_schema import MarketQuote, FeedHealthStatus
from backend.utils.helpers import clean_numeric, MARKET_TZ, MARKET_CLOSE_TIME
from backend.utils.logger import get_logger

logger = get_logger("paper_market_feed")


class MarketFeedAdapter:
    """Normalizes market quotes/updates, tracks freshness, and detects missing/stale symbols."""

    def __init__(
        self,
        universe: str = "NIFTY_50",
        market_data_service: Optional[MarketDataService] = None,
        freshness_config: Optional[FeedFreshnessConfig] = None,
        fallback_provider: Optional[Callable[[List[str]], Dict[str, MarketQuote]]] = None,
    ):
        self.universe = universe
        self.market_data_service = market_data_service or MarketDataService(active_universe=universe)
        self.freshness_config = freshness_config or FeedFreshnessConfig()
        self.fallback_provider = fallback_provider
        self._subscribed_symbols: List[str] = []
        self._price_cache: Dict[str, MarketQuote] = {}
        self._last_update_at: Optional[str] = None
        self._last_source: str = "NONE"
        self._connected: bool = False
        self._invalid_updates_count: int = 0
        self._last_error: Optional[str] = None

    def subscribe_universe(self, symbols: Optional[List[str]] = None) -> List[str]:
        if symbols is not None:
            self._subscribed_symbols = sorted(set(symbols))
        else:
            self._subscribed_symbols = sorted(self.market_data_service.get_active_symbols())
        return list(self._subscribed_symbols)

    @property
    def subscribed_symbols(self) -> List[str]:
        if not self._subscribed_symbols:
            self.subscribe_universe()
        return list(self._subscribed_symbols)

    def push_quote(self, quote: MarketQuote, as_of: Optional[datetime] = None) -> bool:
        """Validate, normalize timestamp, compute staleness, and cache an incoming quote."""
        if not quote.symbol or clean_numeric(quote.last_price) is None or quote.last_price <= 0:
            self._invalid_updates_count += 1
            logger.warning(f"[MarketFeed] Rejected malformed quote for symbol={getattr(quote, 'symbol', None)}")
            return False

        if quote.high_price is not None and quote.low_price is not None and quote.high_price < quote.low_price:
            self._invalid_updates_count += 1
            logger.warning(f"[MarketFeed] Rejected quote with high < low for {quote.symbol}")
            return False

        now_ist = MarketSessionManager.ensure_ist(as_of)
        q_dt = self._parse_timestamp(quote.timestamp)
        if q_dt is None:
            self._invalid_updates_count += 1
            return False

        age_seconds = max(0.0, (now_ist - q_dt).total_seconds())
        is_stale = quote.is_stale or (age_seconds > self.freshness_config.max_quote_age_seconds)
        quality = "STALE" if is_stale else quote.data_quality

        normalized = quote.model_copy(
            update={
                "timestamp": q_dt.isoformat(),
                "is_stale": is_stale,
                "data_quality": quality,
                "is_volume_reliable": quote.traded_volume is not None and quote.traded_volume >= 0,
            }
        )
        self._price_cache[normalized.symbol] = normalized
        self._last_update_at = now_ist.isoformat()
        self._last_source = normalized.source
        self._connected = True
        self._last_error = None
        return True

    def push_batch_quotes(self, quotes: List[MarketQuote], as_of: Optional[datetime] = None) -> int:
        accepted = 0
        for q in quotes:
            if self.push_quote(q, as_of=as_of):
                accepted += 1
        return accepted

    def refresh_from_stored_market_data(
        self,
        symbols: Optional[List[str]] = None,
        as_of: Optional[datetime] = None,
        treat_eod_close_as_delayed_only: bool = True,
    ) -> Dict[str, MarketQuote]:
        """
        Pull latest local EOD OHLCV bars from PS-02 MarketDataService.
        Strictly enforces honest staleness flags: historical daily closes from prior dates
        are marked `is_stale=True` when `now_ist - close_dt > max_quote_age_seconds`
        rather than impersonating a live intraday tick.
        """
        target_syms = symbols or self.subscribed_symbols
        now_ist = MarketSessionManager.ensure_ist(as_of)
        loaded: Dict[str, MarketQuote] = {}

        try:
            for sym in target_syms:
                latest = self.market_data_service.get_latest_available_price(sym)
                if not latest:
                    continue
                bar_date_str = str(latest["date"])
                bar_dt = datetime.strptime(bar_date_str, "%Y-%m-%d").date()
                close_ts = MARKET_TZ.localize(datetime.combine(bar_dt, MARKET_CLOSE_TIME))
                age_sec = max(0.0, (now_ist - close_ts).total_seconds())
                stale_flag = age_sec > self.freshness_config.max_quote_age_seconds
                quality = "STALE" if stale_flag else ("DELAYED" if treat_eod_close_as_delayed_only else "VALID")

                quote = MarketQuote(
                    symbol=sym,
                    exchange="NSE",
                    last_price=float(latest["close"]),
                    open_price=float(latest["open"]),
                    high_price=float(latest["high"]),
                    low_price=float(latest["low"]),
                    prev_close=float(latest["close"]),
                    traded_volume=float(latest["volume"]) if latest.get("volume") is not None else None,
                    cumulative_volume=float(latest["volume"]) if latest.get("volume") is not None else None,
                    timestamp=close_ts.isoformat(),
                    source="PS02_PARQUET_EOD",
                    data_quality=quality,
                    is_stale=stale_flag,
                    is_volume_reliable=(latest.get("volume") is not None and float(latest["volume"]) > 0),
                )
                self._price_cache[sym] = quote
                loaded[sym] = quote

            if loaded:
                self._connected = True
                self._last_update_at = now_ist.isoformat()
                self._last_source = "PS02_PARQUET_EOD"
                self._last_error = None
            else:
                self._connected = False
                self._last_error = "NO_QUOTES_AVAILABLE_FROM_MARKET_DATA_SERVICE"
                if self.fallback_provider and self.freshness_config.allow_delayed_fallback:
                    return self._try_fallback(target_syms, as_of=now_ist)
        except Exception as exc:
            self._connected = False
            self._last_error = f"FEED_REFRESH_ERROR: {exc}"
            logger.error(f"[MarketFeed] Refresh failed: {exc}")
            if self.fallback_provider and self.freshness_config.allow_delayed_fallback:
                return self._try_fallback(target_syms, as_of=now_ist)

        return loaded

    def _try_fallback(self, symbols: List[str], as_of: datetime) -> Dict[str, MarketQuote]:
        if not self.fallback_provider:
            return {}
        try:
            fb_quotes = self.fallback_provider(symbols)
            out: Dict[str, MarketQuote] = {}
            for sym, q in fb_quotes.items():
                if self.push_quote(q, as_of=as_of):
                    out[sym] = self._price_cache[sym]
            return out
        except Exception as exc:
            self._last_error = f"FALLBACK_PROVIDER_ERROR: {exc}"
            logger.error(f"[MarketFeed] Fallback provider failed: {exc}")
            return {}

    def get_quote(self, symbol: str, as_of: Optional[datetime] = None) -> Optional[MarketQuote]:
        q = self._price_cache.get(symbol)
        if not q:
            return None
        now_ist = MarketSessionManager.ensure_ist(as_of)
        q_dt = self._parse_timestamp(q.timestamp)
        if q_dt is None:
            return None
        age_sec = max(0.0, (now_ist - q_dt).total_seconds())
        if age_sec > self.freshness_config.max_quote_age_seconds and not q.is_stale:
            q = q.model_copy(update={"is_stale": True, "data_quality": "STALE"})
            self._price_cache[symbol] = q
        return q

    def get_all_quotes(self, as_of: Optional[datetime] = None) -> Dict[str, MarketQuote]:
        return {sym: q for sym in list(self._price_cache.keys()) if (q := self.get_quote(sym, as_of=as_of)) is not None}

    def check_health(self, as_of: Optional[datetime] = None) -> FeedHealthStatus:
        syms = self.subscribed_symbols
        fresh = 0
        stale_syms: List[str] = []
        missing_syms: List[str] = []

        for s in syms:
            q = self.get_quote(s, as_of=as_of)
            if q is None:
                missing_syms.append(s)
            elif q.is_stale or q.data_quality == "STALE":
                stale_syms.append(s)
            else:
                fresh += 1

        return FeedHealthStatus(
            connected=self._connected and (len(missing_syms) < len(syms) or len(syms) == 0),
            last_update_at=self._last_update_at,
            source=self._last_source,
            subscribed_count=len(syms),
            fresh_symbols=fresh,
            stale_symbols=stale_syms,
            missing_symbols=missing_syms,
            invalid_updates_count=self._invalid_updates_count,
            error_message=self._last_error,
        )

    @staticmethod
    def _parse_timestamp(ts_str: str) -> Optional[datetime]:
        try:
            dt = datetime.fromisoformat(ts_str)
            return MarketSessionManager.ensure_ist(dt)
        except Exception:
            return None

