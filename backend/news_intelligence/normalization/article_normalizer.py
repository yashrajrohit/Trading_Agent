"""
ArticleNormalizer converting RawNewsItem into canonical, immutable, traceable NormalizedArticle.
Preserves original headline/summary separately, validates timestamps without look-ahead,
normalizes URLs, computes stable hashes, and flags empty/invalid articles.
"""

from typing import Optional

from backend.news_intelligence.enums import IngestionStatus
from backend.news_intelligence.normalization.text_normalizer import (
    canonical_headline_key,
    normalize_text,
)
from backend.news_intelligence.normalization.timestamp_normalizer import TimestampNormalizer
from backend.news_intelligence.normalization.url_normalizer import normalize_url
from backend.news_intelligence.processing.extraction_service import FinancialFigureExtractor
from backend.news_intelligence.schemas import NormalizedArticle, RawNewsItem
from backend.news_intelligence.utils.hashing import canonical_hash, text_sha256


class ArticleNormalizer:
    """Produces NormalizedArticle from RawNewsItem without destroying raw source fields."""

    def __init__(
        self,
        skew_tolerance_seconds: int = 120,
    ):
        self.ts_normalizer = TimestampNormalizer(skew_tolerance_seconds=skew_tolerance_seconds)
        self.extractor = FinancialFigureExtractor()

    def normalize(
        self,
        raw: RawNewsItem,
        source_reliability: float = 0.75,
        is_official_indian_source: bool = False,
        existing_first_seen_utc: Optional[str] = None,
        existing_available_utc: Optional[str] = None,
    ) -> NormalizedArticle:
        clean_headline = normalize_text(raw.headline)
        clean_summary = normalize_text(raw.summary_text) if raw.summary_text else None
        clean_url = normalize_url(raw.canonical_url)
        clean_att = normalize_url(raw.attachment_url)

        ts_audit = self.ts_normalizer.normalize(
            raw=raw,
            source_reliability=source_reliability,
            is_official_indian_source=is_official_indian_source,
            existing_first_seen_utc=existing_first_seen_utc,
            existing_available_utc=existing_available_utc,
        )

        head_key = canonical_headline_key(clean_headline)
        headline_hash = text_sha256(head_key, 32)
        content_hash = canonical_hash(
            {
                "headline": clean_headline,
                "summary": clean_summary or "",
                "attachment": clean_att or "",
                "category": raw.category_hint or "",
            },
            length=32,
        )

        # Stable deterministic article identifier anchored to source + canonical provider key or content identity
        identity_basis = (
            f"{raw.source_id}::{raw.provider_article_id}"
            if raw.provider_article_id
            else (f"{raw.source_id}::{clean_url}" if clean_url else f"{raw.source_id}::{headline_hash}::{ts_audit.published_at_utc or ts_audit.ingested_at_utc}")
        )
        article_id = f"ART_{text_sha256(identity_basis, 16).upper()}"

        status = IngestionStatus.NORMALIZED
        if not clean_headline:
            status = IngestionStatus.INVALID

        combined_text = f"{clean_headline}. {clean_summary or ''}".strip()
        figures = self.extractor.extract(combined_text) if clean_headline else []

        return NormalizedArticle(
            article_id=article_id,
            source_id=raw.source_id,
            provider_article_id=raw.provider_article_id,
            canonical_url=clean_url,
            attachment_url=clean_att,
            content_hash=content_hash,
            headline_hash=headline_hash,
            primary_symbol_hint=(raw.symbol_hint.strip().upper() if raw.symbol_hint else None),
            isin_hint=(raw.isin_hint.strip().upper() if raw.isin_hint else None),
            category_hint=raw.category_hint,
            headline=clean_headline,
            summary_text=clean_summary,
            original_headline=raw.headline,
            original_summary=raw.summary_text,
            timestamps=ts_audit,
            ingestion_status=status,
            financial_figures=figures,
            raw_payload=raw.raw_payload,
        )

