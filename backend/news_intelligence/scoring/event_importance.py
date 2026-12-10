"""
Explainable Event Importance Scoring Engine for PS-08 (0-100).
Decoupled completely from directional sentiment and novelty: a neutral insolvency filing or
negative regulatory order scores CRITICAL/HIGH importance, whereas routine noise scores LOW.
"""

from typing import Dict, List

from backend.news_intelligence.enums import EventType, ImportanceLevel, NoveltyLevel
from backend.news_intelligence.schemas import (
    EntityMatch,
    EventClassificationOutput,
    ExtractedFinancialFigure,
    ImportanceOutput,
    NoveltyOutput,
)


_BASE_MATERIALITY: Dict[EventType, float] = {
    EventType.INSOLVENCY: 95.0,
    EventType.DEFAULT: 94.0,
    EventType.MERGER: 86.0,
    EventType.ACQUISITION: 82.0,
    EventType.DEMERGER: 82.0,
    EventType.BUYBACK: 76.0,
    EventType.EARNINGS_BEAT: 76.0,
    EventType.EARNINGS_MISS: 78.0,
    EventType.RESULTS_ANNOUNCEMENT: 70.0,
    EventType.GUIDANCE_CHANGE: 78.0,
    EventType.REGULATORY_PENALTY: 74.0,
    EventType.REGULATORY_APPROVAL: 74.0,
    EventType.INVESTIGATION: 82.0,
    EventType.LARGE_ORDER: 74.0,
    EventType.ORDER_CANCELLATION: 78.0,
    EventType.CONTRACT_WIN: 70.0,
    EventType.CAPACITY_SHUTDOWN: 76.0,
    EventType.CEO_CHANGE: 76.0,
    EventType.CFO_CHANGE: 72.0,
    EventType.CREDIT_RATING_CHANGE: 72.0,
    EventType.RBI_POLICY: 84.0,
    EventType.BUDGET_EVENT: 82.0,
    EventType.DIVIDEND: 62.0,
    EventType.STOCK_SPLIT: 60.0,
    EventType.BONUS_ISSUE: 64.0,
    EventType.FUNDRAISING: 68.0,
    EventType.CAPACITY_EXPANSION: 62.0,
    EventType.ANALYST_UPGRADE: 48.0,
    EventType.ANALYST_DOWNGRADE: 50.0,
    EventType.BROKERAGE_REPORT: 38.0,
    EventType.EARNINGS_CALL: 35.0,
    EventType.COMPLIANCE_EVENT: 22.0,
    EventType.MARKET_COMMENTARY: 20.0,
    EventType.RUMOR: 18.0,
    EventType.UNKNOWN_EVENT: 25.0,
}


class EventImportanceService:
    """Computes transparent multi-factor importance score (0-100) with itemized factors."""

    def __init__(
        self,
        high_threshold: float = 70.0,
        critical_threshold: float = 90.0,
        version: str = "ps08_imp_v1.0",
    ):
        self.high_threshold = high_threshold
        self.critical_threshold = critical_threshold
        self.version = version

    def score(
        self,
        classification: EventClassificationOutput,
        entities: List[EntityMatch],
        figures: List[ExtractedFinancialFigure],
        source_reliability: float,
        novelty: NoveltyOutput,
    ) -> ImportanceOutput:
        if classification.primary_event_type == EventType.UNKNOWN_EVENT and not entities:
            return ImportanceOutput(
                importance_score=0.0,
                importance_level=ImportanceLevel.UNKNOWN,
                confidence=0.3,
                factors={},
                evidence=["Unknown event with unresolved entities."],
                scoring_version=self.version,
            )

        base_mat = _BASE_MATERIALITY.get(classification.primary_event_type, 40.0)
        # Financial magnitude boost when large INR Cr / % numbers appear explicitly
        mag_boost = 0.0
        for fig in figures:
            if fig.unit == "CRORE" and fig.value >= 100.0:
                mag_boost = max(mag_boost, 10.0)
            elif fig.unit == "CRORE" and fig.value >= 10.0:
                mag_boost = max(mag_boost, 5.0)
            elif fig.unit == "PERCENT" and abs(fig.value) >= 15.0:
                mag_boost = max(mag_boost, 6.0)

        # Official disclosures score higher on source reliability than rumor/media commentary
        src_adj = round((source_reliability - 0.75) * 20.0, 2)
        entity_adj = 4.0 if any(e.entity_type.value == "COMPANY" and not e.review_required for e in entities) else -4.0

        # Repeated syndicated copy gets modest redundancy dampening without erasing intrinsic materiality
        nov_adj = -10.0 if novelty.novelty_level == NoveltyLevel.REPEATED_INFORMATION else (
            4.0 if novelty.novelty_level == NoveltyLevel.NEW_EVENT else 0.0
        )

        total = max(0.0, min(100.0, round(base_mat + mag_boost + src_adj + entity_adj + nov_adj, 2)))

        if total >= self.critical_threshold:
            level = ImportanceLevel.CRITICAL
        elif total >= self.high_threshold:
            level = ImportanceLevel.HIGH
        elif total >= 40.0:
            level = ImportanceLevel.MODERATE
        else:
            level = ImportanceLevel.LOW

        factors = {
            "base_event_materiality": base_mat,
            "financial_magnitude_boost": mag_boost,
            "source_reliability_adj": src_adj,
            "entity_specificity_adj": entity_adj,
            "novelty_redundancy_adj": nov_adj,
        }
        evidence = [
            f"Primary event type '{classification.primary_event_type.value}' base materiality={base_mat}.",
            f"Source reliability={source_reliability:.2f} (adj={src_adj:+.1f}); figures={len(figures)} (boost={mag_boost:+.1f}).",
        ]
        conf = round(min(0.95, 0.5 * classification.confidence + 0.5 * source_reliability), 4)
        return ImportanceOutput(
            importance_score=total,
            importance_level=level,
            confidence=conf,
            factors=factors,
            evidence=evidence,
            scoring_version=self.version,
        )

