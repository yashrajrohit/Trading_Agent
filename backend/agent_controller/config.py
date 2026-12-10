"""
Configuration for Gemini Autonomous Quantitative Research & Paper Trading Agent.

Safety flags `allow_real_money` and `allow_external_broker` are intentionally
non-overridable constants (`False`). `GEMINI_API_KEY` is read lazily from environment
and never persisted, logged, or echoed.
"""

from dataclasses import dataclass
import os
import re
from typing import Optional

_SECRET_RE = re.compile(
    r"(?i)(api[_-]?key|x-goog-api-key|token|secret|password|authorization)\s*[:=]\s*(?:bearer\s+)?[^\s,;\"']+"
)
_BEARER_RE = re.compile(r"(?i)\b(bearer)\s+[^\s,;\"']+")
_GOOGLE_API_KEY_RE = re.compile(r"\b(?:AIza[0-9A-Za-z_-]{20,}|AQ\.[0-9A-Za-z_.-]{20,})\b")
_USER_PATH_RE = re.compile(r"(?i)[A-Z]:\\Users\\[^\\/]+")


def _parse_bool(raw: Optional[str], default: bool) -> bool:
    if raw is None or not raw.strip():
        return default
    return raw.strip().lower() in {"1", "true", "yes", "y", "on"}


def _parse_int(raw: Optional[str], default: int, minimum: int, maximum: int) -> int:
    try:
        val = int(raw) if raw is not None and raw.strip() else default
    except ValueError:
        val = default
    return max(minimum, min(maximum, val))


def sanitize_agent_text(text: Optional[str], extra_secret: Optional[str] = None) -> str:
    """Redact API keys, tokens, headers, and local user paths from text without dashboard circularity."""
    if not text:
        return ""
    cleaned = _SECRET_RE.sub(r"\1=[REDACTED]", str(text))
    cleaned = _BEARER_RE.sub(r"\1 [REDACTED]", cleaned)
    cleaned = _GOOGLE_API_KEY_RE.sub("[REDACTED_API_KEY]", cleaned)
    cleaned = _USER_PATH_RE.sub(r"[REDACTED_USER_PATH]", cleaned)
    if extra_secret and len(extra_secret.strip()) >= 8:
        cleaned = cleaned.replace(extra_secret.strip(), "[REDACTED_API_KEY]")
    env_key = os.getenv("GEMINI_API_KEY", "").strip()
    if env_key and len(env_key) >= 8:
        cleaned = cleaned.replace(env_key, "[REDACTED_API_KEY]")
    return cleaned


@dataclass(frozen=True)
class GeminiConfig:
    """Gemini client configuration loaded safely from environment variables."""

    model: str = "gemini-2.5-flash"
    enabled: bool = True
    timeout_seconds: int = 30
    max_retries: int = 2
    temperature: float = 0.1
    max_output_tokens: int = 1400
    api_base_url: str = "https://generativelanguage.googleapis.com/v1beta"

    @classmethod
    def from_env(cls) -> "GeminiConfig":
        model = os.getenv("GEMINI_MODEL", "gemini-2.5-flash").strip() or "gemini-2.5-flash"
        enabled = _parse_bool(os.getenv("GEMINI_ENABLED"), True)
        timeout_seconds = _parse_int(os.getenv("GEMINI_TIMEOUT_SECONDS"), 30, 3, 120)
        max_retries = _parse_int(os.getenv("GEMINI_MAX_RETRIES"), 2, 0, 5)
        return cls(
            model=model,
            enabled=enabled,
            timeout_seconds=timeout_seconds,
            max_retries=max_retries,
        )

    @staticmethod
    def resolve_api_key(explicit_api_key: Optional[str] = None) -> str:
        """Read API key without storing it on long-lived config objects."""
        if explicit_api_key is not None and explicit_api_key.strip():
            return explicit_api_key.strip()
        return os.getenv("GEMINI_API_KEY", "").strip()

    @classmethod
    def has_api_key(cls, explicit_api_key: Optional[str] = None) -> bool:
        return bool(cls.resolve_api_key(explicit_api_key))


@dataclass(frozen=True)
class AgentControllerConfig:
    """Operational & guardrail bounds for autonomous quantitative research & paper execution."""

    default_paper_account_id: str = "paper_hackathon_demo"
    default_universe: str = "NIFTY_50"
    default_risk_profile: str = "BALANCED"
    max_tool_calls: int = 12
    max_agent_steps: int = 12
    tool_timeout_seconds: int = 120
    paper_execution_mode: str = "PAPER_AUTOMATED"
    require_backtest_validation: bool = True
    require_protective_stop: bool = True
    allow_real_money: bool = False
    allow_external_broker: bool = False

    def __post_init__(self):
        # Hard non-overridable paper-only invariants
        object.__setattr__(self, "allow_real_money", False)
        object.__setattr__(self, "allow_external_broker", False)
        if not self.default_paper_account_id.strip():
            object.__setattr__(self, "default_paper_account_id", "paper_hackathon_demo")

    @classmethod
    def from_env(cls, paper_account_id: Optional[str] = None) -> "AgentControllerConfig":
        max_tools = _parse_int(os.getenv("GEMINI_MAX_TOOL_CALLS"), 12, 3, 30)
        max_steps = _parse_int(os.getenv("GEMINI_MAX_AGENT_STEPS"), 12, 3, 25)
        acct = (paper_account_id or "paper_hackathon_demo").strip() or "paper_hackathon_demo"
        return cls(
            default_paper_account_id=acct,
            max_tool_calls=max_tools,
            max_agent_steps=max_steps,
        )
