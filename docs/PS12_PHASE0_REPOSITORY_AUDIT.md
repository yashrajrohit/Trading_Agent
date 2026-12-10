# PS-12 Phase 0 — Complete Repository, UI & Architecture Audit

**Project Directory:** `C:/TRADING AGENT/`  
**Audit Date:** `2026-11-12`  
**Target Subsystem:** `PS-12 — Quant Research Dashboard & System Observability`

---

## 1. Frontend & Node.js Audit
- **Existing Frontend**: None (`frontend/` does not exist in root directory).
- **Available Node Runtime**: Node.js `v22.18.0` and npm `10.9.3` installed at `C:\Program Files\nodejs\`.
- **Selected Stack (Minimal & Compatible)**:
  - **React 18 + TypeScript + Vite** (`frontend/`)
  - **Tailwind CSS** (custom dark-first institutional research palette: charcoal/slate surfaces, tabular numerals, high density)
  - **Recharts** (responsive financial line/area/bar/scatter charts with explicit labels, source tags, zero misleading scales)
  - **Lucide Icons** (`lucide-react`)
  - **Vitest + React Testing Library** for frontend component/state tests
  - Production build served optionally by FastAPI static mount or local Vite dev server on `http://127.0.0.1:5173`.

---

## 2. Backend & Web Framework Audit
- **Installed Python Web Stack**: `fastapi 0.141.1`, `uvicorn 0.52.4`, `starlette 1.6.0`, `httpx 0.28.1`, `Jinja2 3.1.6`, `psutil 7.2.2`, `SQLAlchemy 2.0.52`, `pydantic 2.13.4`. No FastAPI application entry point exists yet in `backend/`.
- **Database (`data/market_data.db`)**: SQLite WAL mode (`24.55 MB` main DB + `4.32 MB` WAL), **112 existing tables** spanning PS-02 through PS-11. Note: existing [`check_db_health`](file:///C:/TRADING AGENT/backend/database/connection.py#L66-L74) references `Stock` without importing it; PS-12 will implement safe `SELECT 1` + PRAGMA/table checks without touching `connection.py` unexpectedly.
- **Logging (`logs/market_data_engine.log`)**: [`backend/utils/logger.py`](file:///C:/TRADING AGENT/backend/utils/logger.py) uses `RotatingFileHandler` (`15 MB`, format `YYYY-MM-DD HH:MM:SS | LEVEL | [component] [file:line] - message`). The current log file sits near rollover capacity (`15.73 MB`).
- **Reports Tree (`reports/`)**: `153` generated Markdown, JSON, and CSV artifacts across 8 trees:
  - `strategy_intelligence` (`31`), `execution_research` (`27`), `portfolio_construction` (`18`), `event_risk_research` (`11`), `news_intelligence` (`23` across 4 subfolders), `strategy_research` (`40` across 8 subfolders), `trade_journal/PACC_papernif_6575AC` (`9`).

---

## 3. Existing Subsystem Data & Integration Map

| Subsystem | Observed Live State (`data/market_data.db`) | PS-12 Read-Only Integration & Honest Status |
|---|---|---|
| PS-02 Market Data | `56` stocks (`49` active liquid NIFTY 50, `TMPV.NS` inactive/insufficient), `^NSEI` `1,236` sessions (`2021-11-08..2026-11-06`), `64` quality logs, `0` `collection_runs` | `MarketDataService` + SQLite read-only (`STALE` if > threshold days behind clock) |
| PS-02 Scanner & Watchlist | `6` `scanner_runs` (`109` rankings), `3` `watchlist_runs` (`23` candidates, `80` rejected) | `data/scans/`, `data/watchlists/` + DB |
| PS-02 Backtesting | `10` runs, `2,702` orders/fills, `1,351` trades, `2,522` snapshots (`-2.26%` to `-10.46%` across active 2026 runs) | `BacktestRunRecord` / `BacktestSnapshotRecord` / `BacktestTradeRecord` |
| PS-03 Paper Trading | `1` account (`paper_nifty50_default`, `SIGNAL_ONLY`, `₹1,000,000`), `0` orders/fills, `10` signals/risk decisions, `1` reconciliation | `PaperTradingStorage` read-only (`RESEARCH_ONLY`, disabled live execution) |
| PS-04 Market Feed | `49` forward obs, `2` incidents, `2` data gaps, `2` provider health snapshots, `0` active `feed_sessions` | `FeedSessionRecord`, `FeedIncidentRecord`, `ProviderHealthRecord` |
| PS-05 Portfolio Monitoring | `1` snapshot, `5` metrics, `0` alerts | `PortfolioSnapshotRecord` read-only |
| PS-06 Trade Journal | `0` episodes (`SIGNAL_ONLY` has 0 fills), `3` analytics snapshots | `TradeJournalRecord`, `TradeAnalyticsRecord` |
| PS-07 Strategy Research | `5` strategy versions, `19` experiments, `12` stats, `2` robustness, `4` WF folds, `2` promotions (`INSUFFICIENT_EVIDENCE`, `RESEARCH_ONLY`) | `ResearchRepository` + ORM read-only |
| PS-08 News Intelligence | `11` sources, `30` ingestion runs, `738` articles, `729` events/sentiments, `3` datasets | `NewsArticleRecord`, `FinancialEventRecord`, `NewsIngestionRunRecord` |
| PS-08A Event-Risk Research | `2` backfill jobs, `1` event study (`4` impact studies), `6` policies, `2` experiments, `206` decision audits | `EventRiskResearch` ORM read-only |
| PS-09 Portfolio Construction | `2` construction runs, `20` allocations, `4` research experiments, `7` folds (`no persistent allocator advantage`) | `PortfolioConstructionRepository` read-only |
| PS-10 Execution Research | `3` experiments, `2` quality/cost/liquidity/impact/capacity audits (`16.13 bps` avg cost, `L1/L2 UNAVAILABLE`) | `ExecutionResearchRepository` + ORM read-only |
| PS-11 Strategy Intelligence | `4` experiments, `15` eligibility rows (`4 RESEARCH_ONLY`, `1 INACTIVE`), `5` WF folds + holdout (`INSUFFICIENT_EVIDENCE`) | `StrategyIntelligenceRepository` + ORM read-only |

---

## 4. Missing Capabilities, Risks & Architectural Design
1. **Authentication & Security**: No auth exists today. PS-12 binds strictly to `127.0.0.1`, enforces strict CORS for localhost ports (`5173`, `8000`), validates/jails all `/api/dashboard/reports/{id}` file paths inside `reports/` (blocking path traversal and `.env`/key files), redacts credentials/tokens in log streams, and optionally supports `DASHBOARD_API_TOKEN`.
2. **No Duplicate Math or Mutating Actions**: Zero endpoints may place orders, modify balances, promote strategies, or launch heavy backtests/collections synchronously on render. Only bounded, cached (`TTL`) read-only aggregations are exposed.
3. **UI Honesty**: Every page distinguishes **software availability** (`HEALTHY` / `DEGRADED` / `STALE`) from **research profitability** (`NEGATIVE`, `INSUFFICIENT_EVIDENCE`, `RESEARCH_ONLY`, `UNAVAILABLE`). Missing values render as `N/A`, never silently `0`.
4. **Database**: Add only **5 lightweight operational tables** (`dashboard_health_snapshots`, `dashboard_subsystem_health`, `dashboard_data_freshness`, `dashboard_operational_events`, `dashboard_cache_metadata` / `dashboard_audit_events` -> 6 compact operational tables) isolated cleanly from PS-02..PS-11.

