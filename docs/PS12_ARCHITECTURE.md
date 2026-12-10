# PS-12 Architecture — Quant Research Dashboard & System Observability

## 1. Purpose & Core Design Rule
**PS-12 (`QuantBench NSE Research Terminal`)** is the unified, strictly read-only visualization and operational observability layer for the **PS-02 Quantitative Paper Trading Platform** (`PS-02` through `PS-11`).

- **Strict Authority Preservation**: PS-12 is NOT another backtesting engine, accounting ledger, strategy evaluator, portfolio optimizer, or execution simulator. All quantitative analytics come strictly from upstream persisted outputs and services.
- **Operating Mode**: `RESEARCH_ONLY` (`allow_real_money=False`, `allow_broker_execution=False`, `allow_paper_execution=False`, `enable_production_suppression=False`).

## 2. Backend Layers (`backend/dashboard/`)
| Layer | Module(s) | Responsibility |
| :--- | :--- | :--- |
| Config & Safety | [`config.py`](file:///C:/TRADING%20AGENT/backend/dashboard/config.py), [`enums.py`](file:///C:/TRADING%20AGENT/backend/dashboard/enums.py), [`exceptions.py`](file:///C:/TRADING%20AGENT/backend/dashboard/exceptions.py) | Hard-locked `RESEARCH_ONLY` safety flags, localhost CORS allowlist, optional token auth |
| Read-Only Adapters | [`adapters/platform_reader.py`](file:///C:/TRADING%20AGENT/backend/dashboard/adapters/platform_reader.py) | Consolidated SQLite/JSON/Artifact reader across PS-02..PS-11 + path-jailed `reports/` explorer |
| Observability | [`observability/observability_service.py`](file:///C:/TRADING%20AGENT/backend/dashboard/observability/observability_service.py) | SQLite WAL probe, freshness checks, 14-subsystem health, job monitor, log redaction |
| Caching | [`cache/cache_service.py`](file:///C:/TRADING%20AGENT/backend/dashboard/cache/cache_service.py) | Thread-safe bounded LRU+TTL cache (`max_entries=128`) with stale fallback on read errors |
| Service Facade | [`services/dashboard_service.py`](file:///C:/TRADING%20AGENT/backend/dashboard/services/dashboard_service.py) | Orchestrates overview cards, cross-subsystem comparison, global search & caching |
| HTTP API | [`api/routes.py`](file:///C:/TRADING%20AGENT/backend/dashboard/api/routes.py), [`api/app.py`](file:///C:/TRADING%20AGENT/backend/dashboard/api/app.py) | FastAPI `GET`-only REST endpoints (`/api/dashboard/*`), request ID & audit middleware, static SPA serving |

## 3. Frontend Architecture (`frontend/`)
Built with **React 18 + TypeScript + Vite + Recharts + Lucide React**, compiled cleanly into `frontend/dist/` for unified localhost serving via FastAPI or hot-reloading Vite dev server (`127.0.0.1:5173` -> proxy `/api` to `127.0.0.1:8000`).

