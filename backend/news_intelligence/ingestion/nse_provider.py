"""
Official NSE Corporate Announcements JSON API Provider for PS-08.
Empirically verified HTTP 200 (polite headers, zero anti-bot bypass) supporting
both latest market-wide disclosures and 5+ year historical queries (`from_date`/`to_date`)
with exact second-level IST dissemination timestamps (`exchdisstime`, `an_dt`).
"""

from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
import requests

from backend.config.stock_universe import yahoo_to_nse_symbol
from backend.news_intelligence.config import IngestionSettings
from backend.news_intelligence.enums import SourceOfficialTier, SourceType, TimestampQuality
from backend.news_intelligence.ingestion.base_provider import BaseNewsProvider
from backend.news_intelligence.schemas import ProviderMetadata, RawNewsItem
from backend.utils.retry import retry_with_backoff


class NSEAnnouncementsProvider(BaseNewsProvider):
    """Primary official exchange announcement adapter."""

    BASE_URL = "https://www.nseindia.com/api/corporate-announcements"
    DEFAULT_HEADERS = {
        "User-Agent": "PS08-FinancialIntelligence/1.0 (+polite-research-client)",
        "Accept": "application/json, text/plain;q=0.8",
        "Accept-Language": "en-US,en;q=0.9",
    }

    def __init__(
        self,
        ingestion_settings: Optional[IngestionSettings] = None,
        session: Optional[requests.Session] = None,
    ):
        super().__init__("nse_corporate_announcements", ingestion_settings=ingestion_settings)
        self._http = session or requests.Session()

    def get_provider_metadata(self) -> ProviderMetadata:
        return ProviderMetadata(
            provider_id=self.provider_id,
            provider_name="NSE India Official Corporate Announcements API",
            source_type=SourceType.OFFICIAL_EXCHANGE,
            official_tier=SourceOfficialTier.OFFICIAL,
            supported_symbols="NIFTY_50 / All NSE Equities",
            supported_historical_range="Verified 2021-11-08 to present via from_date/to_date",
            timestamp_reliability=TimestampQuality.HIGH,
            rate_limit_note="Polite <= 15 req/min with exponential retry & circuit breaker.",
            data_licensing_constraints="Official exchange disclosure metadata & attachment links only; do not redistribute raw commercial feeds.",
            health_status=self.health_status_label,
            circuit_state=self._circuit_state,
            last_successful_ingestion=self._last_success_at,
            last_failed_ingestion=self._last_failure_at,
            known_limitations=[
                "Subject to NSE rate limits under sustained bulk queries.",
                "Attachment PDFs remain linked by URL unless parsed separately.",
            ],
        )

    @staticmethod
    def _to_nse_date(date_str: str) -> str:
        # Convert YYYY-MM-DD -> DD-MM-YYYY
        dt = datetime.strptime(date_str, "%Y-%m-%d")
        return dt.strftime("%d-%m-%Y")

    def _map_payload_row(self, row: Dict[str, Any], ingested_iso: str) -> RawNewsItem:
        sym = str(row.get("symbol") or "").strip().upper() or None
        comp = str(row.get("sm_name") or "").strip() or None
        desc = str(row.get("desc") or "").strip()
        body = str(row.get("attchmntText") or "").strip()
        headline = f"{comp or sym or 'NSE Equity'}: {desc}" if desc else (body[:140] or "NSE Corporate Disclosure")
        seq = str(row.get("seq_id") or "").strip() or None
        att_url = str(row.get("attchmntFile") or "").strip() or None

        return RawNewsItem(
            source_id=self.provider_id,
            provider_article_id=seq,
            symbol_hint=sym,
            isin_hint=(str(row.get("sm_isin") or "").strip() or None),
            company_name_hint=comp,
            headline=headline,
            summary_text=body or desc,
            canonical_url=att_url,
            attachment_url=att_url,
            category_hint=desc or None,
            exchdisstime_raw=row.get("exchdisstime"),
            an_dt_raw=row.get("an_dt"),
            original_timezone="Asia/Kolkata",
            ingested_at_utc=ingested_iso,
            raw_payload=row,
        )

    def _request_json(self, params: Dict[str, str]) -> List[Dict[str, Any]]:
        self._ensure_circuit_allows()
        self._respect_rate_limit(max_rpm=15)

        @retry_with_backoff(
            max_retries=self.ingestion_settings.retry_attempts,
            backoff_factor=1.5,
            retry_exceptions=(requests.RequestException, ValueError),
        )
        def _do_get() -> List[Dict[str, Any]]:
            resp = self._http.get(
                self.BASE_URL,
                params=params,
                headers=self.DEFAULT_HEADERS,
                timeout=self.ingestion_settings.timeout_seconds,
            )
            resp.raise_for_status()
            payload = resp.json()
            if not isinstance(payload, list):
                return []
            return payload

        try:
            rows = _do_get()
            self._record_success()
            return rows
        except Exception as exc:
            self._record_failure(exc)
            raise

    def fetch_latest(self, symbol: Optional[str] = None, limit: int = 50) -> List[RawNewsItem]:
        params: Dict[str, str] = {"index": "equities"}
        if symbol:
            params["symbol"] = yahoo_to_nse_symbol(symbol)
        rows = self._request_json(params)
        ing_iso = datetime.now(timezone.utc).isoformat()
        return [self._map_payload_row(r, ing_iso) for r in rows[:limit]]

    def fetch_historical(
        self,
        start_date: str,
        end_date: str,
        symbol: Optional[str] = None,
        limit: int = 200,
    ) -> List[RawNewsItem]:
        params: Dict[str, str] = {
            "index": "equities",
            "from_date": self._to_nse_date(start_date),
            "to_date": self._to_nse_date(end_date),
        }
        if symbol:
            params["symbol"] = yahoo_to_nse_symbol(symbol)
        rows = self._request_json(params)
        ing_iso = datetime.now(timezone.utc).isoformat()
        return [self._map_payload_row(r, ing_iso) for r in rows[:limit]]

