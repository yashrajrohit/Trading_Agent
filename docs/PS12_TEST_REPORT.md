# PS-12 Test & Verification Report

## 1. Test Execution Summary

| Test Suite | Scope | Result | Timing |
| :--- | :--- | :--- | :--- |
| `python -m pytest tests/dashboard/ -v -m "not integration"` | PS-12 backend services, caching, integrity, redaction, traversal jail, token auth, zero mutations | **8 passed, 2 deselected** | `2.59s` |
| `python -m pytest tests/dashboard/test_dashboard_http_integration.py -v -m integration` | Live FastAPI HTTP routes (`200`), `403` traversal, `404` missing run, `401` token enforcement, `X-Operating-Mode` | **2 passed** | `2.08s` |
| `npm run test` (`vitest run` inside `frontend/`) | React `App` rendering, `RESEARCH_ONLY`/`NO EXECUTION` badges, `-8.72%`/`INSUFFICIENT_EVIDENCE` honesty, navigation, error & empty states | **3 passed (1 file)** | `11.72s` |
| `npm run build` (`tsc --noEmit && vite build`) | Strict TypeScript compilation & Vite production bundle (`frontend/dist/`) | **Passed (0 TS errors)** | `3.83s` |
| `scripts/start_dashboard_backend.py` live Uvicorn smoke check (`127.0.0.1:8765`) | Live HTTP serving of compiled SPA `/` (`200`), `/api/dashboard/overview` (`200`), `/api/dashboard/system/health?persist=true` (`200`) | **Passed (`200 200 200`)** | `<10s` |
| `python -m pytest tests/ -q -m "not integration"` | Full repository regression suite (PS-02 through PS-12) | **170 passed, 6 deselected** | `113.95s` |

## 2. Read-Only Database Invariant Check
Verified before and after live dashboard reads + FastAPI Uvicorn check on `data/market_data.db`:
- `stocks=56`, `backtest_runs=10`, `paper_accounts=1`, `paper_orders=0`, `portfolio_snapshots=1`, `research_experiments=19`, `financial_events=729`, `portfolio_construction_runs=2`, `execution_research_experiments=3`, `strategy_intelligence_experiments=4` — **zero upstream rows modified**.

