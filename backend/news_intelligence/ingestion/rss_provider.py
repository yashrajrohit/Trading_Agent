"""
Configurable RSS/Atom Provider for PS-08.
Handles verified Official NSE XML feeds, SEBI RSS, RBI RSS, Economic Times RSS,
Livemint RSS, and Business Standard RSS using Python stdlib XML parsing.
Strictly stores only headline + RSS summary excerpt + URL (no full-article HTML scraping).
"""

import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from typing import List, Optional
import requests

from backend.news_intelligence.config import FeedSourceConfig, IngestionSettings
from backend.news_intelligence.enums import SourceOfficialTier, SourceType, TimestampQuality
from backend.news_intelligence.ingestion.base_provider import BaseNewsProvider
from backend.news_intelligence.schemas import ProviderMetadata, RawNewsItem
from backend.utils.retry import retry_with_backoff


class ConfigurableRSSProvider(BaseNewsProvider):
    """Single-feed XML/RSS/Atom adapter parameterized by FeedSourceConfig."""

    DEFAULT_HEADERS = {
        "User-Agent": "PS08-FinancialIntelligence/1.0 (+polite-rss-reader)",
        "Accept": "application/rss+xml, application/xml, text/xml;q=0.9",
    }

    def __init__(
        self,
        feed_config: FeedSourceConfig,
        ingestion_settings: Optional[IngestionSettings] = None,
        session: Optional[requests.Session] = None,
    ):
        super().__init__(feed_config.source_id, ingestion_settings=ingestion_settings)
        self.feed_config = feed_config
        self._http = session or requests.Session()

    def get_provider_metadata(self) -> ProviderMetadata:
        s_type = SourceType(self.feed_config.source_type)
        o_tier = SourceOfficialTier(self.feed_config.official_tier)
        is_official = o_tier == SourceOfficialTier.OFFICIAL
        return ProviderMetadata(
            provider_id=self.provider_id,
            provider_name=self.feed_config.provider_name,
            source_type=s_type,
            official_tier=o_tier,
            supported_symbols="Market-wide / Entity-resolved to NIFTY_50",
            supported_historical_range="Rolling live buffer ONLY (hours to ~5 days); NOT historical archive",
            timestamp_reliability=TimestampQuality.HIGH if is_official else TimestampQuality.MEDIUM,
            rate_limit_note=f"Rate-limited to <= {self.feed_config.rate_limit_rpm} req/min.",
            data_licensing_constraints=self.feed_config.copyright_note,
            health_status=self.health_status_label,
            circuit_state=self._circuit_state,
            last_successful_ingestion=self._last_success_at,
            last_failed_ingestion=self._last_failure_at,
            known_limitations=[
                "Rolling buffer only; unsuitable for standalone multi-year historical backtests without prior forward capture.",
            ],
        )

    @staticmethod
    def parse_xml_bytes(xml_bytes: bytes, source_id: str, ingested_iso: str, limit: int = 100) -> List[RawNewsItem]:
        root = ET.fromstring(xml_bytes)
        atom_ns = "{http://www.w3.org/2005/Atom}"
        items = root.findall(".//item")
        is_atom = False
        if not items:
            items = root.findall(f".//{atom_ns}entry")
            is_atom = True

        out: List[RawNewsItem] = []
        for elem in items[:limit]:
            def _child(name: str) -> Optional[str]:
                tag = f"{atom_ns}{name}" if is_atom else name
                el = elem.find(tag)
                return el.text.strip() if (el is not None and el.text) else None

            title = _child("title") or ""
            desc = _child("description") or _child("summary")
            link = _child("link")
            if is_atom and not link:
                link_el = elem.find(f"{atom_ns}link")
                if link_el is not None:
                    link = link_el.attrib.get("href")
            guid = _child("guid") or _child("id") or link
            pub = _child("pubDate") or _child("published") or _child("updated")

            out.append(
                RawNewsItem(
                    source_id=source_id,
                    provider_article_id=guid,
                    headline=title,
                    summary_text=desc,
                    canonical_url=link,
                    attachment_url=link if (link and link.lower().endswith(".pdf")) else None,
                    rss_pubdate_raw=pub,
                    ingested_at_utc=ingested_iso,
                    raw_payload={"title": title, "link": link, "pubDate": pub, "guid": guid},
                )
            )
        return out

    def fetch_latest(self, symbol: Optional[str] = None, limit: int = 50) -> List[RawNewsItem]:
        self._ensure_circuit_allows()
        self._respect_rate_limit(max_rpm=self.feed_config.rate_limit_rpm)

        @retry_with_backoff(
            max_retries=self.ingestion_settings.retry_attempts,
            backoff_factor=1.5,
            retry_exceptions=(requests.RequestException, ET.ParseError),
        )
        def _fetch_xml() -> bytes:
            resp = self._http.get(
                self.feed_config.url,
                headers=self.DEFAULT_HEADERS,
                timeout=self.ingestion_settings.timeout_seconds,
            )
            resp.raise_for_status()
            return resp.content

        try:
            content = _fetch_xml()
            ing_iso = datetime.now(timezone.utc).isoformat()
            parsed = self.parse_xml_bytes(content, self.provider_id, ing_iso, limit=limit)
            self._record_success()
            return parsed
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
        # Honest declaration: RSS XML endpoints are rolling feeds, NOT historical archives.
        return []

