"""
Lightweight Token-Shingle Near-Duplicate & Headline Similarity Estimator for PS-08.
"""

import re
from typing import Set
from backend.news_intelligence.normalization.text_normalizer import canonical_headline_key


_STOP_WORDS = {
    "the", "a", "an", "and", "or", "in", "on", "at", "for", "of", "to", "with",
    "ltd", "limited", "has", "informed", "exchange", "about", "shares", "stock",
}


def token_set(text: str) -> Set[str]:
    key = canonical_headline_key(text)
    return {t for t in key.split() if len(t) > 1 and t not in _STOP_WORDS}


def jaccard_similarity(text_a: str, text_b: str) -> float:
    a = token_set(text_a)
    b = token_set(text_b)
    if not a or not b:
        return 0.0
    inter = len(a & b)
    union = len(a | b)
    return round(inter / union, 4) if union else 0.0

