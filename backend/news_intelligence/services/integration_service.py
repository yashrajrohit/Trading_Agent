"""
Read-Only Cross-Component Integration Adapter for PS-02, PS-03, PS-04, PS-06, and PS-07.
Maintains non-negotiable boundaries:
- Never modifies PS-02 strategies unless explicitly enabled (`ps02_enabled=True`).
- Never bypasses PS-02 RiskService or places orders directly.
- Never modifies existing PS-03 accounts, orders, or fills.
- Supplies strictly `available_at_utc <= decision_timestamp_utc` point-in-time intelligence.
"""

from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional

from backend.news_intelligence.config import NewsIntelligenceConfig
from backend.news_intelligence.enums import EventType
from backend.news_intelligence.normalization.timestamp_normalizer import parse_timestamp_to_utc
from backend.news_intelligence.repositories.news_repository import NewsIntelligenceRepository
from backend.news_intelligence.schemas import StrategyEventContext, StructuredFinancialEvent


_EARNINGS_TYPES = {
    EventType.RESULTS_ANNOUNCEMENT,
    EventType.EARNINGS_BEAT,
    EventType.EARNINGS_MISS,
    EventType.GUIDANCE_CHANGE,
}


class NewsIntegrationService:
    """Safe, read-only context and attribution adapter linking PS-08 with PS-02..PS-07."""

    def __init__(
        self,
        config: Optional[NewsIntelligenceConfig] = None,
        repository: Optional[NewsIntelligenceRepository] = None,
    ):
        self.config = config or NewsIntelligenceConfig()
        self.repository = repository or NewsIntelligenceRepository()

    def get_strategy_event_context(
        self,
        symbol: str,
        decision_timestamp_utc: str,
        lookback_hours: int = 72,
    ) -> StrategyEventContext:
        """
        Return strictly point-in-time event risk & context available AT OR BEFORE `decision_timestamp_utc`.
        Disabled-flag awareness is preserved on caller side (`config.integration.ps02_enabled`).
        """
        dec_dt, _ = parse_timestamp_to_utc(decision_timestamp_utc)
        if dec_dt is None:
            return StrategyEventContext(
                symbol=symbol,
                decision_timestamp_utc=decision_timestamp_utc,
                data_quality="INVALID_DECISION_TIMESTAMP",
                warnings=["Could not parse decision_timestamp_utc cleanly."],
            )
        start_dt = dec_dt - timedelta(hours=lookback_hours)
        events: List[StructuredFinancialEvent] = self.repository.query_events(
            symbol=symbol,
            start_utc=start_dt.isoformat(),
            as_of_utc=dec_dt.isoformat(),
            limit=50,
        )
        # Double-verify strict temporal exclusion against future timestamps
        safe_events = [e for e in events if e.available_at_utc <= dec_dt.isoformat()]
        if not safe_events:
            return StrategyEventContext(
                symbol=symbol,
                decision_timestamp_utc=dec_dt.isoformat(),
                available_events_count=0,
                data_quality="NO_RECENT_EVENTS",
            )

        high_imp = [e for e in safe_events if e.importance.importance_score >= self.config.event_importance.minimum_high_importance_score]
        neg_high = any(e.sentiment.sentiment_label.value == "NEGATIVE" for e in high_imp)
        earn_flag = any(e.event_type in _EARNINGS_TYPES for e in safe_events)
        scores = [e.sentiment.sentiment_score for e in safe_events if e.sentiment.sentiment_score is not None]
        max_imp = max((e.importance.importance_score for e in safe_events), default=0.0)
        warnings: List[str] = []
        if neg_high:
            warnings.append("HIGH_IMPORTANCE_NEGATIVE_EVENT_IN_WINDOW")
        if earn_flag:
            warnings.append("EARNINGS_DISCLOSURE_IN_WINDOW")

        return StrategyEventContext(
            symbol=symbol,
            decision_timestamp_utc=dec_dt.isoformat(),
            available_events_count=len(safe_events),
            high_importance_events_count=len(high_imp),
            negative_high_importance_flag=neg_high,
            earnings_window_flag=earn_flag,
            latest_sentiment_score=round(scores[0], 4) if scores else None,
            max_importance_score=round(max_imp, 2),
            event_ids=[e.event_id for e in safe_events],
            warnings=warnings,
            data_quality="VALID",
        )

    def build_trade_event_attribution(
        self,
        symbol: str,
        signal_timestamp_utc: str,
        lookback_hours: int = 72,
    ) -> Dict[str, Any]:
        """Build read-only PS-06 trade attribution metadata without touching PS-03/PS-06 tables."""
        ctx = self.get_strategy_event_context(symbol=symbol, decision_timestamp_utc=signal_timestamp_utc, lookback_hours=lookback_hours)
        events = [self.repository.get_event(eid) for eid in ctx.event_ids]
        valid_ev = [e for e in events if e is not None]
        return {
            "symbol": symbol,
            "signal_timestamp_utc": ctx.decision_timestamp_utc,
            "matched_event_ids": [e.event_id for e in valid_ev],
            "cluster_ids": sorted({e.story_cluster_id for e in valid_ev if e.story_cluster_id}),
            "source_article_ids": [aid for e in valid_ev for aid in e.source_article_ids],
            "event_types": [e.event_type.value for e in valid_ev],
            "sentiment_labels": [e.sentiment.sentiment_label.value for e in valid_ev],
            "max_importance_score": ctx.max_importance_score,
            "ps02_risk_bypass_allowed": False,
        }

    def measure_ingestion_latency_telemetry(self, limit: int = 100) -> Dict[str, Any]:
        """Measure PS-04-style processing & ingestion availability lag across stored events."""
        events = self.repository.query_events(limit=limit)
        lags_sec: List[float] = []
        for ev in events:
            p_dt, _ = parse_timestamp_to_utc(ev.available_at_utc)
            i_dt, _ = parse_timestamp_to_utc(ev.ingested_at_utc)
            if p_dt and i_dt:
                lags_sec.append(max(0.0, (i_dt - p_dt).total_seconds()))
        return {
            "events_sampled": len(events),
            "avg_availability_to_ingestion_lag_sec": round(sum(lags_sec) / len(lags_sec), 2) if lags_sec else None,
            "max_lag_sec": round(max(lags_sec), 2) if lags_sec else None,
        }

