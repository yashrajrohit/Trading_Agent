"""
Strict Point-in-Time Event Availability Filter for PS-08A Strategy Research.
Fundamental Non-Negotiable Invariant:
    event.available_at_utc <= decision_timestamp_utc
Future disclosures, future revisions, and unverified timestamps are NEVER allowed
to leak into earlier strategy entry decisions.
"""

from datetime import datetime, timedelta
from typing import Dict, List, Optional

from backend.event_risk_research.config import EventRiskPolicyConfig
from backend.event_risk_research.enums import (
    EventRiskPolicyType,
    FilterDecisionType,
    MissingEventBehavior,
)
from backend.event_risk_research.schemas import EventPolicyEvaluationDecision
from backend.news_intelligence.enums import EventType, TimestampQuality
from backend.news_intelligence.normalization.timestamp_normalizer import (
    IST_TZ,
    parse_timestamp_to_utc,
)
from backend.news_intelligence.repositories.news_repository import NewsIntelligenceRepository
from backend.news_intelligence.schemas import StructuredFinancialEvent


class PointInTimeEventFilter:
    """Evaluates whether an entry on `symbol` at `decision_timestamp_utc` is restricted by policy."""

    def __init__(
        self,
        news_repository: Optional[NewsIntelligenceRepository] = None,
        preloaded_events: Optional[List[StructuredFinancialEvent]] = None,
    ):
        self.news_repo = news_repository or NewsIntelligenceRepository()
        self._preloaded: Optional[Dict[str, List[StructuredFinancialEvent]]] = None
        if preloaded_events is not None:
            self._preloaded = {}
            for ev in preloaded_events:
                if ev.primary_symbol:
                    self._preloaded.setdefault(ev.primary_symbol.upper(), []).append(ev)

    @staticmethod
    def build_decision_timestamp_utc(decision_date: str, cutoff_ist: str = "16:00:00") -> str:
        """Convert trading date + IST time (e.g. '2026-07-15' + '16:00:00') cleanly to UTC ISO."""
        dt_naive = datetime.strptime(f"{decision_date} {cutoff_ist}", "%Y-%m-%d %H:%M:%S")
        dt_ist = IST_TZ.localize(dt_naive) if hasattr(IST_TZ, "localize") else dt_naive
        dt_utc = dt_ist.astimezone(parse_timestamp_to_utc("2026-01-01T00:00:00Z")[0].tzinfo)
        return dt_utc.isoformat()

    def _fetch_point_in_time_events(
        self,
        symbol: str,
        start_utc: str,
        decision_utc: str,
    ) -> List[StructuredFinancialEvent]:
        sym_norm = symbol.strip().upper()
        if not sym_norm.endswith(".NS") and not sym_norm.startswith("^"):
            sym_norm = f"{sym_norm}.NS"

        if self._preloaded is not None:
            candidates = self._preloaded.get(sym_norm, [])
            return [
                ev for ev in candidates
                if start_utc <= ev.available_at_utc <= decision_utc
            ]

        rows = self.news_repo.query_events(
            symbol=sym_norm,
            start_utc=start_utc,
            as_of_utc=decision_utc,
            limit=200,
        )
        # Explicit belt-and-suspenders Python guard enforcing available_at_utc <= decision_utc
        return [ev for ev in rows if ev.available_at_utc <= decision_utc]

    def evaluate_entry(
        self,
        symbol: str,
        decision_date: str,
        decision_timestamp_utc: str,
        policy: EventRiskPolicyConfig,
    ) -> EventPolicyEvaluationDecision:
        if policy.policy_type == EventRiskPolicyType.CONTROL_NONE:
            return EventPolicyEvaluationDecision(
                symbol=symbol,
                decision_date=decision_date,
                decision_timestamp_utc=decision_timestamp_utc,
                policy_id=policy.policy_id,
                decision=FilterDecisionType.ALLOW,
                reason="CONTROL_NONE baseline policy (no event filter applied).",
            )

        dec_dt, _ = parse_timestamp_to_utc(decision_timestamp_utc)
        if dec_dt is None:
            return EventPolicyEvaluationDecision(
                symbol=symbol,
                decision_date=decision_date,
                decision_timestamp_utc=decision_timestamp_utc,
                policy_id=policy.policy_id,
                decision=FilterDecisionType.ALLOW_WITH_WARNING,
                reason="Invalid decision_timestamp_utc; allowed conservatively with warning.",
            )

        lookback_start = (dec_dt - timedelta(days=policy.lookback_calendar_days)).isoformat()
        available_events = self._fetch_point_in_time_events(symbol, lookback_start, dec_dt.isoformat())

        if not available_events:
            if policy.missing_data_behavior == MissingEventBehavior.RESTRICT:
                return EventPolicyEvaluationDecision(
                    symbol=symbol,
                    decision_date=decision_date,
                    decision_timestamp_utc=dec_dt.isoformat(),
                    policy_id=policy.policy_id,
                    decision=FilterDecisionType.RESTRICT,
                    reason="NO_DISCLOSURES_FOUND_IN_WINDOW (restricted by conservative missing_data_behavior).",
                )
            return EventPolicyEvaluationDecision(
                symbol=symbol,
                decision_date=decision_date,
                decision_timestamp_utc=dec_dt.isoformat(),
                policy_id=policy.policy_id,
                decision=FilterDecisionType.ALLOW,
                reason="No policy-qualifying events available at decision timestamp.",
            )

        # Evaluate quality, confidence, and policy triggers strictly on available_at <= decision_timestamp
        matched_ids: List[str] = []
        triggers: List[str] = []
        has_unknown_or_low_qual = False

        for ev in available_events:
            if ev.timestamp_quality not in policy.allowed_timestamp_qualities:
                has_unknown_or_low_qual = True
                continue
            if ev.entity_confidence < policy.min_entity_confidence:
                has_unknown_or_low_qual = True
                continue
            if ev.event_type == EventType.UNKNOWN_EVENT or ev.classification_confidence < policy.min_classification_confidence:
                has_unknown_or_low_qual = True
                if policy.unknown_event_behavior == MissingEventBehavior.RESTRICT:
                    matched_ids.append(ev.event_id)
                    triggers.append(f"UNKNOWN_OR_LOW_CONF_RESTRICT:{ev.event_id}")
                continue

            # Check event category filter if configured
            if policy.applicable_event_types and ev.event_type not in policy.applicable_event_types:
                continue

            # Check importance floor
            if ev.importance.importance_score < policy.min_importance_score:
                continue

            # Check sentiment filter if policy uses sentiment
            if policy.restricted_sentiment_labels and ev.sentiment.sentiment_label not in policy.restricted_sentiment_labels:
                continue

            matched_ids.append(ev.event_id)
            triggers.append(
                f"{ev.event_type.value}(imp={ev.importance.importance_score:.1f},sent={ev.sentiment.sentiment_label.value})"
            )

        if matched_ids:
            return EventPolicyEvaluationDecision(
                symbol=symbol,
                decision_date=decision_date,
                decision_timestamp_utc=dec_dt.isoformat(),
                policy_id=policy.policy_id,
                decision=FilterDecisionType.RESTRICT,
                reason=f"Restricted by {policy.policy_id}: " + "; ".join(triggers[:4]),
                matched_event_ids=matched_ids,
            )

        if has_unknown_or_low_qual:
            return EventPolicyEvaluationDecision(
                symbol=symbol,
                decision_date=decision_date,
                decision_timestamp_utc=dec_dt.isoformat(),
                policy_id=policy.policy_id,
                decision=FilterDecisionType.ALLOW_WITH_WARNING,
                reason="Uncertain/low-confidence disclosures ignored per policy tolerances.",
            )

        return EventPolicyEvaluationDecision(
            symbol=symbol,
            decision_date=decision_date,
            decision_timestamp_utc=dec_dt.isoformat(),
            policy_id=policy.policy_id,
            decision=FilterDecisionType.ALLOW,
            reason="Events in window did not meet restriction thresholds.",
        )

