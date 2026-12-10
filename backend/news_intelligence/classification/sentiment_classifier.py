"""
Context-Aware Deterministic Financial Sentiment Engine for PS-08.
Strict architectural rule: Sentiment expresses tone/news favorability ONLY — it is NEVER
automatically treated as a buy/sell price instruction without expectations, pricing-in, and risk context.
"""

import re
from datetime import datetime, timezone
from typing import Dict, List, Optional, Tuple

from backend.news_intelligence.enums import (
    EventType,
    ExpectedImpactDirection,
    ReviewStatus,
    SentimentLabel,
)
from backend.news_intelligence.schemas import NormalizedArticle, SentimentOutput


_POS_PHRASES: Dict[str, float] = {
    "beat expectations": 0.70, "beats estimate": 0.70, "better than expected": 0.65,
    "record profit": 0.75, "profit jumped": 0.65, "profit rose": 0.55,
    "revenue grew": 0.50, "strong growth": 0.60, "margin expansion": 0.60,
    "order win": 0.60, "bagged order": 0.65, "contract win": 0.60,
    "interim dividend": 0.45, "special dividend": 0.55, "buyback": 0.55,
    "usfda approval": 0.70, "receives approval": 0.55, "cci approval": 0.55,
    "rating upgrade": 0.65, "upgrades rating": 0.60, "debt reduction": 0.50,
    "raises outlook": 0.65, "loss narrows": 0.45, "narrows loss": 0.45,
}

_NEG_PHRASES: Dict[str, float] = {
    "missed estimates": -0.70, "below expectations": -0.60, "profit fell": -0.60,
    "profit declines": -0.60, "pat drops": -0.60, "loss widens": -0.75,
    "quarterly loss": -0.65, "margin contraction": -0.55, "order cancelled": -0.75,
    "penalty imposed": -0.65, "fine imposed": -0.60, "tax demand": -0.50,
    "show cause notice": -0.55, "investigation": -0.65, "insolvency": -0.90,
    "loan default": -0.90, "rating downgrade": -0.70, "downgrades rating": -0.65,
    "cuts outlook": -0.65, "plant shutdown": -0.60, "resigns": -0.35,
    "cancel": -0.45, "suspension": -0.65,
}

_NEGATIONS = ("not ", "no ", "neither ", "without ", "fails to ", "failed to ", "unable to ")


class DeterministicSentimentAnalyzer:
    """Financial lexicon + phrase-level negation & expectation-caveat sentiment scorer."""

    def __init__(self, model_version: str = "ps08_sent_v1.0", minimum_confidence: float = 0.65):
        self.model_version = model_version
        self.minimum_confidence = minimum_confidence

    def analyze(
        self,
        article: NormalizedArticle,
        event_type: Optional[EventType] = None,
    ) -> SentimentOutput:
        text = f"{article.headline}. {article.summary_text or ''}".lower()
        now_utc = datetime.now(timezone.utc).isoformat()

        pos_hits: List[Tuple[str, float]] = []
        neg_hits: List[Tuple[str, float]] = []
        notes: List[str] = []

        for phrase, wt in _POS_PHRASES.items():
            idx = text.find(phrase)
            if idx != -1:
                prefix = text[max(0, idx - 22) : idx]
                if any(neg in prefix for neg in _NEGATIONS):
                    neg_hits.append((f"negated:{phrase}", -wt * 0.7))
                    notes.append(f"Negation flipped '{phrase}'.")
                else:
                    pos_hits.append((phrase, wt))

        for phrase, wt in _NEG_PHRASES.items():
            idx = text.find(phrase)
            if idx != -1:
                prefix = text[max(0, idx - 22) : idx]
                if any(neg in prefix for neg in _NEGATIONS):
                    pos_hits.append((f"negated:{phrase}", -wt * 0.5))
                    notes.append(f"Negation softened '{phrase}'.")
                else:
                    neg_hits.append((phrase, wt))

        # Routine compliance/conference filings carry neutral disclosure tone unless explicit cues appear
        routine_neutral = {
            EventType.COMPLIANCE_EVENT,
            EventType.EARNINGS_CALL,
            EventType.RESULTS_ANNOUNCEMENT,
            EventType.BOARD_CHANGE,
        }
        has_both = bool(pos_hits and neg_hits)

        if not pos_hits and not neg_hits:
            if event_type in routine_neutral:
                return SentimentOutput(
                    sentiment_label=SentimentLabel.NEUTRAL,
                    sentiment_score=0.0,
                    confidence=0.80,
                    expected_direction=ExpectedImpactDirection.NEUTRAL,
                    method="DETERMINISTIC_FINANCIAL_LEXICON",
                    model_version=self.model_version,
                    evidence_spans=["Routine statutory/corporate disclosure without directional language."],
                    contextual_notes=["Routine disclosure marked NEUTRAL; does not imply market reaction."],
                    processed_at_utc=now_utc,
                    review_status=ReviewStatus.AUTO_ACCEPTED,
                )
            return SentimentOutput(
                sentiment_label=SentimentLabel.UNCERTAIN,
                sentiment_score=None,
                confidence=0.35,
                expected_direction=ExpectedImpactDirection.UNCERTAIN,
                method="DETERMINISTIC_FINANCIAL_LEXICON",
                model_version=self.model_version,
                evidence_spans=[],
                contextual_notes=["Insufficient explicit directional financial cues; preserved as UNCERTAIN."],
                processed_at_utc=now_utc,
                review_status=ReviewStatus.PENDING_REVIEW,
            )

        raw_pos = sum(w for _, w in pos_hits)
        raw_neg = sum(w for _, w in neg_hits)
        net_score = max(-1.0, min(1.0, round(raw_pos + raw_neg, 4)))

        if has_both and abs(net_score) < 0.25:
            label = SentimentLabel.MIXED
            direction = ExpectedImpactDirection.MIXED_OR_TWO_SIDED
            conf = 0.62
            notes.append("Conflicting positive and negative financial signals detected (MIXED).")
        elif net_score >= 0.15:
            label = SentimentLabel.POSITIVE
            direction = ExpectedImpactDirection.POTENTIALLY_POSITIVE
            conf = min(0.92, 0.62 + 0.30 * abs(net_score))
        elif net_score <= -0.15:
            label = SentimentLabel.NEGATIVE
            direction = ExpectedImpactDirection.POTENTIALLY_NEGATIVE
            conf = min(0.94, 0.62 + 0.30 * abs(net_score))
        else:
            label = SentimentLabel.NEUTRAL
            direction = ExpectedImpactDirection.NEUTRAL
            conf = 0.65

        if "already priced" in text or "below expectations" in text:
            notes.append("Expectations/priced-in nuance present; positive text may not translate to positive return.")
            conf = min(conf, 0.68)

        evidence = [f"{p} ({w:+.2f})" for p, w in (pos_hits + neg_hits)]
        rev = ReviewStatus.AUTO_ACCEPTED if conf >= self.minimum_confidence else ReviewStatus.PENDING_REVIEW
        return SentimentOutput(
            sentiment_label=label,
            sentiment_score=net_score,
            confidence=round(conf, 4),
            expected_direction=direction,
            method="DETERMINISTIC_FINANCIAL_LEXICON",
            model_version=self.model_version,
            evidence_spans=evidence,
            contextual_notes=notes,
            processed_at_utc=now_utc,
            review_status=rev,
        )
