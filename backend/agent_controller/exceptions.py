"""Typed exceptions for the Autonomous Quantitative Research & Paper Trading Agent."""


from typing import Optional


class AgentControllerError(Exception):
    """Base error for agent controller operations."""


class AgentSafetyViolationError(AgentControllerError):
    """Raised when a requested action violates deterministic safety or risk guardrails."""


class UnknownAgentToolError(AgentControllerError):
    """Raised when the planner references an unregistered or forbidden tool."""


class ToolExecutionLimitError(AgentControllerError):
    """Raised when max tool-call budget is exhausted during one agent session."""


class GeminiClientError(AgentControllerError):
    """Raised on structured Gemini communication or parsing failures."""

    def __init__(
        self,
        message: str,
        status_code: str = "UNAVAILABLE",
        http_status: Optional[int] = None,
        actionable_error: Optional[str] = None,
    ):
        super().__init__(message)
        self.status_code = status_code
        self.http_status = http_status
        self.actionable_error = actionable_error


