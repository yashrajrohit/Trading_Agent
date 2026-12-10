"""
Story Clustering Service grouping related/syndicated coverage without deleting sources.
"""

from datetime import datetime
from typing import Dict, List, Optional, Tuple

from backend.news_intelligence.deduplication.near_duplicate import jaccard_similarity
from backend.news_intelligence.normalization.timestamp_normalizer import parse_timestamp_to_utc
from backend.news_intelligence.schemas import NormalizedArticle
from backend.news_intelligence.utils.hashing import text_sha256


class StoryClusterer:
    """Assigns cluster_id cleanly based on symbol + time proximity + headline/URL similarity."""

    def __init__(self, similarity_threshold: float = 0.68, window_hours: int = 72):
        self.similarity_threshold = similarity_threshold
        self.window_hours = window_hours

    def find_or_create_cluster(
        self,
        article: NormalizedArticle,
        symbol_hint: Optional[str],
        recent_clusters: List[Dict[str, str]],
    ) -> Tuple[str, bool, float]:
        """
        Match `article` to an existing recent cluster if within `window_hours` and
        above `similarity_threshold`. Returns (cluster_id, is_new_cluster, max_similarity).
        """
        art_dt, _ = parse_timestamp_to_utc(article.timestamps.available_at_utc)
        best_sim = 0.0
        best_cluster: Optional[str] = None

        for cl in recent_clusters:
            # Prefer matching same symbol when symbol is known, or macro->macro
            if symbol_hint and cl.get("primary_symbol") and cl["primary_symbol"] != symbol_hint:
                continue
            cl_dt, _ = parse_timestamp_to_utc(cl.get("latest_seen_at_utc"))
            if art_dt and cl_dt:
                diff_h = abs((art_dt - cl_dt).total_seconds()) / 3600.0
                if diff_h > self.window_hours:
                    continue

            sim = jaccard_similarity(article.headline, cl["canonical_headline"])
            if sim > best_sim:
                best_sim = sim
                best_cluster = cl["cluster_id"]

        if best_cluster and best_sim >= self.similarity_threshold:
            return best_cluster, False, best_sim

        sym_part = symbol_hint or "GEN"
        new_cid = f"CLU_{text_sha256(f'{sym_part}::{article.headline_hash}::{article.timestamps.first_seen_at_utc}', 14).upper()}"
        return new_cid, True, best_sim
