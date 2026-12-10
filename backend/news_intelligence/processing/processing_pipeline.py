"""
Unified Deterministic-First Processing Pipeline for PS-08.
Transforms NormalizedArticle -> StructuredFinancialEvent cleanly separating entity resolution,
event taxonomy classification, sentiment, importance, novelty, source reliability, and optional LLM escalation.
"""

from datetime import datetime, timezone
from typing import Dict, List, Optional

from backend.news_intelligence.classification.event_classifier import FinancialEventClassifier
from backend.news_intelligence.classification.sentiment_classifier import DeterministicSentimentAnalyzer
from backend.news_intelligence.config import NewsIntelligenceConfig
from backend.news_intelligence.deduplication.story_clustering import StoryClusterer
from backend.news_intelligence.entity_resolution.company_registry import CompanyEntityRegistry
from backend.news_intelligence.entity_resolution.entity_matcher import EntityMatcher
from backend.news_intelligence.enums import ReviewStatus, SourceOfficialTier
from backend.news_intelligence.processing.llm_processor import UntrustedLLMProcessor
from backend.news_intelligence.schemas import NormalizedArticle, StructuredFinancialEvent
from backend.news_intelligence.scoring.event_importance import EventImportanceService
from backend.news_intelligence.scoring.novelty_scoring import EventNoveltyService
from backend.news_intelligence.utils.hashing import text_sha256


class NewsProcessingPipeline:
    """Orchestrates deterministic classification, sentiment, importance & novelty."""

    def __init__(
        self,
        config: Optional[NewsIntelligenceConfig] = None,
        entity_registry: Optional[CompanyEntityRegistry] = None,
        llm_processor: Optional[UntrustedLLMProcessor] = None,
    ):
        self.config = config or NewsIntelligenceConfig()
        self.entity_registry = entity_registry or CompanyEntityRegistry()
        self.entity_matcher = EntityMatcher(
            registry=self.entity_registry,
            minimum_confidence=self.config.entity_resolution.minimum_confidence,
        )
        self.clusterer = StoryClusterer(
            similarity_threshold=self.config.deduplication.near_duplicate_jaccard_threshold,
            window_hours=self.config.deduplication.cluster_window_hours,
        )
        self.event_classifier = FinancialEventClassifier(
            model_version=self.config.processing.classification_version,
        )
        self.sentiment_analyzer = DeterministicSentimentAnalyzer(
            model_version=self.config.processing.sentiment_version,
            minimum_confidence=self.config.sentiment.minimum_confidence,
        )
        self.importance_service = EventImportanceService(
            high_threshold=self.config.event_importance.minimum_high_importance_score,
            critical_threshold=self.config.event_importance.minimum_critical_score,
            version=self.config.processing.importance_version,
        )
        self.novelty_service = EventNoveltyService(version=self.config.processing.novelty_version)
        self.llm_processor = llm_processor or UntrustedLLMProcessor(settings=self.config.processing)

    def process_article(
        self,
        article: NormalizedArticle,
        source_reliability: float = 0.75,
        source_tier: SourceOfficialTier = SourceOfficialTier.SECONDARY,
        recent_clusters: Optional[List[Dict[str, str]]] = None,
        is_revision: bool = False,
    ) -> StructuredFinancialEvent:
        now_utc = datetime.now(timezone.utc).isoformat()

        entities = self.entity_matcher.resolve(article)
        comp_matches = [e for e in entities if e.yahoo_symbol]
        primary_y = comp_matches[0].yahoo_symbol if len(comp_matches) == 1 else (comp_matches[0].yahoo_symbol if comp_matches else None)
        primary_nse = comp_matches[0].nse_symbol if len(comp_matches) >= 1 else None
        primary_sec = comp_matches[0].sector if comp_matches else None
        ent_conf = max((e.confidence for e in entities), default=0.0)

        # Story Clustering
        cluster_id = article.cluster_id
        is_new_cluster = True
        max_sim = 0.0
        prior_count = 0
        if self.config.deduplication.story_clustering and recent_clusters is not None:
            matched_cid, is_new_cluster, max_sim = self.clusterer.find_or_create_cluster(
                article=article,
                symbol_hint=primary_nse or article.primary_symbol_hint,
                recent_clusters=recent_clusters,
            )
            cluster_id = cluster_id or matched_cid
            if not is_new_cluster:
                matching = [c for c in recent_clusters if c["cluster_id"] == cluster_id]
                prior_count = int(matching[0].get("article_count", 1)) if matching else 1
        elif not cluster_id:
            cluster_id = f"CLU_{text_sha256(article.article_id, 14).upper()}"

        # Deterministic Event Classification & Sentiment (Layer 1)
        cls_out = self.event_classifier.classify(article)
        sent_out = self.sentiment_analyzer.analyze(article, event_type=cls_out.primary_event_type)

        # Novelty & Explainable Importance (decoupled!)
        nov_out = self.novelty_service.score(
            is_new_cluster=is_new_cluster,
            max_prior_similarity=max_sim,
            prior_cluster_articles=prior_count,
            has_new_financial_figures=bool(article.financial_figures),
            is_revision=is_revision,
        )
        imp_out = self.importance_service.score(
            classification=cls_out,
            entities=entities,
            figures=article.financial_figures,
            source_reliability=source_reliability,
            novelty=nov_out,
        )

        # Optional Untrusted LLM escalation ONLY if explicitly enabled and deterministic confidence is low
        if self.llm_processor.is_enabled and (cls_out.confidence < 0.70 or sent_out.confidence < 0.65):
            try:
                llm_out = self.llm_processor.process_article(article.headline, article.summary_text)
                if llm_out:
                    cls_out = cls_out.model_copy(
                        update={
                            "primary_event_type": llm_out["event_type"],
                            "confidence": llm_out["confidence"],
                            "classification_method": "LLM_VALIDATED",
                            "model_version": self.config.processing.llm_model_name or "llm_validated",
                        }
                    )
                    sent_out = sent_out.model_copy(
                        update={
                            "sentiment_label": llm_out["sentiment_label"],
                            "sentiment_score": llm_out["sentiment_score"],
                            "confidence": llm_out["confidence"],
                            "method": "LLM_VALIDATED",
                            "evidence_spans": sent_out.evidence_spans + llm_out["evidence_spans"],
                        }
                    )
            except Exception as exc:
                sent_out.contextual_notes.append(f"LLM fallback skipped cleanly: {exc}")

        review_required = (
            any(e.review_required for e in entities)
            or cls_out.review_status == ReviewStatus.PENDING_REVIEW
            or sent_out.review_status == ReviewStatus.PENDING_REVIEW
        )
        overall_review = ReviewStatus.PENDING_REVIEW if review_required else ReviewStatus.AUTO_ACCEPTED

        ev_id = f"EVT_{text_sha256(f'{article.article_id}::{cls_out.model_version}', 14).upper()}"
        return StructuredFinancialEvent(
            event_id=ev_id,
            event_type=cls_out.primary_event_type,
            event_subtype=cls_out.event_subtype,
            event_description=cls_out.event_description,
            secondary_event_types=cls_out.secondary_event_types,
            entities=entities,
            primary_symbol=primary_y,
            primary_nse_symbol=primary_nse,
            primary_sector=primary_sec,
            source_id=article.source_id,
            source_official_tier=source_tier,
            source_article_ids=[article.article_id],
            story_cluster_id=cluster_id,
            published_at_utc=article.timestamps.published_at_utc,
            available_at_utc=article.timestamps.available_at_utc,
            event_effective_at_utc=article.timestamps.event_effective_at_utc,
            ingested_at_utc=article.timestamps.ingested_at_utc,
            processed_at_utc=now_utc,
            timestamp_quality=article.timestamps.timestamp_quality,
            sentiment=sent_out,
            importance=imp_out,
            novelty=nov_out,
            entity_confidence=round(ent_conf, 4),
            classification_confidence=cls_out.confidence,
            source_reliability=round(source_reliability, 4),
            financial_values=article.financial_figures,
            event_evidence=cls_out.supporting_evidence,
            classification_version=cls_out.model_version,
            processing_version=self.config.processing.processing_version,
            event_status="ACTIVE",
            review_status=overall_review,
            created_at_utc=now_utc,
            updated_at_utc=now_utc,
        )

