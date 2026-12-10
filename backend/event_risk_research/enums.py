"""
Domain enumerations for PS-08A Historical Disclosure Research & Event-Risk Validation Engine.
"""

from enum import Enum


class UniverseBackfillMode(str, Enum):
    CURRENT_NIFTY50_BACKFILL = "CURRENT_NIFTY50_BACKFILL"
    POINT_IN_TIME_NIFTY50 = "POINT_IN_TIME_NIFTY50"


class BackfillJobStatus(str, Enum):
    PENDING = "PENDING"
    RUNNING = "RUNNING"
    PAUSED = "PAUSED"
    COMPLETED = "COMPLETED"
    PARTIAL = "PARTIAL"
    FAILED = "FAILED"


class CheckpointStatus(str, Enum):
    PENDING = "PENDING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    SKIPPED = "SKIPPED"


class MarketSessionAlignment(str, Enum):
    PRE_MARKET = "PRE_MARKET"         # Before 09:15 IST on trading day
    DURING_MARKET = "DURING_MARKET"   # 09:15 - 15:30 IST (daily OHLCV cannot confirm intraday fill seq)
    POST_MARKET = "POST_MARKET"       # At or after 15:30 IST -> next trading day
    NON_TRADING_DAY = "NON_TRADING_DAY"  # Weekend or NSE holiday -> next trading day
    UNVERIFIED_SESSION = "UNVERIFIED_SESSION"


class EventRiskPolicyType(str, Enum):
    CONTROL_NONE = "CONTROL_NONE"
    EARNINGS_WINDOW = "EARNINGS_WINDOW"
    REGULATORY_WINDOW = "REGULATORY_WINDOW"
    IMPORTANCE_THRESHOLD = "IMPORTANCE_THRESHOLD"
    CATEGORY_RULE = "CATEGORY_RULE"
    SENTIMENT_FILTER = "SENTIMENT_FILTER"
    COMBINED = "COMBINED"


class MissingEventBehavior(str, Enum):
    ALLOW_WITH_WARNING = "ALLOW_WITH_WARNING"
    RESTRICT = "RESTRICT"
    MARK_INELIGIBLE = "MARK_INELIGIBLE"


class FilterDecisionType(str, Enum):
    ALLOW = "ALLOW"
    ALLOW_WITH_WARNING = "ALLOW_WITH_WARNING"
    RESTRICT = "RESTRICT"


class StrategyAcceptanceStatus(str, Enum):
    RESEARCH_VALIDATED = "RESEARCH_VALIDATED"
    ELIGIBLE_WITH_LIMITATIONS = "ELIGIBLE_WITH_LIMITATIONS"
    INSUFFICIENT_EVIDENCE = "INSUFFICIENT_EVIDENCE"
    REJECTED_NEGATIVE_IMPACT = "REJECTED_NEGATIVE_IMPACT"

