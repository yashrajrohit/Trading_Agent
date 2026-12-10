"""
Timestamp Normalization & Documented Precedence Policy for PS-08.

Precedence Order for `available_at_utc` (strictly point-in-time, zero backdating):
1. `EXCHDISSTIME`: Official NSE exchange dissemination timestamp (`exchdisstime`, IST).
2. `AN_DT`: Official NSE announcement timestamp (`an_dt`, IST) when `exchdisstime` is absent.
3. `RSS_PUBDATE_VERIFIED`: Valid parsed publication timestamp from official/established feed
   that is NOT future-dated (`published_at <= ingested_at + future_clock_skew_tolerance_seconds`).
4. `CONSERVATIVE_INGESTED_AT`: Ingestion timestamp (`ingested_at_utc`) used whenever publication
   timestamp is missing, unparseable, unreliable, or anomalously future-dated.

All internal comparisons convert to UTC ISO-8601 (`YYYY-MM-DDTHH:MM:SSZ` / `+00:00`), while
preserving raw timestamps, original timezone, and Asia/Kolkata presentation format.
"""

from datetime import datetime, timezone, timedelta
from email.utils import parsedate_to_datetime
from typing import Optional, Tuple, List

import pytz

from backend.news_intelligence.enums import TimestampQuality
from backend.news_intelligence.schemas import RawNewsItem, TimestampAudit
from backend.utils.helpers import MARKET_TZ


IST_TZ = MARKET_TZ


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def parse_timestamp_to_utc(raw_value: Optional[str], default_tz_ist: bool = False) -> Tuple[Optional[datetime], Optional[str]]:
    """
    Parse diverse Indian financial timestamp formats cleanly into timezone-aware UTC datetime.
    Returns (utc_datetime, detected_original_tz). Never fabricates missing timestamps.
    """
    if not raw_value or not str(raw_value).strip():
        return None, None
    s = str(raw_value).strip()

    # 1. Standard ISO-8601 (e.g., 2026-11-03T07:04:25Z or +05:30)
    try:
        iso_candidate = s[:-1] + "+00:00" if s.endswith("Z") else s
        dt = datetime.fromisoformat(iso_candidate)
        if dt.tzinfo is None:
            tz_label = "Asia/Kolkata(assumed)" if default_tz_ist else "NAIVE"
            dt = (IST_TZ if default_tz_ist else pytz.UTC).localize(dt) if hasattr(IST_TZ, "localize") else dt.replace(tzinfo=timezone.utc)
        else:
            tz_label = str(dt.tzinfo)
        return dt.astimezone(timezone.utc), tz_label
    except Exception:
        pass

    # 2. NSE & SEBI patterns
    known_formats = [
        "%d-%b-%Y %H:%M:%S",    # NSE API & NSE RSS: '11-Nov-2026 20:57:25'
        "%d-%b-%Y %H:%M",
        "%d-%m-%Y %H:%M:%S",
        "%d %b, %Y %z",         # SEBI without time: '11 Nov, 2026 +0530'
        "%d %b, %Y",
        "%a, %d %b %Y %H:%M:%S",  # RBI RSS without tz offset: 'Wed, 11 Nov 2026 18:10:00'
        "%Y-%m-%d %H:%M:%S",
        "%Y-%m-%d",
    ]
    for fmt in known_formats:
        try:
            dt = datetime.strptime(s, fmt)
            if dt.tzinfo is None:
                tz_obj = IST_TZ if default_tz_ist else timezone.utc
                dt = IST_TZ.localize(dt) if (default_tz_ist and hasattr(IST_TZ, "localize")) else dt.replace(tzinfo=tz_obj)
                tz_label = "Asia/Kolkata" if default_tz_ist else "UTC(assumed)"
            else:
                tz_label = str(dt.tzinfo)
            return dt.astimezone(timezone.utc), tz_label
        except Exception:
            continue

    # 3. RFC 2822 / HTTP-date / RSS standard (`Wed, 11 Nov 2026 19:28:35 +0530`)
    try:
        dt = parsedate_to_datetime(s)
        if dt is not None:
            if dt.tzinfo is None:
                dt = IST_TZ.localize(dt) if (default_tz_ist and hasattr(IST_TZ, "localize")) else dt.replace(tzinfo=timezone.utc)
                tz_label = "Asia/Kolkata" if default_tz_ist else "UTC(assumed)"
            else:
                tz_label = str(dt.tzinfo)
            return dt.astimezone(timezone.utc), tz_label
    except Exception:
        pass

    return None, None


class TimestampNormalizer:
    """Enforces point-in-time `available_at` precedence & anomaly detection."""

    def __init__(self, skew_tolerance_seconds: int = 120):
        self.skew_tolerance_seconds = skew_tolerance_seconds

    def normalize(
        self,
        raw: RawNewsItem,
        source_reliability: float = 0.75,
        is_official_indian_source: bool = False,
        existing_first_seen_utc: Optional[str] = None,
        existing_available_utc: Optional[str] = None,
    ) -> TimestampAudit:
        warnings: List[str] = []
        now_utc_dt = datetime.now(timezone.utc)

        ing_dt, _ = parse_timestamp_to_utc(raw.ingested_at_utc, default_tz_ist=False)
        if ing_dt is None:
            ing_dt = now_utc_dt
        ing_iso = ing_dt.isoformat()

        # Official NSE/SEBI/RBI timestamps without explicit offset are IST (+05:30)
        exch_dt, exch_tz = parse_timestamp_to_utc(raw.exchdisstime_raw, default_tz_ist=True)
        an_dt, an_tz = parse_timestamp_to_utc(raw.an_dt_raw, default_tz_ist=True)
        rss_dt, rss_tz = parse_timestamp_to_utc(raw.rss_pubdate_raw, default_tz_ist=is_official_indian_source)
        upd_dt, _ = parse_timestamp_to_utc(raw.updated_at_raw, default_tz_ist=is_official_indian_source)
        eff_dt, _ = parse_timestamp_to_utc(raw.event_effective_raw, default_tz_ist=is_official_indian_source)

        # Canonical publication time preserves best explicit publication source timestamp
        pub_dt = an_dt or rss_dt or exch_dt
        orig_tz = raw.original_timezone or an_tz or rss_tz or exch_tz

        skew = timedelta(seconds=self.skew_tolerance_seconds)
        available_dt: Optional[datetime] = None
        precedence_rule = "CONSERVATIVE_INGESTED_AT"
        quality = TimestampQuality.UNCERTAIN

        def _is_future(candidate: datetime) -> bool:
            return candidate > (ing_dt + skew)

        # Precedence 1: Official Exchange Dissemination Timestamp
        if exch_dt is not None:
            if _is_future(exch_dt):
                warnings.append("FUTURE_TIMESTAMP_ANOMALY: exchdisstime exceeds ingested_at + skew tolerance.")
                available_dt = ing_dt
                precedence_rule = "CONSERVATIVE_INGESTED_AT_FUTURE_GUARD"
                quality = TimestampQuality.UNCERTAIN
            else:
                available_dt = exch_dt
                precedence_rule = "EXCHDISSTIME"
                quality = TimestampQuality.HIGH
        # Precedence 2: Official Announcement Timestamp
        elif an_dt is not None:
            if _is_future(an_dt):
                warnings.append("FUTURE_TIMESTAMP_ANOMALY: an_dt exceeds ingested_at + skew tolerance.")
                available_dt = ing_dt
                precedence_rule = "CONSERVATIVE_INGESTED_AT_FUTURE_GUARD"
                quality = TimestampQuality.UNCERTAIN
            else:
                available_dt = an_dt
                precedence_rule = "AN_DT"
                quality = TimestampQuality.HIGH
        # Precedence 3: RSS / API pubDate from verified reliable source
        elif rss_dt is not None:
            if _is_future(rss_dt):
                warnings.append("FUTURE_TIMESTAMP_ANOMALY: pubDate exceeds ingested_at + skew tolerance.")
                available_dt = ing_dt
                precedence_rule = "CONSERVATIVE_INGESTED_AT_FUTURE_GUARD"
                quality = TimestampQuality.UNCERTAIN
            elif source_reliability >= 0.70 and orig_tz and "assumed" not in orig_tz:
                available_dt = rss_dt
                precedence_rule = "RSS_PUBDATE_VERIFIED"
                quality = TimestampQuality.HIGH if is_official_indian_source else TimestampQuality.MEDIUM
            elif is_official_indian_source:
                available_dt = rss_dt
                precedence_rule = "RSS_PUBDATE_OFFICIAL_IST"
                quality = TimestampQuality.HIGH
            else:
                # Uncertain timezone or lower reliability -> conservative ingestion time
                available_dt = ing_dt
                precedence_rule = "CONSERVATIVE_INGESTED_AT_UNVERIFIED_TZ"
                quality = TimestampQuality.LOW
                warnings.append("Publication timezone assumed/untrusted; defaulted available_at to ingested_at.")
        # Precedence 4: Missing timestamp fallback
        else:
            available_dt = ing_dt
            precedence_rule = "CONSERVATIVE_INGESTED_AT_MISSING_PUBDATE"
            quality = TimestampQuality.MISSING
            warnings.append("MISSING_PUBLICATION_TIMESTAMP: Used ingested_at conservatively for available_at.")

        # Check impossible sequence: updated_at < published_at
        if pub_dt is not None and upd_dt is not None and upd_dt < pub_dt:
            warnings.append("IMPOSSIBLE_TIMESTAMP_SEQUENCE: updated_at < published_at.")
            if quality == TimestampQuality.HIGH:
                quality = TimestampQuality.MEDIUM

        # Never retroactively overwrite first_seen / earlier decision-time availability on revision
        first_seen_iso = existing_first_seen_utc or ing_iso
        if existing_available_utc:
            available_iso = existing_available_utc
            precedence_rule = f"{precedence_rule}_PRESERVED_ORIGINAL_AVAILABLE_AT"
        else:
            available_iso = available_dt.isoformat()

        avail_parsed, _ = parse_timestamp_to_utc(available_iso)
        assert avail_parsed is not None
        avail_ist = avail_parsed.astimezone(IST_TZ).isoformat()

        return TimestampAudit(
            exchdisstime_raw=raw.exchdisstime_raw,
            an_dt_raw=raw.an_dt_raw,
            rss_pubdate_raw=raw.rss_pubdate_raw,
            original_timezone=orig_tz,
            published_at_utc=pub_dt.isoformat() if pub_dt else None,
            updated_at_utc=upd_dt.isoformat() if upd_dt else None,
            ingested_at_utc=ing_iso,
            first_seen_at_utc=first_seen_iso,
            available_at_utc=available_iso,
            available_at_ist=avail_ist,
            event_effective_at_utc=eff_dt.isoformat() if eff_dt else None,
            precedence_rule_applied=precedence_rule,
            timestamp_quality=quality,
            warnings=warnings,
        )

