# QUANTBENCH NSE — POST-AUDIT DEFECT REMEDIATION REPORT

**Date**: 2026-11-12 IST  
**Baseline Historical Audit (Preserved Unchanged)**: [`docs/QUANTBENCH_COMPLETE_PROJECT_AUDIT.md`](file:///C:/TRADING%20AGENT/docs/QUANTBENCH_COMPLETE_PROJECT_AUDIT.md)  
**Final Readiness Classification**: **`READY_WITH_LIMITATIONS`**

---

## A. Original Audit Baseline
The pre-remediation audit (`PS-02` through `PS-12`) identified:
- **0 Critical issues**
- **3 High-Priority issues**:
  1. `backend/database/connection.py:check_db_health()` raised `NameError: name 'Stock' is not defined`.
  2. `main.py` registered duplicate `--task portfolio-report` handlers (`PS-05` at line `2003` shadowed `PS-09` at line `2435`).
  3. `backend/utils/logger.py` attached separate `RotatingFileHandler` descriptors per logger to `logs/market_data_engine.log`, causing `PermissionError: [WinError 32]` on Windows rollovers.
- **7 Medium-Priority issues**: `TATAMOTORS.NS` missing Parquet data masked as `50/50 active` in PS-12, `requirements.txt` missing runtime dependencies, `56/56` `Stock.sector = NULL` with PS-09 `max_sector_weight_pct` returning `passed=True` under default missing-sector behavior, `0` live paper orders (`SIGNAL_ONLY`), non-survivorship-free / EOD-only limitations, `18` `except: pass` blocks, and sandbox socket isolation / bundle chunk size warnings.
- **4 Low-Priority issues**: duplicate `backend/scripts/`, `backend/tests/`, empty `backend/data/` & `backend/logs/`, SQLite raw `sqlite3` `foreign_keys` pragma default, monolithic `main.py`, and net-negative empirical baseline strategy performance.

---

## B. Fixes Implemented & Issue Disposition Matrix (`FIX 1`–`FIX 7`)

| Finding | Severity | Disposition | Action / Verification |
| :--- | :---: | :--- | :--- |
| `check_db_health()` `NameError` (`Stock`) | HIGH | **FIXED** | Imported canonical [`Stock`](file:///C:/TRADING%20AGENT/backend/database/models.py#L26) cleanly in [`connection.py`](file:///C:/TRADING%20AGENT/backend/database/connection.py#L66-L76); executes `text("SELECT 1")` + `select(Stock).limit(1)`; returns `True` on live DB and `False` on simulated connection failure. |
| Duplicate `--task portfolio-report` in `main.py` | HIGH | **FIXED** | Preserved `--task portfolio-report` (and alias `--task portfolio-monitoring-report`) for PS-05; moved PS-09 report export to unambiguous `--task portfolio-construction-report`; updated [README.md](file:///C:/TRADING%20AGENT/README.md). Verified exit code `0` for all 3 CLI paths. |
| Windows `RotatingFileHandler` `[WinError 32]` | HIGH | **FIXED** | Implemented shared coordinated `WindowsSafeRotatingFileHandler` keyed per resolved file path under `_logger_lock` + `atexit.register(shutdown_logging)` in [`logger.py`](file:///C:/TRADING%20AGENT/backend/utils/logger.py); multi-thread concurrent rollover verified cleanly in temp directory. |
| `TATAMOTORS.NS` missing OHLCV/indicator Parquets | MEDIUM | **FIXED** (Tracking & Honesty) | Audited `logs/market_data_engine.log` confirming Yahoo Finance returned 0 rows during initial collection (demerger / `TMPV.NS` transition). Updated PS-12 [`PlatformReadOnlyReader`](file:///C:/TRADING%20AGENT/backend/dashboard/adapters/platform_reader.py#L139-L176) & [`DashboardService`](file:///C:/TRADING%20AGENT/backend/dashboard/services/dashboard_service.py#L64-L70) to check Parquet presence (`49/50 local EOD`, flagging `TATAMOTORS.NS`); created [`TATAMOTORS_DATA_GAP_RECORD.json`](file:///C:/TRADING%20AGENT/reports/data_quality/TATAMOTORS_DATA_GAP_RECORD.json). No fabricated bars. |
| `Stock.sector` NULL metadata (`56/56`) & PS-09 constraint honesty | MEDIUM | **FIXED** (Validation Honesty) | Preserved `NULL` `stocks.sector` (zero ticker inference). Updated PS-09 [`PortfolioConstraintEngine.validate()`](file:///C:/TRADING%20AGENT/backend/portfolio_construction/constraints/portfolio_constraints.py#L342-L368) so `max_sector_weight_pct` returns `passed=False`, `severity="SOFT"`, and `INCOMPLETE_SECTOR_VALIDATION` whenever any position lacks authoritative sector under `ALLOW_WITH_WARNING`; surfaced warning in PS-12 Overview; recorded [`SECTOR_METADATA_AUDIT_RECORD.json`](file:///C:/TRADING%20AGENT/reports/data_quality/SECTOR_METADATA_AUDIT_RECORD.json). |
| `requirements.txt` dependency drift | MEDIUM | **FIXED** | Reconciled actual imports across `backend/` & `scripts/`; added `scipy>=1.11.0`, `scikit-learn>=1.3.0`, `beautifulsoup4>=4.12.0`, `fastapi>=0.115.0`, `uvicorn>=0.30.0`, `httpx>=0.27.0` to [requirements.txt](file:///C:/TRADING%20AGENT/requirements.txt) (omitted unused `psutil`); `pip check` shows zero conflicts in project deps. |
| `0` live paper orders (`SIGNAL_ONLY` / uncalibrated impact) | MEDIUM | **DOCUMENTED** | Intentional safety posture (`SIGNAL_ONLY` / `RESEARCH_ONLY`). |
| Non-survivorship-free backtests & EOD-only L1/L2 disabled | MEDIUM | **DOCUMENTED** | Intentional honest boundary (`CURRENT_UNIVERSE_FALLBACK`, L1/L2 `UNAVAILABLE`). |
| `18` `except Exception: pass` blocks | MEDIUM | **DEFERRED** | Primarily intentional best-effort guards (e.g., float coercion / telemetry writes); deferred outside surgical remediation scope. |
| Sandbox `socketpair()` & Recharts chunk warning (`628.45 kB`) | MEDIUM | **DOCUMENTED** | Offline unit tests run without sockets; `@pytest.mark.integration` tests verified outside sandbox; lazy-splitting deferred. |
| Duplicate/empty dirs (`backend/scripts/`, `backend/tests/`, `backend/data/`, `backend/logs/`) | LOW | **DEFERRED** | Kept untouched per rule 4 ("Do not delete files") & rule 7 ("Do not refactor unrelated modules"). |
| Raw `sqlite3` `foreign_keys` default & `18` empty DB tables | LOW | **DOCUMENTED** | SQLAlchemy `Engine` `connect` hook enables `PRAGMA foreign_keys=ON`; empty tables match `SIGNAL_ONLY` / optional tables. |
| Monolithic `main.py` (`2,615` lines) | LOW | **DEFERRED** | Deferred outside targeted remediation scope; task collision resolved safely. |
| Net-negative baseline strategy viability (`INSUFFICIENT_EVIDENCE`) | LOW | **DOCUMENTED** | Accurate empirical research conclusion preserved unchanged. |

---

## C. Files Modified & Added
- Modified backend/CLI/config files:
  - [`backend/database/connection.py`](file:///C:/TRADING%20AGENT/backend/database/connection.py)
  - [`backend/utils/logger.py`](file:///C:/TRADING%20AGENT/backend/utils/logger.py)
  - [`backend/portfolio_construction/constraints/portfolio_constraints.py`](file:///C:/TRADING%20AGENT/backend/portfolio_construction/constraints/portfolio_constraints.py)
  - [`backend/dashboard/adapters/platform_reader.py`](file:///C:/TRADING%20AGENT/backend/dashboard/adapters/platform_reader.py)
  - [`backend/dashboard/services/dashboard_service.py`](file:///C:/TRADING%20AGENT/backend/dashboard/services/dashboard_service.py)
  - [`main.py`](file:///C:/TRADING%20AGENT/main.py)
  - [`requirements.txt`](file:///C:/TRADING%20AGENT/requirements.txt)
  - [`README.md`](file:///C:/TRADING%20AGENT/README.md)
- Added evidence & regression test files:
  - [`reports/data_quality/TATAMOTORS_DATA_GAP_RECORD.json`](file:///C:/TRADING%20AGENT/reports/data_quality/TATAMOTORS_DATA_GAP_RECORD.json)
  - [`reports/data_quality/SECTOR_METADATA_AUDIT_RECORD.json`](file:///C:/TRADING%20AGENT/reports/data_quality/SECTOR_METADATA_AUDIT_RECORD.json)
  - [`tests/test_post_audit_remediation.py`](file:///C:/TRADING%20AGENT/tests/test_post_audit_remediation.py)

---

## D. Root Cause Summary
1. **`check_db_health()` `NameError`**: [`connection.py`](file:///C:/TRADING%20AGENT/backend/database/connection.py#L70) referenced `Stock.__tablename__` without importing `Stock` from `backend.database.models`.
2. **CLI Shadowing**: Incremental addition of PS-09 appended `"portfolio-report"` into `main.py` (`1161` / `2435`) after PS-05 (`1094` / `2003`) already handled `"portfolio-report"`.
3. **Windows `PermissionError`**: Every `get_logger(name)` call opened a distinct `RotatingFileHandler` descriptor to `logs/market_data_engine.log`, locking the file against same-process `os.rename()` during rollover once file size crossed `15 MB`.
4. **Silent `TATAMOTORS.NS` Gap**: `Stock.is_active == True` stayed true while Yahoo Finance returned zero rows during collection (`2026-11-08`), and PS-12 did not check Parquet file existence on disk.
5. **Silent Incomplete Sector Pass**: `PortfolioConstraintEngine.validate()` evaluated `0.0 <= max_sector_weight_pct` when `missing_sec_cnt > 0` under `ALLOW_WITH_WARNING`, emitting `passed=True` instead of flagging incomplete validation.
6. **Outdated `requirements.txt`**: Modules from PS-07..PS-12 added `scipy`, `scikit-learn`, `beautifulsoup4`, `fastapi`, `uvicorn`, `httpx` without updating root `requirements.txt`.

---

## E & F. Tests Executed & Exact Counts
| Suite / Check | Result |
| :--- | :--- |
| `python -m pytest tests/test_post_audit_remediation.py tests/dashboard/ tests/test_portfolio_constraints_allocation_and_rebalancing.py tests/test_portfolio_monitoring_core.py -v -m "not integration"` | **19 passed, 0 failed, 2 deselected** (`4.88s`) |
| `python -m pytest tests/ -q -m "not integration"` (full offline repo) | **175 passed, 0 failed, 0 skipped, 6 deselected** (`113.38s`) |
| `python -m pytest tests/dashboard/test_dashboard_http_integration.py -v -m integration` | **2 passed, 0 failed** (`2.03s`) |
| CLI check: `python main.py --task portfolio-report --account paper_nifty50_default --output-format json` | **Exited `0`** (PS-05 8 artifacts exported) |
| CLI check: `python main.py --task portfolio-monitoring-report --account paper_nifty50_default --output-format json` | **Exited `0`** (PS-05 alias verified) |
| CLI check: `python main.py --task portfolio-construction-report` | **Exited `0`** (`PCALLOC_82B9DA82AB` PS-09 reports exported) |
| Frontend (`frontend/`, unmodified since audit): `npm run test` & `npm run build` | Previously verified **3 passed**, TypeScript + Vite build **passed** (`3.71s`) |
| Live Yahoo Finance tests (`tests/test_live_integration.py`) | **Not run** (offline sandbox) |

---

## G. Protected Database State Comparison (`data/market_data.db`)
Verified read-only (`PRAGMA integrity_check = ok`, `0` FK violations):
- **Pre-remediation vs Post-remediation counts (identical)**:
  - `stocks`: `56` → **`56`**
  - `backtest_runs`: `10` → **`10`**
  - `paper_accounts`: `1` → **`1`**
  - `paper_orders`: `0` → **`0`**
  - `portfolio_snapshots`: `1` → **`1`**
  - `research_experiments`: `19` → **`19`**
  - `financial_events`: `729` → **`729`**
  - `portfolio_construction_runs`: `2` → **`2`**
  - `execution_research_experiments`: `3` → **`3`**
  - `strategy_intelligence_experiments`: `4` → **`4`**

---

## H & I. Remaining Limitations & Final Classification
- **Remaining Constraints Before `PS-13`**: `TATAMOTORS.NS` historical OHLCV Parquet remains absent from local storage (`49/50` constituents have EOD bars), `Stock.sector` remains `NULL` (`56/56`) pending authoritative sector sourcing, L1/L2 microstructure remains disabled, backtests remain non-survivorship-free (`CURRENT_UNIVERSE_FALLBACK`), paper execution remains safely gated in `SIGNAL_ONLY`, and baseline rule strategies remain empirically negative (`INSUFFICIENT_EVIDENCE` in PS-11).
- **Final Classification**: **`READY_WITH_LIMITATIONS`** — all **3 HIGH** software defects and **3 actionable MEDIUM** engineering/tracking gaps from the audit are resolved and regression-tested cleanly (`175 passed`), with zero database or safety regressions. Remaining items are genuine data/market-feed boundaries and deferred non-critical cleanup.

