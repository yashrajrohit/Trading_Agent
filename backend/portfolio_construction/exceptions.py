"""
Domain Exceptions for PS-09 Portfolio Construction & Capital Allocation Engine.
"""


class PortfolioConstructionError(Exception):
    """Base error for PS-09 portfolio construction."""


class CandidateValidationError(PortfolioConstructionError):
    """Raised when candidate inputs fail hard validation."""


class LookAheadViolationError(PortfolioConstructionError):
    """Raised immediately if future prices or future events attempt to enter an allocation."""


class CovarianceEstimationError(PortfolioConstructionError):
    """Raised when historical covariance estimation cannot produce a PSD matrix."""


class OptimizerFailureError(PortfolioConstructionError):
    """Raised when numerical optimization fails and fallback cannot be applied."""


class ConstraintInfeasibilityError(PortfolioConstructionError):
    """Raised when hard portfolio constraints admit zero feasible allocations."""


class UnsafeExecutionAttemptError(PortfolioConstructionError):
    """Raised if live broker or unauthorized paper execution is attempted."""

