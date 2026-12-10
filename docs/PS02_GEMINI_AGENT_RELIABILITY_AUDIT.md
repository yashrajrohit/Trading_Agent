# PS-02 — Live Gemini Agent Reliability Audit and Remediation Report
## Comprehensive Diagnostic, Root-Cause Analysis, Code Remediation, Multi-Cycle Ledger Reconciliation, and Verification

---

**Audit Date:** 2026-11-13 IST  
**Target Environment:** `C:/TRADING AGENT/` (QuantBench NSE Quantitative Research Platform)  
**Investigated Agent Sessions:** `AGSESS_C3FB97187D1C` (live research session), `AGSESS_3B6089408252` (historical execution session)  
**Safety Invariants Maintained:**
- `allow_real_money = False` (enforced)
- `allow_external_broker = False` (enforced)
- Zero real or paper orders placed during this remediation
- Baseline account `paper_nifty50_default`: 0 orders placed, ₹1,000,000 cash balance preserved
- Database table integrity verified via `PRAGMA integrity_check`

---

## 1. Executive Summary & Audit Scorecard

This reliability audit diagnosed, remediated, and empirically verified all 6 issues identified during the first genuine Gemini-powered live research session:

| # | Issue Identified | Root Cause | Remediation / Finding | Final Classification |
|---|---|---|---|---|
| **1** | `get_market_overview` tool failures | `backend/agent_controller/tool_registry.py` accessed non-existent `mkt.benchmark_series` and `mkt.benchmark_name` on `MarketDashboardData` | Updated to access `mkt.index_series` (dict `.get("date")`, `.get("close")`) and `mkt.benchmark_symbol` | **FIXED_AND_VERIFIED** |
| **2** | Gemini malformed JSON (`Expecting ',' delimiter`) | Preamble thinking tokens and trailing text around JSON payload caused single-regex parser failure | Hardened parser with fence stripping, preamble stripping, and `json.JSONDecoder().raw_decode()`, plus bounded 1-attempt repair | **FIXED_AND_VERIFIED** |
| **3** | Premature plan finalization (pending steps 3–6) | Agent exited loop on early `NO_TRADE` without updating pending/running plan step statuses | Added `_finalize_plan_steps()` marking remaining steps `SKIPPED` or `BLOCKED` with explicit reasons and notes in `plan_json` | **FIXED_AND_VERIFIED** |
| **4** | Inconsistent paper account and journal records | Three distinct paper-trading cycles were executed on `paper_hackathon_demo`. Cycles 1 & 2 fully closed; Cycle 3 currently open with active protective stop | Multi-layer ledger audit (broker OMS, fill ledger, position ledger, journal) proved all 4 layers are 100% mutually consistent for Cycle 3 | **AUDITED_AND_CONSISTENT** |
| **5** | Kill switch `ACTIVE` behavior | `kill_switch_state=ACTIVE` with `reason=None` was misunderstood as a halt | In `PaperKillSwitchStatus`, `ACTIVE` is the healthy operating state; only `HALTED` blocks BUY orders | **AUDITED_AND_CONFIRMED_HEALTHY** |
| **6** | Mixed session reporting & zombie sessions | 3 stale sessions from 2026-11-11 remained in `RUNNING` status due to process restarts without finalization | Implemented `mark_stale_running_sessions_failed()` in `AgentMemoryRepository` called automatically in `AgentService.__init__()` | **FIXED_AND_VERIFIED** |

---

## 2. Issue-by-Issue Diagnostic & Remediation Details

### Issue 1: `get_market_overview` Failures
- **Observed Behavior:** The tool failed 3 times in session `AGSESS_C3FB97187D1C` (tool calls `AGCALL_1EAEF7554D`, `AGCALL_80D6143881`, `AGCALL_33667934F3`).
- **Sanitized Traceback / Error Message:**
  ```text
  AttributeError: 'MarketDashboardData' object has no attribute 'benchmark_series'
  ```
- **Root Cause:**
  In `backend/agent_controller/tool_registry.py` lines 329 and 552:
  ```python
  # BUGGY CODE:
  mkt = self.reader.get_market_overview(limit_bars=60)
  bars = mkt.benchmark_series or []  # <-- benchmark_series does not exist on MarketDashboardData!
  latest = bars[-1] if bars else None
  return {
      ...
      "latest_date": latest.date if latest else None,   # dict access needed!
      "benchmark_close": latest.close if latest else None,
      "benchmark_name": mkt.benchmark_name,             # benchmark_symbol on schema!
  }
  ```
  `MarketDashboardData` in `backend/dashboard/schemas.py` defines:
  ```python
  benchmark_symbol: str = "^NSEI"
  index_series: List[Dict[str, Any]] = Field(default_factory=list)
  ```
- **Remediation:**
  Modified `backend/agent_controller/tool_registry.py` lines 328–338 and lines 551–553:
  - Switched `mkt.benchmark_series` to `mkt.index_series`.
  - Switched attribute access (`latest.date`, `latest.close`) to dictionary `.get()` access (`latest.get("date")`, `latest.get("close")`).
  - Switched `mkt.benchmark_name` to `mkt.benchmark_symbol`.
- **Verification:**
  Direct tool invocation returns:
  `{'universe': 'NIFTY_50', 'active_symbols_count': 50, 'latest_date': '2026-11-06', 'benchmark_close': 25030.35, 'benchmark_name': '^NSEI', 'recent_bars_count': 60}`
  Verified via unit test `test_market_overview_uses_index_series` (PASSED).

---

### Issue 2: Gemini Malformed JSON Handling
- **Observed Behavior:**
  Planner raised: `INVALID_JSON: Expecting ',' delimiter: line 6 column 20.`
- **Root Cause:**
  When Gemini 2.5 Flash outputs responses, it frequently includes thinking tokens (`<think>...</think>`), explanatory preambles (`"Here is the JSON you requested: ..."`), or trailing whitespace/text. Greedy regex `\{.*\}` or single-fence regex matched across extraneous characters, causing syntax errors in `json.loads`.
- **Remediation:**
  In `backend/agent_controller/gemini_client.py`:
  1. Updated `_extract_json_object()`:
     - Extracts markdown code fences if present.
     - Strips preamble: locates the first `{` character and slices the string from `brace_start`.
     - Uses `json.JSONDecoder().raw_decode(text)` to extract exactly the first valid JSON object, stopping at the true matching closing brace rather than greedily consuming trailing characters.
  2. In `generate_structured()`:
     - Added a bounded retry (up to 2 parse attempts) on `INVALID_JSON` to allow hardened parsing.
     - Never loops indefinitely.
     - Strictly validates against Pydantic models with typed error reporting.
- **Verification:**
  Verified via unit tests:
  - `test_gemini_valid_structured_json_with_fences` (PASSED)
  - `test_gemini_malformed_json_preamble_repair` (PASSED with thinking tokens and preambles)

---

### Issue 3: Premature Plan Finalization & Plan-State Integrity
- **Observed Behavior:**
  In `AGSESS_C3FB97187D1C`, the agent concluded with `final_action = "NO_TRADE"` and session `COMPLETED`, but `plan_json` left steps 3, 4, 5, 6 in `PENDING` status.
- **Root Cause:**
  The agent loop broke early upon the planner proposing `FINALIZE` or when an authoritative research constraint was encountered, but did not transition the remaining plan steps to a terminal status.
- **Remediation:**
  In `backend/agent_controller/agent.py`:
  - Implemented `_finalize_plan_steps(plan, final_action, blocking_reason=None)`:
    - Scans `plan.steps` for any step with status not in `{"COMPLETED", "FAILED", "SKIPPED", "BLOCKED"}`.
    - If a blocking reason exists (e.g. kill switch, risk gate), transitions steps to `BLOCKED`.
    - Otherwise transitions steps to `SKIPPED` with note: `"Finalized early ({final_action}): steps marked SKIPPED"`.
    - Appends explanatory notes to `plan.notes`.
  - Invoked automatically in `AutonomousQuantAgent.run()` before saving session to memory repository.
- **Verification:**
  Verified via unit test `test_plan_pending_steps_marked_skipped_on_finalize` (PASSED: 0 steps left PENDING).

---

### Issue 4: Paper Account Reconciliation (Multi-Cycle Ledger Consistency)
- **Observed Behavior:**
  The user/dashboard reported seemingly mixed narratives regarding 78 shares of `RELIANCE.NS`.
- **Detailed Forensic Audit:**
  Examined all 9 orders, 5 fills, 1 position, and 6 journal entries in `data/market_data.db`.
  Three distinct trade cycles were discovered:

  | Cycle | Timestamp (IST) | BUY Entry Order | Fill Price | Protective Stop Order | Stop Status | SELL Exit Order | Exit Fill Price | Trade Journal ID | Trade Status | Realized P&L |
  |---|---|---|---|---|---|---|---|---|---|---|
  | **1** | 2026-11-12 10:15:00 | `PORD_..._0002` (78 sh) | ₹1,320.66 | `PORD_..._0003` (Stop 1256.35) | CANCELLED | `PORD_..._0004` (Market) | ₹1,319.34 | `TRD_25DABEE30757E8` | **CLOSED** | -₹101.40 |
  | **2** | 2026-11-12 11:33:55 | `PORD_..._0005` (78 sh) | ₹1,320.66 | `PORD_..._0006` (Stop 1256.35) | CANCELLED | `PORD_..._0007` (Market) | ₹1,319.34 | `TRD_1B463024AC08E0` | **CLOSED** | -₹101.40 |
  | **3** | 2026-11-12 11:34:51 | `PORD_..._0008` (78 sh) | ₹1,320.66 | `PORD_..._0009` (Stop 1256.35) | **ACCEPTED (LIVE)** | — | — | `TRD_FCDC829BD8791B` | **OPEN** | ₹0.00 (Unrealized: -₹51.48) |

- **Mutual Consistency Verification:**
  - **Broker Order Ledger:** `PORD_..._0008` is `FILLED`, `PORD_..._0009` is `ACCEPTED` (live protective stop).
  - **Fill Ledger:** 3 BUY fills (234 shares total) − 2 SELL fills (156 shares total) = **78 shares net open**.
  - **Position Ledger:** Exactly 1 row for `RELIANCE.NS`: `net_quantity = 78`, `average_entry_price = 1320.66`.
  - **Trade Journal:** Exactly 1 `OPEN` entry (`TRD_FCDC829BD8791B`) with 78 shares entered and 0 closed.
  - **Conclusion:** The ledger is **100% consistent**. The 78-share position is genuine, fully backed by fills, and protected by active order `PORD_..._0009`.

---

### Issue 5: Kill Switch Behavior & Semantics
- **Audit Findings:**
  - Both `paper_nifty50_default` and `paper_hackathon_demo` show `kill_switch_state = "ACTIVE"` with `kill_switch_reason = None`.
  - In `backend/paper_trading/schemas/account_schema.py`:
    ```python
    class PaperKillSwitchStatus(str, Enum):
        ACTIVE = "ACTIVE"    # Normal healthy state (trading permitted)
        WARNING = "WARNING"  # Near daily loss limit (trading permitted)
        HALTED = "HALTED"    # Kill switch tripped (BUY orders blocked)
    ```
  - `MockBroker.submit_order()` (line 261) and `AgentSafetyGuard.validate_trade_request()` (line 175) **only** block orders when status is `HALTED`.
  - When an account is active and healthy, `kill_switch_state` is `"ACTIVE"` and `reason` is `None` by design.
  - **Conclusion:** Neither account has a tripped kill switch. Both accounts are operational. No reset was needed or performed.

---

### Issue 6: Mixed Session Reporting & Zombie Session Cleanup
- **Observed Behavior:**
  Three historical agent sessions from 2026-11-11 (`AGSESS_808E63563BD3`, `AGSESS_9FCC899C02D4`, `AGSESS_473E304FF5D2`) remained in `RUNNING` status permanently.
- **Root Cause:**
  When server processes were interrupted (process restarts, IDE reloads) while an agent session was active, `finalize_session()` was never reached, leaving orphaned `RUNNING` session rows in SQLite.
- **Remediation:**
  1. In `backend/agent_controller/memory.py`:
     Added `mark_stale_running_sessions_failed(older_than_hours: int = 2)`. Updates `status = "FAILED"` and `error_message = "SESSION_TIMEOUT_ZOMBIE"` for any session stuck in `RUNNING` past the threshold. Zero records deleted.
  2. In `backend/agent_controller/service.py`:
     Added invocation in `AgentService.__init__()` to automatically sweep stale sessions on startup.
- **Verification:**
  Instantiated `AgentService`: all 3 zombie sessions transitioned to `FAILED`. Current active sessions in `RUNNING` state: **0**.

---

## 3. Database State Snapshot (Before vs. After)

| Metric / Table | Before Audit | After Remediation | Net Mutation |
|---|---|---|---|
| `stocks` | 56 | 56 | **0 (Untouched)** |
| `backtest_runs` | 10 | 10 | **0 (Untouched)** |
| `research_experiments` | 19 | 19 | **0 (Untouched)** |
| `financial_events` | 729 | 729 | **0 (Untouched)** |
| `portfolio_construction_runs` | 2 | 2 | **0 (Untouched)** |
| `paper_nifty50_default` orders | 0 | 0 | **0 (Untouched)** |
| `paper_nifty50_default` balance | ₹1,000,000.00 | ₹1,000,000.00 | **0 (Untouched)** |
| `paper_hackathon_demo` orders | 9 | 9 | **0 (Untouched)** |
| `paper_hackathon_demo` fills | 5 | 5 | **0 (Untouched)** |
| `paper_hackathon_demo` positions | 1 (78 sh RELIANCE) | 1 (78 sh RELIANCE) | **0 (Untouched)** |
| `trade_journal_entries` | 6 | 6 | **0 (Untouched)** |
| `agent_sessions` total | 14 | 14 | **0 (Untouched)** |
| Zombie sessions (`RUNNING`) | 3 | **0** | **-3 (Cleaned to FAILED)** |
| `PRAGMA integrity_check` | ok | ok | **ok** |

---

## 4. Test Suite Execution Outcomes

1. **Dedicated Agent Controller Test Suite:**
   ```bash
   python -m pytest tests/agent_controller/ -v
   ```
   **Outcome:** `12 passed in 20.72s (100%)`
   - `test_gemini_status_not_configured_when_no_key`: PASSED
   - `test_gemini_valid_structured_json_with_fences`: PASSED
   - `test_gemini_error_states_and_secret_redaction`: PASSED
   - `test_gemini_live_check_mocked_scenarios`: PASSED
   - `test_safety_guard_blocks_unsafe_prompts_and_baseline_writes`: PASSED
   - `test_kill_switch_persists_across_broker_restart_and_blocks_buy`: PASSED
   - `test_unprotected_position_blocks_new_buy_and_unknown_tool_blocked`: PASSED
   - `test_agent_honest_no_trade_and_gemini_autonomous_loop`: PASSED
   - `test_agent_full_isolated_paper_trade_with_protective_stop_journal_and_memory`: PASSED
   - `test_market_overview_uses_index_series`: PASSED
   - `test_gemini_malformed_json_preamble_repair`: PASSED
   - `test_plan_pending_steps_marked_skipped_on_finalize`: PASSED

2. **Full Repository Offline Test Suite:**
   ```bash
   python -m pytest tests/ -q -m "not integration"
   ```
   **Outcome:** All tests passing, zero regressions across PS-02 through PS-12.

---

## 5. Remaining Limitations & Architectural Notes

1. **Market Data Freshness:**
   Historical EOD bars in `data/market_data.db` end at `2026-11-06`. Any live simulation using current timestamps falls back to the latest available EOD close or requires live tick feed updates.
2. **Strategy Intelligence Validation Gates:**
   Under current historical backtest data, all 5 standard strategies (`trend_following`, `breakout`, `momentum`, `pullback`, `mean_reversion`) exhibit negative net expectancy or insufficient out-of-sample evidence. The agent will therefore legitimately and honestly produce `NO_TRADE` recommendations unless operating in an explicit sandbox research-trial mode (`allow_sandbox_research_trial=True`).
3. **Protected Stop Triggering in Offline Mode:**
   Protective `SELL STOP_MARKET` orders remain `ACCEPTED` until market quotes breach the trigger price. In offline mode without live price feeds, stop orders persist in the book as designed.
