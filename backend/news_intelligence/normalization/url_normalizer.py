"""
Canonical URL normalization stripping tracking parameters while rejecting unsafe schemes.
"""

from typing import Optional
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse


_TRACKING_PARAMS = {
    "utm_source", "utm_medium", "utm_campaign", "utm_term", "utm_content",
    "fbclid", "gclid", "mc_cid", "mc_eid", "ref", "src",
}


def normalize_url(url: Optional[str]) -> Optional[str]:
    if not url or not str(url).strip():
        return None
    raw = str(url).strip()
    try:
        parsed = urlparse(raw)
        if parsed.scheme.lower() not in {"http", "https"} or not parsed.netloc:
            return None
        clean_qs = [
            (k, v)
            for k, v in parse_qsl(parsed.query, keep_blank_values=False)
            if k.lower() not in _TRACKING_PARAMS
        ]
        clean = parsed._replace(
            scheme=parsed.scheme.lower(),
            netloc=parsed.netloc.lower(),
            query=urlencode(clean_qs, doseq=True),
            fragment="",
        )
        out = urlunparse(clean)
        return out.rstrip("/") if clean.path == "/" else out
    except Exception:
        return None

