# QuantBench NSE — Gemini API Setup & Security Guide

## Overview

QuantBench supports optional **Gemini Developer API** integration (`backend/agent_controller/gemini_client.py`) to power autonomous multi-step quantitative research planning and plain-language retail explanations inside `AutonomousQuantAgent`.

When `GEMINI_API_KEY` is absent, empty, disabled, rate-limited, or unreachable, the platform automatically runs in transparent **`DETERMINISTIC_FALLBACK`** mode using the same constrained PS-02 through PS-12 tools, Risk Engine, MockBroker, Protective Stop Coordinator, and PS-06 Trade Journal.

---

## Architecture Highlights

- **Dual Transport Support**:
  1. Uses the official `google-genai` SDK automatically if installed (`pip install google-genai>=1.0.0`).
  2. Falls back cleanly to the built-in `httpx` REST transport (`https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent` with `X-goog-api-key` header), requiring zero additional mandatory dependencies.
- **Deterministic Financial Safety**:
  - Gemini NEVER computes order sizing, stop-loss prices, P&L, fills, or risk approvals directly.
  - Gemini only selects from typed constrained tools in `ConstrainedToolRegistry` (`READ_ONLY` and `PAPER_WRITE`).
  - `allow_real_money` and `allow_external_broker` are non-overridable constants (`False`).

---

## Step-by-Step Local `.env` Configuration

1. **Copy the environment template** (if you do not already have `.env` in `C:\TRADING AGENT\`):
   ```powershell
   Copy-Item .env.example .env
   ```
   *(Verify `.env` is ignored by Git — `.env` is listed in `.gitignore`.)*

2. **Add your Gemini Developer API key to `.env`**:
   ```dotenv
   GEMINI_API_KEY=your_actual_gemini_api_key_here
   GEMINI_MODEL=gemini-2.5-flash
   GEMINI_ENABLED=true
   GEMINI_TIMEOUT_SECONDS=30
   GEMINI_MAX_RETRIES=2
   GEMINI_MAX_TOOL_CALLS=12
   GEMINI_MAX_AGENT_STEPS=12
   ```
   - Never paste `GEMINI_API_KEY` into source files, markdown files, git commits, or agent logs.
   - All exception messages, agent timeline traces, and dashboard logs sanitize `AIza...` keys and `X-goog-api-key` values via `sanitize_agent_text` and `redact_sensitive_text`.

3. **(Optional) Install the official Google GenAI SDK**:
   ```powershell
   pip install google-genai>=1.0.0
   ```
   If omitted, `GeminiClient` automatically uses `httpx` REST requests.

---

## Validating Your Configuration

### Option A — CLI Live Probe (Recommended)
To execute a genuine live ping against Google Gemini API without running any trading tools or placing any orders:
```powershell
python main.py --task agent-live-check
```
To inspect local configuration offline without sending an upstream HTTP ping:
```powershell
python main.py --task agent-status
```
Or run the Python probe directly:
```powershell
python -c "from backend.agent_controller import AgentService; print(AgentService().get_gemini_status(validate_live=True).model_dump_json(indent=2))"
```

The live check returns a sanitized JSON envelope containing:
- `status`: `CONNECTED` (or `NOT_CONFIGURED`, `AUTHENTICATION_ERROR`, `RATE_LIMITED`, `MODEL_NOT_FOUND`, `UNAVAILABLE`)
- `configured`: `true` if key present
- `enabled`: `true` if enabled
- `model`: configured model name (e.g. `gemini-2.5-flash`)
- `transport`: active transport (`REST_HTTPX` or `SDK`)
- `validated_live`: `true` ONLY upon a genuine HTTP 200 response from Gemini
- `latency_ms`: upstream round-trip latency in milliseconds
- `http_status`: HTTP response status code (e.g., 200, 401, 404, 429)
- `actionable_error`: specific troubleshooting guidance if the check fails

### Option B — PS-12 Dashboard UI
1. Start the dashboard backend (`uvicorn backend.dashboard.api.app:app --host 127.0.0.1 --port 8000`).
2. Open the **Autonomous Agent** tab.
3. Click **Test Gemini Key** (`POST /api/dashboard/agent/validate-key`).

---

## Status States Handled Gracefully

| Status | Meaning | Agent Behavior |
|---|---|---|
| `NOT_CONFIGURED` | `GEMINI_API_KEY` is blank or unset | Uses `DETERMINISTIC_FALLBACK` cleanly |
| `DISABLED` | `GEMINI_ENABLED=false` | Uses `DETERMINISTIC_FALLBACK` cleanly |
| `CONNECTED` | API key configured (or live ping succeeded) | Uses `GEMINI_AUTONOMOUS` planner + grounded synthesis |
| `AUTHENTICATION_ERROR` | HTTP 401/403 from Gemini API | Fails safe without retry; redacts secret; degrades to fallback |
| `RATE_LIMITED` | HTTP 429 quota/rate limit | Retries up to `GEMINI_MAX_RETRIES`; degrades to fallback |
| `UNAVAILABLE` | Network timeout, offline sandbox, or HTTP 5xx | Retries transient failures; degrades cleanly to fallback |

