"""
Resilient Gemini Client supporting official `google-genai` SDK (when installed)
with automatic fallback to official Gemini Developer REST API over `httpx`.

Never prints, logs, persists, or echoes `GEMINI_API_KEY`. Gracefully degrades to
structured offline/fallback states without crashing caller workflows.
"""

from datetime import datetime, timezone
import json
import re
import time
from typing import Any, Callable, Dict, Optional, Tuple, Type, TypeVar

import httpx
from pydantic import BaseModel, ValidationError

from backend.agent_controller.config import GeminiConfig, sanitize_agent_text
from backend.agent_controller.exceptions import GeminiClientError
from backend.agent_controller.schemas import GeminiHealthStatus, GeminiStatusEnum
from backend.utils.logger import get_logger

logger = get_logger("gemini_client")

TModel = TypeVar("TModel", bound=BaseModel)

try:
    from google import genai as google_genai_sdk  # type: ignore
    from google.genai import types as google_genai_types  # type: ignore

    _HAS_GOOGLE_GENAI_SDK = True
except Exception:
    google_genai_sdk = None
    google_genai_types = None
    _HAS_GOOGLE_GENAI_SDK = False


def _extract_json_object(raw_text: str) -> Dict[str, Any]:
    """Parse JSON from plain or markdown-fenced Gemini responses safely.

    Strategy (in order):
    1. Strip markdown fences if present.
    2. Strip any preamble/thinking tokens that appear before the first ``{``.
    3. Use ``json.JSONDecoder.raw_decode`` to extract exactly the first valid
       JSON object — this stops at the matching ``}`` instead of greedy-matching
       to the last ``}``, which is the common failure mode with multi-part output.
    4. Raise ``GeminiClientError(INVALID_JSON)`` only after all strategies fail.
    """
    text = (raw_text or "").strip()
    if not text:
        raise GeminiClientError("Gemini returned an empty response.", status_code="UNAVAILABLE")

    # Step 1 — strip markdown fences
    fence_match = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, flags=re.DOTALL | re.IGNORECASE)
    if fence_match:
        text = fence_match.group(1).strip()

    # Step 2 — strip preamble: everything before the first '{'
    brace_start = text.find("{")
    if brace_start > 0:
        text = text[brace_start:]

    if not text.startswith("{"):
        raise GeminiClientError("Gemini response did not contain valid JSON.", status_code="INVALID_JSON")

    # Step 3 — raw_decode: extracts exactly the first complete JSON object
    try:
        parsed, _ = json.JSONDecoder().raw_decode(text)
    except json.JSONDecodeError as exc:
        raise GeminiClientError(
            f"Gemini returned malformed JSON: {sanitize_agent_text(str(exc))}",
            status_code="INVALID_JSON",
        ) from exc

    if not isinstance(parsed, dict):
        raise GeminiClientError("Gemini JSON payload must be an object.", status_code="INVALID_JSON")
    return parsed


class GeminiClient:
    """Thread-safe dual-transport Gemini client with strict redaction & retry semantics."""

    def __init__(
        self,
        config: Optional[GeminiConfig] = None,
        http_post_fn: Optional[Callable[..., httpx.Response]] = None,
    ):
        self.config = config or GeminiConfig.from_env()
        self._http_post_fn = http_post_fn

    def preferred_transport(self) -> str:
        if _HAS_GOOGLE_GENAI_SDK and self._http_post_fn is None:
            return "SDK"
        return "REST_HTTPX"

    def probe_status(
        self,
        validate_live: bool = False,
        explicit_api_key: Optional[str] = None,
    ) -> GeminiHealthStatus:
        """Return safe status summary; optionally sends minimal live health ping."""
        now_utc = datetime.now(timezone.utc).isoformat()
        api_key = self.config.resolve_api_key(explicit_api_key)

        if not self.config.enabled:
            return GeminiHealthStatus(
                status=GeminiStatusEnum.DISABLED,
                configured=bool(api_key),
                enabled=False,
                model=self.config.model,
                transport="NONE",
                validated_live=False,
                fallback_mode_active=True,
                message="Gemini integration is disabled via GEMINI_ENABLED=false; deterministic fallback active.",
                checked_at_utc=now_utc,
                latency_ms=None,
                http_status=None,
                actionable_error=None,
            )

        if not api_key:
            return GeminiHealthStatus(
                status=GeminiStatusEnum.NOT_CONFIGURED,
                configured=False,
                enabled=True,
                model=self.config.model,
                transport=self.preferred_transport(),
                validated_live=False,
                fallback_mode_active=True,
                message="GEMINI_API_KEY not configured in environment; agent operates in deterministic fallback mode.",
                checked_at_utc=now_utc,
                latency_ms=None,
                http_status=None,
                actionable_error="GEMINI_API_KEY is not set in environment or .env file.",
            )

        if not validate_live:
            return GeminiHealthStatus(
                status=GeminiStatusEnum.CONNECTED,
                configured=True,
                enabled=True,
                model=self.config.model,
                transport=self.preferred_transport(),
                validated_live=False,
                fallback_mode_active=False,
                message="GEMINI_API_KEY present in environment (run agent-live-check to verify upstream quota/auth).",
                checked_at_utc=now_utc,
                latency_ms=None,
                http_status=None,
                actionable_error=None,
            )

        start_time = time.perf_counter()
        try:
            _, transport = self.generate_text(
                system_prompt="Reply strictly with READY.",
                user_prompt="Health check. Reply with READY.",
                explicit_api_key=api_key,
                max_output_tokens=64,
            )
            elapsed_ms = round((time.perf_counter() - start_time) * 1000, 2)
            return GeminiHealthStatus(
                status=GeminiStatusEnum.CONNECTED,
                configured=True,
                enabled=True,
                model=self.config.model,
                transport=transport,
                validated_live=True,
                fallback_mode_active=False,
                message=f"Gemini API connection validated successfully via {transport}.",
                checked_at_utc=now_utc,
                latency_ms=elapsed_ms,
                http_status=200,
                actionable_error=None,
            )
        except GeminiClientError as exc:
            elapsed_ms = round((time.perf_counter() - start_time) * 1000, 2)
            status_map = {
                "AUTHENTICATION_ERROR": GeminiStatusEnum.AUTHENTICATION_ERROR,
                "RATE_LIMITED": GeminiStatusEnum.RATE_LIMITED,
                "MODEL_NOT_FOUND": GeminiStatusEnum.MODEL_NOT_FOUND,
            }
            resolved = status_map.get(exc.status_code, GeminiStatusEnum.UNAVAILABLE)
            return GeminiHealthStatus(
                status=resolved,
                configured=True,
                enabled=True,
                model=self.config.model,
                transport=self.preferred_transport(),
                validated_live=False,
                fallback_mode_active=True,
                message=sanitize_agent_text(str(exc), extra_secret=api_key),
                checked_at_utc=now_utc,
                latency_ms=elapsed_ms,
                http_status=exc.http_status,
                actionable_error=sanitize_agent_text(exc.actionable_error or str(exc), extra_secret=api_key),
            )

    def generate_text(
        self,
        system_prompt: str,
        user_prompt: str,
        explicit_api_key: Optional[str] = None,
        response_mime_type: Optional[str] = None,
        max_output_tokens: Optional[int] = None,
    ) -> Tuple[str, str]:
        """Execute a Gemini generation request with retries and key redaction."""
        api_key = self.config.resolve_api_key(explicit_api_key)
        if not self.config.enabled:
            raise GeminiClientError("Gemini integration is disabled.", status_code="DISABLED")
        if not api_key:
            raise GeminiClientError("GEMINI_API_KEY is not configured.", status_code="NOT_CONFIGURED")

        attempts = self.config.max_retries + 1
        last_err: Optional[GeminiClientError] = None
        for attempt in range(attempts):
            try:
                if self.preferred_transport() == "SDK":
                    text = self._call_sdk(
                        api_key=api_key,
                        system_prompt=system_prompt,
                        user_prompt=user_prompt,
                        response_mime_type=response_mime_type,
                        max_output_tokens=max_output_tokens or self.config.max_output_tokens,
                    )
                    return text, "SDK"
                text = self._call_rest(
                    api_key=api_key,
                    system_prompt=system_prompt,
                    user_prompt=user_prompt,
                    response_mime_type=response_mime_type,
                    max_output_tokens=max_output_tokens or self.config.max_output_tokens,
                )
                return text, "REST_HTTPX"
            except GeminiClientError as exc:
                last_err = exc
                # Do not retry fatal client errors (bad auth, invalid model)
                if exc.status_code in ("AUTHENTICATION_ERROR", "MODEL_NOT_FOUND"):
                    break
                if attempt < attempts - 1:
                    time.sleep(min(0.4 * (2**attempt), 2.0))
            except Exception as exc:
                msg = sanitize_agent_text(str(exc), extra_secret=api_key)
                last_err = GeminiClientError(
                    f"Unexpected Gemini error: {msg}",
                    status_code="UNAVAILABLE",
                    actionable_error=f"Unexpected error communicating with Gemini: {msg}",
                )
                if attempt < attempts - 1:
                    time.sleep(min(0.4 * (2**attempt), 2.0))

        assert last_err is not None
        logger.warning("Gemini request failed (%s): %s", last_err.status_code, sanitize_agent_text(str(last_err), api_key))
        raise last_err

    def generate_structured(
        self,
        system_prompt: str,
        user_prompt: str,
        schema_cls: Type[TModel],
        explicit_api_key: Optional[str] = None,
    ) -> Tuple[TModel, str]:
        """Request strict JSON from Gemini and validate with Pydantic.

        On INVALID_JSON from the first attempt, performs exactly ONE retry with
        the hardened ``_extract_json_object`` parser before raising. Never loops
        indefinitely.
        """
        raw_text, transport = self.generate_text(
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            explicit_api_key=explicit_api_key,
            response_mime_type="application/json",
        )
        last_parse_exc: Optional[GeminiClientError] = None
        for _attempt in range(2):  # at most 2 parse attempts; no network retries here
            try:
                payload = _extract_json_object(raw_text)
                break
            except GeminiClientError as exc:
                if exc.status_code != "INVALID_JSON" or _attempt == 1:
                    raise
                last_parse_exc = exc
                # On first INVALID_JSON failure, the text is already the raw
                # response — just retry the parse (the hardened parser may
                # succeed on the same text if the initial path failed).
                logger.warning(
                    "generate_structured: INVALID_JSON on first parse attempt; retrying hardened parse."
                )
        else:
            # Both attempts failed — re-raise the last parse error
            assert last_parse_exc is not None
            raise last_parse_exc
        try:
            return schema_cls.model_validate(payload), transport
        except ValidationError as exc:
            raise GeminiClientError(
                f"Gemini JSON failed schema validation: {sanitize_agent_text(str(exc), explicit_api_key)}",
                status_code="INVALID_JSON",
                actionable_error="Gemini returned JSON that does not match the requested schema.",
            ) from exc

    def _call_sdk(
        self,
        api_key: str,
        system_prompt: str,
        user_prompt: str,
        response_mime_type: Optional[str],
        max_output_tokens: int,
    ) -> str:
        assert google_genai_sdk is not None and google_genai_types is not None
        try:
            client = google_genai_sdk.Client(api_key=api_key)
            cfg_kwargs: Dict[str, Any] = {
                "system_instruction": system_prompt,
                "temperature": self.config.temperature,
                "max_output_tokens": max_output_tokens,
            }
            if response_mime_type:
                cfg_kwargs["response_mime_type"] = response_mime_type
            response = client.models.generate_content(
                model=self.config.model,
                contents=user_prompt,
                config=google_genai_types.GenerateContentConfig(**cfg_kwargs),
            )
            text = getattr(response, "text", None) or ""
            if not text:
                raise GeminiClientError(
                    "Gemini SDK returned empty text.",
                    status_code="UNAVAILABLE",
                    actionable_error="Gemini SDK returned empty response content.",
                )
            return str(text)
        except GeminiClientError:
            raise
        except Exception as exc:
            msg = sanitize_agent_text(str(exc), extra_secret=api_key)
            lowered = msg.lower()
            if "401" in lowered or "403" in lowered or "api key" in lowered or "permission" in lowered:
                raise GeminiClientError(
                    f"Gemini authentication failed: {msg}",
                    status_code="AUTHENTICATION_ERROR",
                    http_status=401,
                    actionable_error="Gemini authentication rejected. Verify that GEMINI_API_KEY in .env is valid and active.",
                ) from exc
            if "404" in lowered or "not found" in lowered:
                raise GeminiClientError(
                    f"Gemini model not found: {msg}",
                    status_code="MODEL_NOT_FOUND",
                    http_status=404,
                    actionable_error=f"Gemini model '{self.config.model}' was not found. Check GEMINI_MODEL in .env.",
                ) from exc
            if "429" in lowered or "quota" in lowered or "rate limit" in lowered:
                raise GeminiClientError(
                    f"Gemini rate limit exceeded: {msg}",
                    status_code="RATE_LIMITED",
                    http_status=429,
                    actionable_error="Gemini rate limit or quota exceeded. Check Google AI Studio project limits.",
                ) from exc
            raise GeminiClientError(
                f"Gemini SDK failure: {msg}",
                status_code="UNAVAILABLE",
                actionable_error=f"Gemini SDK failure: {msg}",
            ) from exc

    def _call_rest(
        self,
        api_key: str,
        system_prompt: str,
        user_prompt: str,
        response_mime_type: Optional[str],
        max_output_tokens: int,
    ) -> str:
        url = f"{self.config.api_base_url.rstrip('/')}/models/{self.config.model}:generateContent"
        headers = {
            "Content-Type": "application/json",
            "X-goog-api-key": api_key,
        }
        generation_config: Dict[str, Any] = {
            "temperature": self.config.temperature,
            "maxOutputTokens": max_output_tokens,
        }
        if response_mime_type:
            generation_config["responseMimeType"] = response_mime_type

        body: Dict[str, Any] = {
            "systemInstruction": {"parts": [{"text": system_prompt}]},
            "contents": [{"role": "user", "parts": [{"text": user_prompt}]}],
            "generationConfig": generation_config,
        }

        try:
            if self._http_post_fn is not None:
                resp = self._http_post_fn(url, headers=headers, json=body, timeout=self.config.timeout_seconds)
            else:
                with httpx.Client(timeout=float(self.config.timeout_seconds)) as client:
                    resp = client.post(url, headers=headers, json=body)
        except httpx.TimeoutException as exc:
            raise GeminiClientError(
                f"Gemini request timed out after {self.config.timeout_seconds}s.",
                status_code="UNAVAILABLE",
                http_status=408,
                actionable_error=f"Gemini request timed out after {self.config.timeout_seconds}s. Verify network connectivity or increase GEMINI_TIMEOUT_SECONDS.",
            ) from exc
        except httpx.RequestError as exc:
            msg = sanitize_agent_text(str(exc), extra_secret=api_key)
            raise GeminiClientError(
                f"Gemini network error: {msg}",
                status_code="UNAVAILABLE",
                http_status=None,
                actionable_error="Network connectivity failure or host unreachable. Check internet connection and sandbox network policies.",
            ) from exc

        if resp.status_code in (401, 403):
            raise GeminiClientError(
                f"Gemini authentication rejected (HTTP {resp.status_code}). Verify GEMINI_API_KEY.",
                status_code="AUTHENTICATION_ERROR",
                http_status=resp.status_code,
                actionable_error="Invalid or unauthorized API key. Verify that GEMINI_API_KEY in .env is correct and active in Google AI Studio.",
            )
        if resp.status_code == 404:
            raise GeminiClientError(
                f"Gemini model '{self.config.model}' not found (HTTP 404).",
                status_code="MODEL_NOT_FOUND",
                http_status=404,
                actionable_error=f"Model '{self.config.model}' was not found on v1beta. Verify GEMINI_MODEL in .env (e.g. 'gemini-2.5-flash').",
            )
        if resp.status_code == 429:
            raise GeminiClientError(
                "Gemini API rate limit or quota exceeded (HTTP 429).",
                status_code="RATE_LIMITED",
                http_status=429,
                actionable_error="Gemini rate limit or quota exceeded. Check Google AI Studio project limits.",
            )
        if resp.status_code >= 400:
            detail = sanitize_agent_text(resp.text[:240], extra_secret=api_key)
            raise GeminiClientError(
                f"Gemini HTTP {resp.status_code} error: {detail}",
                status_code="UNAVAILABLE",
                http_status=resp.status_code,
                actionable_error=f"Upstream server error (HTTP {resp.status_code}). Response detail: {detail}",
            )

        try:
            data = resp.json()
        except Exception as exc:
            raise GeminiClientError(
                "Gemini returned non-JSON HTTP payload.",
                status_code="UNAVAILABLE",
                http_status=resp.status_code,
                actionable_error="Upstream Gemini response was not valid JSON.",
            ) from exc

        candidates = data.get("candidates") or []
        if not candidates:
            err_block = data.get("error", {})
            err_msg = err_block.get("message", "No candidates returned by Gemini.")
            raise GeminiClientError(
                f"Gemini response had no candidates: {sanitize_agent_text(err_msg, api_key)}",
                status_code="UNAVAILABLE",
                http_status=resp.status_code,
                actionable_error=sanitize_agent_text(err_msg, api_key),
            )

        parts = ((candidates[0].get("content") or {}).get("parts") or [])
        texts = [str(p.get("text", "")) for p in parts if isinstance(p, dict) and p.get("text")]
        joined = "\n".join(texts).strip()
        if not joined:
            raise GeminiClientError(
                "Gemini candidate contained empty text.",
                status_code="UNAVAILABLE",
                http_status=resp.status_code,
                actionable_error="Candidate part contained no text content.",
            )
        return joined

