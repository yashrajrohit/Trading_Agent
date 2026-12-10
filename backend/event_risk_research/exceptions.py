"""
Domain exceptions for PS-08A Event-Risk Research & Historical Backfill.
"""


class EventRiskResearchError(Exception):
    """Base error for PS-08A subsystem."""


class BackfillCheckpointError(EventRiskResearchError):
    """Raised when a backfill checkpoint/job cannot be resumed safely."""


class BaselineMismatchError(EventRiskResearchError):
    """Raised if Control Group A fails to reproduce exact PS-07 baseline metrics."""


class DatasetIneligibleError(EventRiskResearchError):
    """Raised when attempting strict empirical conclusions on INELIGIBLE data."""

