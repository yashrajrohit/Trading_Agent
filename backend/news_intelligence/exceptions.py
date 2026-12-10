"""
Domain exceptions for PS-08 News, Events & Sentiment Intelligence Engine.
"""


class NewsIntelligenceError(Exception):
    """Base error for PS-08 news intelligence module."""


class ProviderUnavailableError(NewsIntelligenceError):
    """Raised when an external news or announcement source is unreachable or open-circuited."""


class RateLimitExceededError(NewsIntelligenceError):
    """Raised when a provider's local rate-limit or remote throttling gate is exceeded."""


class TimestampIntegrityError(NewsIntelligenceError):
    """Raised on impossible look-ahead requests or invalid timestamp queries."""


class LLMValidationError(NewsIntelligenceError):
    """Raised when untrusted LLM output fails JSON schema, taxonomy, or prompt-injection guardrails."""

