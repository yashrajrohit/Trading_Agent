# QuantBench — Direction-Aware Watchlist Screening Test & Verification Report

**Date of Report:** 2026-11-13  
**Target Subsystem:** PS-02 / PS-04 / Agent Controller / Frontend Assistant  
**Verification Status:** `INTEGRATION_VERIFIED`  

---

## 1. Feature Implementation Matrix

| Requirement / Module | Verification Category | Status & Implementation Evidence |
| :--- | :---: | :--- |
| **Intent Classification Separation** | `INTEGRATION_VERIFIED` | `BEARISH_WATCHLIST_QUERY`, `BULLISH_WATCHLIST_QUERY`, `NEUTRAL_WATCHLIST_QUERY`, and `WATCHLIST_QUERY` classified in `planner.py`. Evaluated before trade execution patterns. |
| **Multi-Signal Screening Engine** | `INTEGRATION_VERIFIED` | Evaluates 10 indicator signals (Price vs SMA20/50, SMA20 vs SMA50, RSI 14, MACD line, signal, and histogram, 20-day relative strength vs NIFTY, volume confirmation) in `DirectionalWatchlistScreeningService`. |
| **Market-Regime Independence** | `INTEGRATION_VERIFIED` | Discovers bearish stocks during a bullish market regime; flags `regime_conflict = True` and computes relative alpha vs NIFTY benchmark. |
| **Data Freshness Engine** | `INTEGRATION_VERIFIED` | Classifies EOD settlement dates (`2026-11-10` / `2026-11-06`) as `LATEST_COMPLETED_SESSION` or `STALE_DATA`; outputs prominent pre-market hypothesis disclaimer. |
| **News / PS-08 Disclosures Integration** | `INTEGRATION_VERIFIED` | Retrieves corporate events from SQLite `financial_events` and `news_articles` without lookahead. Falls back to explicit `NO_RELEVANT_DISCLOSURES_FOUND`. |
| **Short-Selling Safety Guardrail** | `INTEGRATION_VERIFIED` | Simulated paper accounts emulate NSE cash delivery; multi-day short positions are disabled. Returns `RESEARCH_ONLY` with 0 orders placed. |
| **Specific Stock Inquiries** | `INTEGRATION_VERIFIED` | Explains why `ICICIBANK.NS` is `STRONG_BULLISH` (RSI 79.7, Close > SMA20/50, +3.88% alpha); clarifies that RSI > 70 is momentum, not bearishness. |
| **Contextual Follow-ups** | `INTEGRATION_VERIFIED` | Handles *"Why is the first stock bearish?"* and *"What about bullish stocks?"* retaining memory continuity. |
| **7-Part AI Assistant Schema** | `INTEGRATION_VERIFIED` | Renders `1. Screening Summary`, `2. Candidate Table`, `3. Why Selected`, `4. Contradictory Evidence`, `5. Market Context`, `6. Strategy Assessment`, and `7. Final Recommendation`. |
| **Frontend UI Integration** | `INTEGRATION_VERIFIED` | Mapped intent badges (`badge-warn` for Bearish, `badge-success` for Bullish) in `AssistantPage.tsx`. Built and tested with zero errors. |
| **Live NSE Broker Execution** | `NOT_IMPLEMENTED` | Explicitly prohibited by core safety constraints (`allow_real_money = False`, `allow_external_broker = False`). Paper trading only. |
| **Intraday Live Real-Time Feed** | `KNOWN_LIMITATION` | Parquet datasets contain completed EOD session bars up to 2026-11-06 / 2026-11-10. Disclosed to users as pre-market research hypotheses. |

---

## 2. Files Inspected, Modified, and Created

### A. Inspected Files
- [backend/config/settings.py](file:///c:/TRADING%20AGENT/backend/config/settings.py)
- [backend/database/models.py](file:///c:/TRADING%20AGENT/backend/database/models.py)
- [backend/dashboard/adapters/platform_reader.py](file:///c:/TRADING%20AGENT/backend/dashboard/adapters/platform_reader.py)
- [backend/data_engine/data_freshness.py](file:///c:/TRADING%20AGENT/backend/data_engine/data_freshness.py)
- [data/watchlists/latest_NIFTY_50.json](file:///c:/TRADING%20AGENT/data/watchlists/latest_NIFTY_50.json)
- [data/scans/latest_NIFTY_50.json](file:///c:/TRADING%20AGENT/data/scans/latest_NIFTY_50.json)

### B. Modified Files
- [backend/agent_controller/schemas.py](file:///c:/TRADING%20AGENT/backend/agent_controller/schemas.py): Added directional intent enums (`BEARISH_WATCHLIST_QUERY`, `BULLISH_WATCHLIST_QUERY`, `NEUTRAL_WATCHLIST_QUERY`), Pydantic models (`DirectionalCandidateSummary`, `DirectionalScreeningResult`), and decision metadata fields.
- [backend/agent_controller/prompts.py](file:///c:/TRADING%20AGENT/backend/agent_controller/prompts.py): Added `DIRECTIONAL_SCREENING_EXPLANATION_PROMPT`.
- [backend/agent_controller/planner.py](file:///c:/TRADING%20AGENT/backend/agent_controller/planner.py): High-precision pattern precedence for directional watchlist screening, `extract_requested_direction`, and step orchestration.
- [backend/agent_controller/tool_registry.py](file:///c:/TRADING%20AGENT/backend/agent_controller/tool_registry.py): Registered `screen_watchlist_by_direction` tool with strict Pydantic input schema.
- [backend/agent_controller/decision_engine.py](file:///c:/TRADING%20AGENT/backend/agent_controller/decision_engine.py): Synthesizes 7-section directional screening output with deterministic fallback.
- [backend/agent_controller/agent.py](file:///c:/TRADING%20AGENT/backend/agent_controller/agent.py): Mapped `screen_watchlist_by_direction` to `directional_screening` observation key.
- [frontend/src/pages/AssistantPage.tsx](file:///c:/TRADING%20AGENT/frontend/src/pages/AssistantPage.tsx): Added visual badge pill mappings for directional screening intents.

### C. Created Files
- [backend/agent_controller/directional_screening.py](file:///c:/TRADING%20AGENT/backend/agent_controller/directional_screening.py): Core quantitative screening service.
- [tests/agent_controller/test_directional_screening.py](file:///c:/TRADING%20AGENT/tests/agent_controller/test_directional_screening.py): 34 automated unit & integration test cases.
- [docs/QUANTBENCH_DIRECTIONAL_WATCHLIST_SCREENING.md](file:///c:/TRADING%20AGENT/docs/QUANTBENCH_DIRECTIONAL_WATCHLIST_SCREENING.md): Architectural guide and specification.
- [docs/QUANTBENCH_DIRECTIONAL_SCREENING_TEST_REPORT.md](file:///c:/TRADING%20AGENT/docs/QUANTBENCH_DIRECTIONAL_SCREENING_TEST_REPORT.md): This report.

---

## 3. Automated Test Verification Results

### A. Dedicated Directional Screening Test Suite
```powershell
pytest tests/agent_controller/test_directional_screening.py -v
```
**Outcome:** `34 passed in 16.53s (100% PASS)`

Tested Categories:
1. `TestDirectionalIntentRouting` (21 tests): Verified all 10 required prompt variations, misspellings, ambiguous phrases, and intent precedence over trade execution.
2. `TestDirectionalClassificationEngine` (3 tests): Verified that RSI > 70 is not bearish, discovered 5 genuine bearish constituents (`NESTLEIND.NS`, `COALINDIA.NS`, `BRITANNIA.NS`, `INDUSINDBK.NS`, `SHRIRAMFIN.NS`), and verified neutral classifications.
3. `TestDataFreshnessValidation` (2 tests): Verified latest completed session date handling and prominent pre-market hypothesis disclosures.
4. `TestMarketRegimeIndependence` (2 tests): Verified that bearish candidates in a bullish market are discoverable and tagged with `regime_conflict = True`.
5. `TestNewsDisclosuresIntegration` (2 tests): Verified PS-08 event retrieval and deterministic execution without Gemini.
6. `TestStrategyAndRiskSafetyGuardrails` (2 tests): Verified 0 paper orders submitted and strict cash delivery restrictions.
7. `TestFollowupsAndSymbolInquiries` (2 tests): Verified *"Why is ICICIBANK not bearish?"* and *"Why is the first stock bearish?"*.

### B. Agent Controller Regression Suite
```powershell
pytest tests/agent_controller/test_agent_suite.py -k test_context_aware_market_direction_and_intent_routing -v
```
**Outcome:** `1 passed in 64.38s (100% PASS)`

### C. Frontend Production Build & Unit Tests
```powershell
npm --prefix frontend test -- --run
```
**Outcome:** `8 passed in 5.51s (100% PASS)`

```powershell
$env:PATH = "C:\Program Files\nodejs;" + $env:PATH; npm --prefix frontend run build
```
**Outcome:** `Built dist in 9.13s with zero errors (100% PASS)`

---

## 4. End-to-End Acceptance Scenarios Verification

### Scenario 1: Bearish Watchlist Query
- **Prompt:** *"Show me bearish stocks from my watchlist."*
- **Intent Classified:** `BEARISH_WATCHLIST_QUERY`
- **Output:** 5 bearish candidates (`NESTLEIND.NS`, `COALINDIA.NS`, `BRITANNIA.NS`, `INDUSINDBK.NS`, `SHRIRAMFIN.NS`).
- **Regime Conflict:** Explicitly stated that NIFTY 50 is in a `BULLISH` regime; stocks display relative weakness.
- **Orders Submitted:** **0** orders.

### Scenario 2: Relative Weakness Query
- **Prompt:** *"The market is bullish. Are there any stocks showing weakness?"*
- **Intent Classified:** `BEARISH_WATCHLIST_QUERY`
- **Output:** Discovers individual bearish laggards with regime conflict notes.

### Scenario 3: Bullish Watchlist Query
- **Prompt:** *"Show me bullish stocks."*
- **Intent Classified:** `BULLISH_WATCHLIST_QUERY`
- **Output:** Returns top bullish candidates (e.g. `ICICIBANK.NS`, `HCLTECH.NS`) with zero bearish substitutions.

### Scenario 4: Next-Day Prediction Query
- **Prompt:** *"Which stocks may fall tomorrow?"*
- **Intent Classified:** `BEARISH_WATCHLIST_QUERY`
- **Output:** Labeled as pre-market research hypotheses based on latest completed EOD settlement data. Zero fabricated opening prices or gaps.

### Scenario 5: Specific Stock Inquiry
- **Prompt:** *"Why is ICICIBANK not bearish?"*
- **Intent Classified:** `BEARISH_WATCHLIST_QUERY` (inquiry target: `ICICIBANK.NS`)
- **Output:** Reports ICICIBANK is `STRONG_BULLISH` (Close ₹1,571.20 > SMA20 > SMA50, +3.88% relative alpha). Explains that RSI of 79.7 reflects upside momentum, not a bearish breakdown.

### Scenario 6: Empty Directional Result
- **Prompt:** Filter condition returning zero matching candidates.
- **Output:** Returns `NO_CANDIDATES` with screened constituent count and exclusion rationale. Does not substitute opposing candidates.

### Scenario 7: Stale Data Disclosure
- **Output:** Explicitly notes `LATEST_COMPLETED_SESSION` (settlement date `2026-11-10` / `2026-11-06`) and informs user that live intraday feeds are offline.

---

## 5. Live Services Status

| Service | Address | Task ID | Health Status |
| :--- | :--- | :---: | :---: |
| **FastAPI Backend Server** | `http://127.0.0.1:8000` | `task-5341` | `RUNNING` (200 OK) |
| **Vite Dev Frontend Server** | `http://127.0.0.1:5173` | `task-5343` | `RUNNING` (Healthy) |

Zero real-money or live broker execution is enabled. All trading functionality remains strictly locked to educational, simulated paper trading under non-bypassable risk controls.

