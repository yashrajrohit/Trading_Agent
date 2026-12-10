"""
Domain Exceptions for PS-12 Dashboard & Observability.
"""


class DashboardError(Exception):
    """Base PS-12 exception."""


class UnsafePathError(DashboardError):
    """Raised on path traversal or forbidden sensitive file read attempts."""


class SafetyViolationError(DashboardError):
    """Raised if read-only or RESEARCH_ONLY dashboard invariants are violated."""

