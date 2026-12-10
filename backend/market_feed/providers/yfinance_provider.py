"""
Verified Yahoo Finance (yfinance) Delayed/EOD Batch Polling Provider Adapter for PS-04.
Declares verified capabilities honestly:
- Supports delayed batch intraday polling (1m/5m) and daily EOD OHLCV.
- Does NOT claim real-time NSE L1 quotes, bid/ask book depth, or WebSocket SLA.
- Uses existing MarketDataService symbol universe dynamically (never hardcodes 50 names).
"""

import time
from datetime import date, datetime
from typing import Dict, List, Optional
import pandas as pd
import yfinance as yf

from backend.data_engine.data_service import MarketDataService
from backend.market_feed.config.feed_config import BackoffConfig, DataMode, ProviderConfig
from backend.market_feed.providers.base_provider import BaseMarketFeedProvider
from backend.market_feed.schemas.quote_schema import ProviderCapabilities, RawProviderQuote
from backend.utils.helpers import MARKET_TZ, MARKET_CLOSE_TIME, get_current_ist_time
from backend.utils.logger import get_logger

logger = get_logger("yfinance_feed_provider")


class YFinanceProviderAdapter(BaseMarketFeedProvider):
    """Polling provider adapter around yfinance 1.8.0 batch endpoints."""

    def __init__(
        self,
        config: Optional[ProviderConfig] = None,
        backoff_config: Optional[BackoffConfig] = None,
        market_data_service: Optional[MarketDataService] = None,
        poll_interval: str = "1m",
    ):
        cfg = config or ProviderConfig(provider_name="yfinance_delayed")
        super().__init__(cfg, backoff_config=backoff_config)
        self.market_data_service = market_data_service or MarketDataService()
        self.poll_interval = poll_interval  # '1m', '5m', or '1d'

    @property
    def capabilities(self) -> ProviderCapabilities:
        d_mode = DataMode.END_OF_DAY if self.poll_interval == "1d" else DataMode.DELAYED
        return ProviderCapabilities(
            provider_name=self.config.provider_name,
            data_mode=d_mode,
            supports_daily_ohlcv=True,
            supports_intraday_ohlcv=True,
            supports_latest_quote=True,
            supports_delayed_quote=True,
            supports_realtime_quote=False,
            supports_websocket=False,
            supports_bid_ask=False,
            supports_traded_volume=True,
            supports_historical_intraday=True,
            supports_market_depth=False,
            max_batch_size=self.config.batch_size,
            rate_limit_note="Yahoo Finance unofficial batch endpoints; avoid aggressive sub-minute polling.",
            licensing_note="Intended strictly for research, personal simulation, and non-commercial testing; not exchange-licensed redistribution.",
        )

    def connect(self) -> bool:
        self._connected = True
        self._authenticated = True
        return True

    def disconnect(self) -> None:
        self._connected = False

    def get_supported_symbols(self) -> List[str]:
        return sorted(self.market_data_service.get_active_symbols())

    def get_quotes(self, symbols: List[str]) -> Dict[str, RawProviderQuote]:
        if not symbols:
            return {}
        t0 = time.perf_counter()
        out: Dict[str, RawProviderQuote] = {}
        period = "1d" if self.poll_interval in {"1m", "5m"} else "5d"

        try:
            for idx in range(0, len(symbols), self.config.batch_size):
                chunk = symbols[idx : idx + self.config.batch_size]
                df = yf.download(
                    tickers=chunk,
                    period=period,
                    interval=self.poll_interval,
                    auto_adjust=False,
                    progress=False,
                    group_by="column",
                    threads=True,
                    timeout=self.config.request_timeout_seconds,
                )
                recv_iso = get_current_ist_time().isoformat()
                if df is None or df.empty:
                    continue
                parsed = self._extract_latest_rows_from_df(df, chunk, recv_iso)
                out.update(parsed)

            lat_ms = (time.perf_counter() - t0) * 1000.0
            if out:
                self.record_success(lat_ms)
            else:
                self.record_failure("Empty response returned by yfinance batch download")
        except Exception as exc:
            msg = str(exc)
            is_to = "timeout" in msg.lower()
            is_rl = "429" in msg or "rate" in msg.lower()
            self.record_failure(msg, is_timeout=is_to, is_rate_limit=is_rl)
            raise

        return out

    def _extract_latest_rows_from_df(
        self,
        df: pd.DataFrame,
        chunk: List[str],
        received_iso: str,
    ) -> Dict[str, RawProviderQuote]:
        out: Dict[str, RawProviderQuote] = {}
        is_multi = isinstance(df.columns, pd.MultiIndex)
        d_mode = DataMode.END_OF_DAY if self.poll_interval == "1d" else DataMode.DELAYED

        for sym in chunk:
            try:
                if is_multi:
                    if sym not in df.columns.get_level_values(1):
                        continue
                    sub = df.xs(sym, axis=1, level=1).dropna(subset=["Close"])
                else:
                    sub = df.dropna(subset=["Close"])
                if sub.empty:
                    continue
                last_idx = sub.index[-1]
                row = sub.iloc[-1]
                prev_close = float(sub.iloc[-2]["Close"]) if len(sub) >= 2 else None
                evt_iso = self._localize_index_timestamp(last_idx)

                out[sym] = RawProviderQuote(
                    provider_symbol=sym,
                    exchange="NSE",
                    last_price=float(row["Close"]),
                    open=float(row["Open"]) if pd.notna(row.get("Open")) else None,
                    high=float(row["High"]) if pd.notna(row.get("High")) else None,
                    low=float(row["Low"]) if pd.notna(row.get("Low")) else None,
                    previous_close=prev_close,
                    traded_volume=float(row["Volume"]) if pd.notna(row.get("Volume")) else None,
                    cumulative_volume=float(row["Volume"]) if (self.poll_interval == "1d" and pd.notna(row.get("Volume"))) else None,
                    event_timestamp=evt_iso,
                    provider_timestamp=evt_iso,
                    received_timestamp=received_iso,
                    provider=self.config.provider_name,
                    data_mode=d_mode,
                    raw_metadata={"interval": self.poll_interval, "rows_returned": len(sub)},
                )
            except Exception as exc:
                logger.warning(f"[{self.config.provider_name}] Parse error for {sym}: {exc}")
        return out

    def _localize_index_timestamp(self, idx_val) -> str:
        ts = pd.Timestamp(idx_val)
        if self.poll_interval == "1d" and ts.hour == 0 and ts.minute == 0:
            # Daily bar date represents NSE session close 15:30 IST
            dt = MARKET_TZ.localize(datetime.combine(ts.date(), MARKET_CLOSE_TIME))
            return dt.isoformat()
        if ts.tzinfo is None:
            dt = MARKET_TZ.localize(ts.to_pydatetime())
        else:
            dt = ts.to_pydatetime().astimezone(MARKET_TZ)
        return dt.isoformat()

    def get_ohlcv(
        self,
        symbol: str,
        interval: str = "1d",
        start: Optional[date] = None,
        end: Optional[date] = None,
    ) -> pd.DataFrame:
        kwargs = {
            "tickers": symbol,
            "interval": interval,
            "auto_adjust": False,
            "progress": False,
            "timeout": self.config.request_timeout_seconds,
        }
        if start:
            kwargs["start"] = start.isoformat()
        else:
            kwargs["period"] = "5d" if interval != "1d" else "1mo"
        if end:
            kwargs["end"] = end.isoformat()
        return yf.download(**kwargs)

