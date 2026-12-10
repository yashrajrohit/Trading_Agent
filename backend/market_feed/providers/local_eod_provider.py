"""
Local Stored EOD Market Data Provider Adapter for PS-04.
Wraps PS-02 MarketDataService Parquet store strictly as END_OF_DAY / HISTORICAL
observations (never labeled as REALTIME or DELAYED intraday).
"""

import time
from datetime import date, datetime
from typing import Dict, List, Optional
import pandas as pd

from backend.data_engine.data_service import MarketDataService
from backend.market_feed.config.feed_config import BackoffConfig, DataMode, ProviderConfig
from backend.market_feed.providers.base_provider import BaseMarketFeedProvider
from backend.market_feed.schemas.quote_schema import ProviderCapabilities, RawProviderQuote
from backend.utils.helpers import MARKET_CLOSE_TIME, MARKET_TZ, get_current_ist_time


class LocalMarketDataProvider(BaseMarketFeedProvider):
    """Read-only EOD/Historical adapter backed by PS-02 MarketDataService."""

    def __init__(
        self,
        config: Optional[ProviderConfig] = None,
        backoff_config: Optional[BackoffConfig] = None,
        market_data_service: Optional[MarketDataService] = None,
    ):
        cfg = config or ProviderConfig(provider_name="local_eod_store")
        super().__init__(cfg, backoff_config=backoff_config)
        self.market_data_service = market_data_service or MarketDataService()

    @property
    def capabilities(self) -> ProviderCapabilities:
        return ProviderCapabilities(
            provider_name=self.config.provider_name,
            data_mode=DataMode.END_OF_DAY,
            supports_daily_ohlcv=True,
            supports_intraday_ohlcv=False,
            supports_latest_quote=True,
            supports_delayed_quote=False,
            supports_realtime_quote=False,
            supports_websocket=False,
            supports_bid_ask=False,
            supports_traded_volume=True,
            supports_historical_intraday=False,
            supports_market_depth=False,
            max_batch_size=200,
            rate_limit_note="Local Parquet disk read (zero network rate limit).",
            licensing_note="Local persisted cache populated via PS-02 MarketDataService.",
        )

    def connect(self) -> bool:
        self._connected = True
        return True

    def disconnect(self) -> None:
        self._connected = False

    def get_supported_symbols(self) -> List[str]:
        return sorted(self.market_data_service.get_active_symbols())

    def get_quotes(self, symbols: List[str]) -> Dict[str, RawProviderQuote]:
        t0 = time.perf_counter()
        recv_iso = get_current_ist_time().isoformat()
        out: Dict[str, RawProviderQuote] = {}

        for sym in symbols:
            df = self.market_data_service.get_historical_prices(sym)
            if df is None or df.empty:
                continue
            last_row = df.iloc[-1]
            prev_c = float(df.iloc[-2]["close"]) if len(df) >= 2 else None
            bar_dt = datetime.strptime(str(last_row["date"]), "%Y-%m-%d").date()
            evt_iso = MARKET_TZ.localize(datetime.combine(bar_dt, MARKET_CLOSE_TIME)).isoformat()

            out[sym] = RawProviderQuote(
                provider_symbol=sym,
                exchange="NSE",
                last_price=float(last_row["close"]),
                open=float(last_row["open"]),
                high=float(last_row["high"]),
                low=float(last_row["low"]),
                previous_close=prev_c,
                traded_volume=float(last_row["volume"]),
                cumulative_volume=float(last_row["volume"]),
                event_timestamp=evt_iso,
                provider_timestamp=evt_iso,
                received_timestamp=recv_iso,
                provider=self.config.provider_name,
                data_mode=DataMode.END_OF_DAY,
                raw_metadata={"bar_date": str(last_row["date"]), "adjustment_basis": str(last_row.get("adjustment_basis", ""))},
            )

        self.record_success((time.perf_counter() - t0) * 1000.0)
        return out

    def get_ohlcv(
        self,
        symbol: str,
        interval: str = "1d",
        start: Optional[date] = None,
        end: Optional[date] = None,
    ) -> pd.DataFrame:
        if interval != "1d":
            raise ValueError(f"LocalMarketDataProvider only supports '1d' interval (requested '{interval}').")
        return self.market_data_service.get_historical_prices(symbol, start_date=start, end_date=end)

