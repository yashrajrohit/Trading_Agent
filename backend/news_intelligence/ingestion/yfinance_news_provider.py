"""
Supplemental Rolling Forward Yahoo Finance Ticker.news Provider for PS-08.
Empirically verified limit: returns <= 10 recent items per ticker (~2-7 weeks depth).
Never claims multi-year historical news archive capability.
"""

from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
import yfinance as yf

from backend.config.stock_universe import nse_to_yahoo_symbol, yahoo_to_nse_symbol
from backend.news_intelligence.config import IngestionSettings
from backend.news_intelligence.enums import SourceOfficialTier, SourceType, TimestampQuality
from backend.news_intelligence.ingestion.base_provider import BaseNewsProvider
from backend.news_intelligence.schemas import ProviderMetadata, RawNewsItem


class YFinanceNewsProvider(BaseNewsProvider):
    """Supplemental rolling per-symbol headline feed backed by yfinance 1.8.0+."""

    def __init__(self, ingestion_settings: Optional[IngestionSettings] = None):
        super().__init__("yfinance_rolling_news", ingestion_settings=ingestion_settings)

    def get_provider_metadata(self) -> ProviderMetadata:
        return ProviderMetadata(
            provider_id=self.provider_id,
            provider_name="Yahoo Finance Ticker.news Supplemental Rolling Feed",
            source_type=SourceType.SUPPLEMENTAL_ROLLING_FEED,
            official_tier=SourceOfficialTier.SECONDARY,
            supported_symbols="NIFTY_50 Yahoo tickers (.NS)",
            supported_historical_range="Rolling ~2-7 weeks max (10 items/ticker cap); NOT historical archive",
            timestamp_reliability=TimestampQuality.MEDIUM,
            rate_limit_note="Polite per-symbol spacing; batch usage should stay moderate.",
            data_licensing_constraints="Headline + provider metadata + URL only for non-commercial personal research.",
            health_status=self.health_status_label,
            circuit_state=self._circuit_state,
            last_successful_ingestion=self._last_success_at,
            last_failed_ingestion=self._last_failure_at,
            known_limitations=[
                "Strict ~10 article cap per ticker per request.",
                "Not an official NSE disclosure source; unsuitable for historical multi-year backtesting.",
            ],
        )

    @staticmethod
    def _map_yf_item(item: Dict[str, Any], sym_yahoo: str, ingested_iso: str) -> RawNewsItem:
        content = item.get("content") if isinstance(item.get("content"), dict) else item
        title = str(content.get("title") or item.get("title") or "").strip()
        summary = content.get("summary") or content.get("description")
        pub = content.get("pubDate") or item.get("providerPublishTime")
        if isinstance(pub, (int, float)):
            pub = datetime.fromtimestamp(float(pub), tz=timezone.utc).isoformat()
        canon = None
        if isinstance(content.get("canonicalUrl"), dict):
            canon = content["canonicalUrl"].get("url")
        elif isinstance(content.get("clickThroughUrl"), dict):
            canon = content["clickThroughUrl"].get("url")
        else:
            canon = item.get("link")
        prov_id = str(item.get("id") or content.get("id") or canon or title)
        return RawNewsItem(
            source_id="yfinance_rolling_news",
            provider_article_id=prov_id,
            symbol_hint=yahoo_to_nse_symbol(sym_yahoo),
            headline=title,
            summary_text=str(summary).strip() if summary else None,
            canonical_url=canon,
            rss_pubdate_raw=str(pub) if pub else None,
            original_timezone="UTC",
            ingested_at_utc=ingested_iso,
            raw_payload=item,
        )

    def fetch_latest(self, symbol: Optional[str] = None, limit: int = 20) -> List[RawNewsItem]:
        self._ensure_circuit_allows()
        self._respect_rate_limit(max_rpm=20)
        target = nse_to_yahoo_symbol(symbol or "RELIANCE.NS")
        try:
            raw_list = yf.Ticker(target).news or []
            ing_iso = datetime.now(timezone.utc).isoformat()
            out = [self._map_yf_item(it, target, ing_iso) for it in raw_list[:limit]]
            self._record_success()
            return out
        except Exception as exc:
            self._record_failure(exc)
            raise

    def fetch_historical(
        self,
        start_date: str,
        end_date: str,
        symbol: Optional[str] = None,
        limit: int = 200,
    ) -> List[RawNewsItem]:
        # Strictly honest: yfinance.news does NOT support date-range historical archives.
        return []

