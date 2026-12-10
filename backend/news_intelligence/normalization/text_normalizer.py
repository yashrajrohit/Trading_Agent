"""
HTML cleanup, Unicode NFC normalization, encoding hardening, and token helpers for PS-08.
"""

import html
import re
import unicodedata
from typing import Optional

from bs4 import BeautifulSoup


_WHITESPACE_RE = re.compile(r"\s+")
_PUNCT_RE = re.compile(r"[^a-z0-9\s]")


def normalize_text(text: Optional[str]) -> str:
    if not text:
        return ""
    s = str(text)
    if "<" in s and ">" in s:
        try:
            s = BeautifulSoup(s, "html.parser").get_text(" ", strip=True)
        except Exception:
            pass
    s = html.unescape(s)
    s = unicodedata.normalize("NFKC", s)
    s = _WHITESPACE_RE.sub(" ", s).strip()
    return s


def canonical_headline_key(headline: str) -> str:
    cleaned = _PUNCT_RE.sub(" ", normalize_text(headline).lower())
    return _WHITESPACE_RE.sub(" ", cleaned).strip()

