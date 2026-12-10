"""
Exact Deduplication & Revision Detection for PS-08.
Preserves canonical article records and detects modified revisions without silent overwriting.
"""

from typing import Dict, Optional, Tuple
from backend.news_intelligence.schemas import NormalizedArticle


class ExactDeduplicator:
    """Checks exact article identity via provider ID, canonical URL, content hash, and headline hash."""

    @staticmethod
    def classify_against_existing(
        incoming: NormalizedArticle,
        existing_row: Optional[Dict[str, str]],
    ) -> Tuple[str, Optional[str]]:
        """
        Compare incoming NormalizedArticle against an existing article summary dict.
        Returns action in {'NEW', 'DUPLICATE', 'REVISION'} and optional matched article_id.
        """
        if existing_row is None:
            return "NEW", None
        if existing_row["content_hash"] == incoming.content_hash:
            return "DUPLICATE", existing_row["article_id"]
        return "REVISION", existing_row["article_id"]

