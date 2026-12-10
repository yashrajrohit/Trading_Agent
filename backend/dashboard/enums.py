"""
Enumerations for PS-12 Quant Research Dashboard & System Observability.
Explicitly distinguishes software operational health from strategy research profitability.
"""

from enum import Enum


class SubsystemHealthStatus(str, Enum):
    HEALTHY = "HEALTHY"
    DEGRADED = "DEGRADED"
    STALE = "STALE"
    UNAVAILABLE = "UNAVAILABLE"
    ERROR = "ERROR"
    NOT_CONFIGURED = "NOT_CONFIGURED"
    PARTIALLY_VERIFIED = "PARTIALLY_VERIFIED"
    RESEARCH_ONLY = "RESEARCH_ONLY"


class DataFreshnessStatus(str, Enum):
    FRESH = "FRESH"
    DELAYED = "DELAYED"
    STALE = "STALE"
    NON_TRADING_PERIOD = "NON_TRADING_PERIOD"
    UNAVAILABLE = "UNAVAILABLE"

