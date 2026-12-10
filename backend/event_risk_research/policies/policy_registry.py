"""
Deterministic Versioned Event-Risk Policy Registry for PS-08A (Phase 5).
Every policy is purely research-only (PS-02/PS-03 production remains untouched).
"""

from datetime import datetime, timezone
from typing import Dict, List, Optional

from backend.event_risk_research.config import EventRiskPolicyConfig
from backend.event_risk_research.enums import EventRiskPolicyType, MissingEventBehavior
from backend.event_risk_research.persistence.repository import EventRiskRepository
from backend.news_intelligence.enums import EventType, SentimentLabel


def builtin_policies() -> List[EventRiskPolicyConfig]:
    return [
        EventRiskPolicyConfig(
            policy_id="POL_A_CONTROL_NONE",
            policy_name="Policy A: Baseline Control (No Event Filter)",
            policy_type=EventRiskPolicyType.CONTROL_NONE,
            pre_event_sessions=0,
            post_event_sessions=0,
            lookback_calendar_days=1,
        ),
        EventRiskPolicyConfig(
            policy_id="POL_B_EARNINGS_WINDOW",
            policy_name="Policy B: Earnings & Results Window Restriction",
            policy_type=EventRiskPolicyType.EARNINGS_WINDOW,
            applicable_event_types=[
                EventType.RESULTS_ANNOUNCEMENT,
                EventType.EARNINGS_BEAT,
                EventType.EARNINGS_MISS,
                EventType.EARNINGS_CALL,
                EventType.GUIDANCE_CHANGE,
            ],
            min_importance_score=40.0,
            lookback_calendar_days=4,
            post_event_sessions=2,
        ),
        EventRiskPolicyConfig(
            policy_id="POL_C_REGULATORY_RISK",
            policy_name="Policy C: High-Materiality Regulatory & Legal Restriction",
            policy_type=EventRiskPolicyType.REGULATORY_WINDOW,
            applicable_event_types=[
                EventType.REGULATORY_PENALTY,
                EventType.INVESTIGATION,
                EventType.LEGAL_DISPUTE,
                EventType.INSOLVENCY,
                EventType.DEFAULT,
                EventType.ORDER_CANCELLATION,
            ],
            min_importance_score=65.0,
            lookback_calendar_days=7,
            post_event_sessions=3,
        ),
        EventRiskPolicyConfig(
            policy_id="POL_D_HIGH_IMPORTANCE",
            policy_name="Policy D: High Materiality Threshold (>= 80)",
            policy_type=EventRiskPolicyType.IMPORTANCE_THRESHOLD,
            min_importance_score=80.0,
            lookback_calendar_days=4,
            post_event_sessions=2,
        ),
        EventRiskPolicyConfig(
            policy_id="POL_E_NEGATIVE_SENTIMENT",
            policy_name="Policy E: Negative High-Confidence Disclosure Filter",
            policy_type=EventRiskPolicyType.SENTIMENT_FILTER,
            min_importance_score=50.0,
            restricted_sentiment_labels=[SentimentLabel.NEGATIVE],
            lookback_calendar_days=4,
            post_event_sessions=2,
        ),
        EventRiskPolicyConfig(
            policy_id="POL_F_COMBINED_RISK",
            policy_name="Policy F: Combined Earnings + Regulatory High-Materiality Filter",
            policy_type=EventRiskPolicyType.COMBINED,
            applicable_event_types=[
                EventType.RESULTS_ANNOUNCEMENT,
                EventType.EARNINGS_BEAT,
                EventType.EARNINGS_MISS,
                EventType.REGULATORY_PENALTY,
                EventType.INVESTIGATION,
                EventType.INSOLVENCY,
                EventType.DEFAULT,
                EventType.ORDER_CANCELLATION,
            ],
            min_importance_score=65.0,
            lookback_calendar_days=5,
            post_event_sessions=2,
        ),
    ]


class EventRiskPolicyRegistry:
    """Manages reproducible research event-risk filter policies."""

    def __init__(self, repository: Optional[EventRiskRepository] = None):
        self.repository = repository or EventRiskRepository()

    def ensure_builtins(self) -> List[EventRiskPolicyConfig]:
        now_utc = datetime.now(timezone.utc).isoformat()
        defaults = builtin_policies()
        for pol in defaults:
            self.repository.upsert_policy(pol, created_at_utc=now_utc)
        return self.repository.list_policies()

    def get_policy(self, policy_id: str) -> EventRiskPolicyConfig:
        found = self.repository.get_policy(policy_id)
        if found is None:
            for pol in builtin_policies():
                if pol.policy_id == policy_id:
                    self.repository.upsert_policy(pol, datetime.now(timezone.utc).isoformat())
                    return pol
            raise ValueError(f"Unknown event-risk policy '{policy_id}'.")
        return found

    def register_policy(self, policy: EventRiskPolicyConfig) -> EventRiskPolicyConfig:
        self.repository.upsert_policy(policy, datetime.now(timezone.utc).isoformat())
        return policy

