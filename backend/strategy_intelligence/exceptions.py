"""
Domain Exceptions for PS-11 Strategy Intelligence Engine.
"""


class StrategyIntelligenceError(Exception):
    """Base exception for PS-11 errors."""


class NoLookAheadViolationError(StrategyIntelligenceError):
    """Raised when future information relative to allocation decision cutoff is detected."""


class SafetyConstraintViolationError(StrategyIntelligenceError):
    """Raised when any non-research execution or production-mutation switch is attempted."""


class InsufficientEvidenceError(StrategyIntelligenceError):
    """Raised when sample size or valid strategy count violates hard minimum gates."""

