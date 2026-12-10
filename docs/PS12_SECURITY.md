# PS-12 Security Model & Read-Only Controls

## 1. Strict Read-Only Guarantees
- [`DashboardConfig`](file:///C:/TRADING%20AGENT/backend/dashboard/config.py) hard-locks `operating_mode: Literal["RESEARCH_ONLY"] = "RESEARCH_ONLY"` alongside `allow_real_money=False`, `allow_broker_execution=False`, `allow_paper_execution=False`, and `enable_production_suppression=False`.
- FastAPI router [`routes.py`](file:///C:/TRADING%20AGENT/backend/dashboard/api/routes.py) registers **only `GET` endpoints**. Tests assert zero `POST`, `PUT`, `PATCH`, or `DELETE` routes exist on the ASGI app.

## 2. Network, CORS & Optional Authentication
- Bound strictly to `127.0.0.1` (`scripts/start_dashboard_backend.py` rejects non-localhost hosts).
- Strict localhost CORS allowlist (`http://127.0.0.1:5173`, `http://localhost:5173`, `http://127.0.0.1:8000`, `http://localhost:8000`).
- Optional `DASHBOARD_API_TOKEN` header (`X-Dashboard-Token`) enforced via `verify_optional_token` returning HTTP `401` on missing/invalid tokens when configured.

## 3. Path Traversal Jail (`reports/`)
`PlatformReadOnlyReader.read_report_safe()` blocks `..`, `\x00`, leading slashes, hidden filenames/directories (`.*`), resolves canonical paths, verifies `target.is_relative_to(self.reports_root)`, and restricts extensions to `{.md, .json, .csv}` — returning HTTP `403` (`UnsafePathError`) on any escape attempt (e.g., `../.env`).

## 4. Log & Exception Redaction
`redact_sensitive_text()` scrubs credentials (`api_key`, `token`, `secret`, `password`, `authorization`, `bearer`) and multi-word Windows user paths (`C:\Users\...`), while `expose_stack_traces = False` prevents raw tracebacks from leaking over HTTP responses.

