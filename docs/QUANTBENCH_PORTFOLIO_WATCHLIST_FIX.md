# QuantBench — Dashboard Portfolio & Watchlist Remediation Report

**Date:** 2026-11-13  
**Status:** COMPLETE & VERIFIED  
**Scope:** Frontend Consumer-Grade Redesign, Portfolio Holdings Mapping, Market Watchlist Integration, Risk Guardrail Presentation, and Market Research Intent Routing.

---

## 1. Executive Summary

This remediation completes the user-facing fintech presentation and intent routing requirements for the final QuantBench hackathon submission:
1. **Portfolio Holdings Section:** Fixed the missing stock display on the main dashboard (`HomePage.tsx`) and the data mapping bug in `PortfolioPage.tsx`. The ₹1,02,960 invested capital is verified and clearly displayed as 78 shares of `RELIANCE.NS` (`Reliance Industries Ltd.`) protected by an active stop-loss order at ₹1,256.35.
2. **Market Watchlist Section:** Reused the existing PS-02 Pre-Market Watchlist and PS-04 Market Feed to display real-time candidates with technical indicators (RSI, MACD, RVOL), setups (Breakout/Pullback), evaluated strategies, and interactive filters (`All`, `Bullish`, `Bearish`, `Watchlist only`, `Eligible for paper evaluation`, `Rejected`).
3. **AI Research Insights Section:** Synthesized research findings highlighting leading screened candidates, the 40 disqualified universe constituents, the PS-11 adaptive capital preservation mandate, and an explicit disclosure distinguishing watchlist monitoring from trade approval.
4. **Clarified Risk Protection Presentation:** Replaced the ambiguous `"KILL SWITCH GUARD: HEALTHY & ACTIVE"` banner with four distinct, verifiable indicators (Risk Engine Operational, Daily Loss Limit Enabled 3.0%, Emergency Kill Switch Not Engaged, Paper Execution Sandbox Allowed).
5. **Market Research Query Routing:** Resolved the deterministic fallback issue where questions like *"Tell me what stocks I should trade tomorrow"* yielded a generic `NO_TRADE` decision. Stock discovery queries are now routed to `MARKET_RESEARCH`, returning structured watchlist intelligence with `WATCHLIST_ONLY` status and zero paper order generation.

---

## 2. Root Cause Diagnoses

### A. Missing Stock Holdings Despite ₹1,02,960 Invested
- **Symptoms:** The dashboard displayed ₹1,02,960 invested in positions, but no stock symbols or company names were visible.
- **Root Cause 1 (`HomePage.tsx`):** The main landing dashboard had a balance summary card and performance chart, but completely lacked a "Your Holdings" component or table.
- **Root Cause 2 (`PortfolioPage.tsx` Data Mapping Bug):** Line 55 read:
  ```typescript
  const positions: any[] = accountData?.positions || [];
  const openOrders: any[] = accountData?.open_orders || [];
  ```
  However, the backend endpoint `GET /api/dashboard/agent/paper-account` returns `res.data.account.positions` and `res.data.account.open_orders`. Because `accountData?.positions` was undefined, the positions array evaluated to `[]`, triggering the empty state even when positions existed in `accountData.account.positions`.
- **Mathematical Reconciliation:**
  - **Symbol:** `RELIANCE.NS` (`Reliance Industries Ltd.`)
  - **Quantity:** 78 shares
  - **Average Entry Price:** ₹1,320.66
  - **Invested Cost:** 78 × ₹1,320.66 = ₹103,011.48
  - **Unrealized P&L:** -₹51.48 (-0.05%)
  - **Current Market Value:** ₹103,011.48 + (-₹51.48) = **₹102,960.00**
  - **Available Cash:** ₹896,202.75
  - **Total Equity:** ₹896,202.75 + ₹102,960.00 = **₹999,162.75** (Exact match)
  - **Protective Stop Order:** `STOP_MARKET` `SELL` 78 shares @ **₹1,256.35** (`is_fully_protected: true`)

### B. Market Research Query Routed to Trade Decision Fallback
- **Symptoms:** Queries like *"Tell me what stocks I should trade tomorrow"* or *"Best shares for tomorrow to trade"* returned `DETERMINISTIC_FALLBACK` `NO_TRADE` under `pullback_strategy`.
- **Root Cause:** Intent classification in `backend/agent_controller/planner.py` matched broad trading keywords into `TRADE_DECISION`. When the decision engine ran, PS-07/PS-11 insufficient evidence rules correctly rejected paper orders, but surfaced a confusing trade-execution rejection instead of market research insights.
- **Remediation:** 
  1. Updated `classify_user_intent` in `planner.py` to route stock selection, watchlist requests, and momentum screening queries to `IntentTypeEnum.MARKET_RESEARCH`.
  2. Registered `_tool_scanner_watchlist` in `backend/agent_controller/tool_registry.py` to extract candidate metrics from `latest_NIFTY_50.json`.
  3. Structured `_build_market_research_decision` in `decision_engine.py` to return candidate symbols, indicators, setups, and explicit `WATCHLIST_ONLY` status, strictly generating zero paper orders.

---

## 3. Implementation Details

### A. Frontend Architecture (`frontend/src/`)
1. **`frontend/src/utils/companyNames.ts`:**
   - Created mapping dictionary for all 50 NIFTY 50 constituents (`RELIANCE.NS` → `Reliance Industries Ltd.`, `ICICIBANK.NS` → `ICICI Bank Ltd.`, `TCS.NS` → `Tata Consultancy Services Ltd.`, etc.) with clean fallback helpers.
2. **`frontend/src/pages/HomePage.tsx`:**
   - Restructured into a clean 5-tier consumer fintech hierarchy:
     1. **Portfolio Overview:** Hero balance card (`HeroBalanceCard`) displaying equity, cash, invested amount, and interactive area chart.
     2. **Your Holdings:** Live table showing stock symbol, company name, quantity held, average entry price, latest available price, current market value, unrealized P&L and %, protective stop status (`Protected: SELL STOP @ ₹...`), position status (`OPEN`), and a direct "Ask AI" button.
     3. **Market Watchlist:** Interactive table populated from `dashboardApi.watchlist()` with filter buttons (`All Candidates`, `Bullish`, `Bearish`, `Watchlist Only`, `Eligible for Evaluation`, `Rejected`), displaying RSI(14), MACD, RVOL, setup patterns, evaluated strategies, and `WATCHLIST_ONLY` badges.
     4. **AI Quantitative Research Insights:** Summary cards displaying top momentum candidates, reasons for the 40 constituent rejections, PS-11 adaptive evidence status, and the mandatory disclosure distinguishing watchlist screening from trade execution.
     5. **Risk Protection Architecture:** 4 distinct status cards:
        - **Risk Engine:** `OPERATIONAL` (Pre-trade compliance & sizing gate)
        - **Daily Loss Limit:** `ENABLED (3.0%)` (4.19% utilization: ₹4,190 / ₹30,000 threshold)
        - **Emergency Kill Switch:** `NOT ENGAGED` (Manual and automatic kill switch armed)
        - **Paper Execution:** `ALLOWED (MockBroker)` (Strict sandbox isolation)
3. **`frontend/src/pages/PortfolioPage.tsx`:**
   - Corrected position and order extraction from `accountData?.account?.positions` and `accountData?.account?.open_orders`.
   - Replaced ambiguous `"KILL SWITCH GUARD: HEALTHY & ACTIVE"` with the 4 distinct risk status badges.
   - Dynamic modal drawer displaying position risk allocation and downside risk at the stop level.

---

## 4. Verification and Automated Test Results

### A. Frontend Tests (Vitest)
Command executed:
```powershell
$env:PATH = "C:\Program Files\nodejs;" + $env:PATH; npm --prefix frontend test -- --run
```
Outcome:
```
✓ src/__tests__/dashboard.test.tsx (8 tests) 645ms
Test Files  1 passed (1)
Tests       8 passed (8)
```
Tests verified:
- Topbar and safety banner rendering.
- Primary route navigation (AI Assistant, Portfolio, Activity, Settings, Advanced Research).
- Educational term popovers.
- Error and empty state components.
- **Your Holdings rendering:** Verified `RELIANCE.NS`, `Reliance Industries Ltd.`, `78 shares`, and `SELL STOP @ ₹1,256.35`.
- **Market Watchlist rendering:** Verified `ICICIBANK.NS`, `TCS.NS`, and `WATCHLIST_ONLY` badge.
- **Watchlist filtering:** Verified `Bullish`, `Bearish`, and `All Candidates` filter transitions.
- **Risk Architecture:** Verified all 4 distinct indicators (`OPERATIONAL`, `ENABLED (3.0%)`, `NOT ENGAGED`, `ALLOWED (MockBroker)`).
- **Holdings empty state:** Verified clean empty state when open positions count is 0.

### B. Frontend Production Build
Command executed:
```powershell
$env:PATH = "C:\Program Files\nodejs;" + $env:PATH; npm --prefix frontend run build
```
Outcome:
```
✓ built in 5.00s
dist/index.html                   0.43 kB
dist/assets/index-DhNvoOpO.css   17.75 kB
dist/assets/index-BkXIK7Mh.js   722.12 kB
```
Zero TypeScript compilation errors; zero Vite bundling errors.

### C. Backend Agent Controller Tests (Pytest)
Command executed:
```powershell
pytest tests/agent_controller/ -v
```
Outcome:
```
tests/agent_controller/test_agent_suite.py::test_gemini_status_not_configured_when_no_key PASSED [  7%]
tests/agent_controller/test_agent_suite.py::test_gemini_valid_structured_json_with_fences PASSED [ 15%]
tests/agent_controller/test_agent_suite.py::test_gemini_error_states_and_secret_redaction PASSED [ 23%]
tests/agent_controller/test_agent_suite.py::test_gemini_live_check_mocked_scenarios PASSED [ 30%]
tests/agent_controller/test_agent_suite.py::test_safety_guard_blocks_unsafe_prompts_and_baseline_writes PASSED [ 38%]
tests/agent_controller/test_agent_suite.py::test_kill_switch_persists_across_broker_restart_and_blocks_buy PASSED [ 46%]
tests/agent_controller/test_agent_suite.py::test_unprotected_position_blocks_new_buy_and_unknown_tool_blocked PASSED [ 53%]
tests/agent_controller/test_agent_suite.py::test_agent_honest_no_trade_and_gemini_autonomous_loop PASSED [ 61%]
tests/agent_controller/test_agent_suite.py::test_agent_full_isolated_paper_trade_with_protective_stop_journal_and_memory PASSED [ 69%]
tests/agent_controller/test_agent_suite.py::test_market_overview_uses_index_series PASSED [ 76%]
tests/agent_controller/test_agent_suite.py::test_gemini_malformed_json_preamble_repair PASSED [ 84%]
tests/agent_controller/test_agent_suite.py::test_plan_pending_steps_marked_skipped_on_finalize PASSED [ 92%]
tests/agent_controller/test_agent_suite.py::test_market_research_intent_routing_and_no_paper_orders PASSED [100%]

======================== 13 passed in 60.74s (0:01:00) ========================
```

---

## 5. Submission Readiness Checklist

| Requirement | Status | Verification Method |
| :--- | :---: | :--- |
| **Visible "Your Holdings" section on main dashboard** | PASS | Rendered in `HomePage.tsx` with full company name, qty, avg entry, latest price, market value, P&L, protective stop, and status. |
| **Reconcile ₹1,02,960 invested with stock records** | PASS | 78 shares of `RELIANCE.NS` @ ₹1,320.66 entry = ₹103,011.48; unrealized P&L = -₹51.48; market value = ₹102,960.00. Total equity = ₹896,202.75 cash + ₹102,960.00 = ₹999,162.75. |
| **First-class Market Watchlist on main dashboard** | PASS | Displays PS-02/PS-04 candidate data, key indicators (RSI, MACD, RVOL), setup type, strategy, and `WATCHLIST_ONLY` badge. |
| **Watchlist Filters** | PASS | Interactive filter buttons (`All`, `Bullish`, `Bearish`, `Watchlist only`, `Eligible for paper evaluation`, `Rejected`). |
| **AI Research Insights Section** | PASS | Leading candidates, 40 universe rejections, PS-11 adaptive warnings, and explicit watchlist vs approved order disclosure. |
| **Disclose Watchlist vs Trade Approval** | PASS | Clear callout banner explaining watchlist presence is observational and requires separate PS-07/PS-11 qualification and risk gate approval. |
| **Fix Risk Status Presentation** | PASS | Ambiguous `"HEALTHY & ACTIVE"` replaced with 4 distinct indicators (Risk engine operational, Daily loss limit enabled 3.0%, Emergency kill switch not engaged, Paper order execution allowed). |
| **Market Research Intent Routing** | PASS | Stock selection queries route to `MARKET_RESEARCH`, returning candidate setups and zero paper orders. |
| **Automated Test Coverage** | PASS | 8 Vitest frontend tests + 13 Pytest backend agent tests passing with 0 failures. |
| **No Hardcoded Stock Names in Backend** | PASS | Dynamic extraction from MockBroker storage and `companyNames` utility lookup. |

