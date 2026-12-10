"""
Event Novelty & Information Content Service for PS-08 (0-100).
Strictly decoupled from event importance: measures incremental information content relative
to prior cluster articles and revisions without conflating novelty with market impact.
"""

from typing import Optional
from backend.news_intelligence.enums import NoveltyLevel
from backend.news_intelligence.schemas import NoveltyOutput


class EventNoveltyService:
    """Evaluates whether an event is new, a material update, a minor update, or repeated info."""

    def __init__(self, version: str = "ps08_nov_v1.0"):
        self.version = version

    def score(
        self,
        is_new_cluster: bool,
        max_prior_similarity: float,
        prior_cluster_articles: int = 0,
        has_new_financial_figures: bool = False,
        is_revision: bool = False,
    ) -> NoveltyOutput:
        if is_new_cluster and prior_cluster_articles == 0:
            return NoveltyOutput(
                novelty_score=95.0,
                novelty_level=NoveltyLevel.NEW_EVENT,
                similarity_to_prior=round(max_prior_similarity, 4),
                prior_cluster_article_count=0,
                reason="First observed article/announcement creating a new event cluster.",
                novelty_version=self.version,
            )

        if max_prior_similarity >= 0.90 and not has_new_financial_figures and not is_revision:
            return NoveltyOutput(
                novelty_score=10.0,
                novelty_level=NoveltyLevel.REPEATED_INFORMATION,
                similarity_to_prior=round(max_prior_similarity, 4),
                prior_cluster_article_count=prior_cluster_articles,
                reason="High textual overlap with prior cluster item; no new quantitative disclosure.",
                novelty_version=self.version,
            )

        if has_new_financial_figures or (is_revision and max_prior_similarity < 0.85):
            return NoveltyOutput(
                novelty_score=72.0,
                novelty_level=NoveltyLevel.MATERIAL_UPDATE,
                similarity_to_prior=round(max_prior_similarity, 4),
                prior_cluster_article_count=prior_cluster_articles,
                reason="Related to existing story cluster but supplies new quantitative figures or revision.",
                novelty_version=self.version,
            )

        return NoveltyOutput(
            novelty_score=40.0,
            novelty_level=NoveltyLevel.MINOR_UPDATE,
            similarity_to_prior=round(max_prior_similarity, 4),
            prior_cluster_article_count=prior_cluster_articles,
            reason="Follow-up coverage on existing event cluster with moderate incremental difference.",
            novelty_version=self.version,
        )

