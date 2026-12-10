# QuantBench — Context-Aware Market Direction & Trading Intent Routing Remediation Report

**Date:** 2026-11-13  
**Status:** COMPLETE & FULLY VERIFIED  
**Scope:** Conversational Intent Classification, Market Direction Analysis Workflow, Watchlist Queries, Contextual Follow-up Memory, and Automated Multi-Query Test Suite.

---

## 1. Executive Summary

This remediation resolves the conversational routing problem where broad trading and directional queries (e.g. *"So in which direction should we trade?"*, *"Which direction should we take tomorrow?"*, *"What is our trading bias?"*, *"Should we go bullish or bearish?"*) were routed to generic `PLATFORM_OVERVIEW` or `DETERMINISTIC_FALLBACK` responses.

The agent now cleanly classifies and distinguishes nine distinct conversational and trading intents:
1. **`MARKET_DIRECTION`**: Synthesizes broad index regime, market breadth, technical indicator snapshots (RSI, MACD, RVOL), PS-07 walk-forward validation evidence, PS-11 adaptive allocation, and point-in-time corporate disclosures into a structured 6-part market direction report.
2. **`WATCHLIST_QUERY`**: Filters and returns PS-02 watchlist candidates by technical bias (bullish, bearish, or all) with `WATCHLIST_ONLY` designation and zero order generation.
3. **`MARKET_RESEARCH`**: Evaluates general stock discovery and screening opportunities without trade execution.
4. **`PLATFORM_OVERVIEW`**: Answers architectural and safety questions about the QuantBench terminal.
5. **`TRADE_HISTORY`**: Explains previous paper trades from PS-06 Trade Journal records.
6. **`TRADE_DECISION`**: Evaluates explicit single-stock paper execution opportunities under deterministic risk guardrails.
7. **`PORTFOLIO_QUERY` / `PORTFOLIO`**: Inspects paper account balances, positions, and active stops.
8. **`STRATEGY_RESEARCH`**: Explains walk-forward validation folds and promotion hurdles.
9. **`GENERAL_CONVERSATION`**: Responds to retail greetings and conversational chitchat.

---

## 2. Root Cause Analysis

### A. Premature Trade Decision Keyword Matching
* **Observed Flaw:** The prompt substring `"should we trade"` was previously registered under `trade_decision_patterns`.
* **Impact:** Broad questions such as *"What should we trade?"* or conversational follow-ups like *"So in which direction should we trade?"* triggered `TRADE_DECISION`. When the decision engine ran without a single target stock, PS-07 `INSUFFICIENT_EVIDENCE` checks triggered `DETERMINISTIC_FALLBACK` `NO_TRADE` under `pullback_strategy`, confusing users who were asking for market analysis rather than executing an order.

### B. Fall-Through to Platform Overview
* **Observed Flaw:** Directional questions like *"Are we bullish or bearish?"*, *"What is our trading bias?"*, or *"Should we go bullish or bearish?"* did not match the earlier stock-discovery list (`"best shares"`, `"best stocks"`).
* **Impact:** They fell through to the catch-all return in `classify_user_intent`, returning `GENERAL_QUANTBENCH` (`PLATFORM_OVERVIEW`), generating an unrelated "About QuantBench" architectural summary instead of directional market analysis.

### C. Lack of Specialized `MARKET_DIRECTION` and `WATCHLIST_QUERY` Workflows
* Prior to this hotfix, the agent lacked a dedicated multi-factor synthesis engine for evaluating directional bias, forcing all non-trade questions into either platform overview, portfolio summary, or candidate discovery.

---

## 3. Files Changed

| File Path | Description of Changes |
| :--- | :--- |
| [backend/agent_controller/schemas.py](file:///c:/TRADING%20AGENT/backend/agent_controller/schemas.py) | Expanded `AgentIntentEnum` to include `MARKET_DIRECTION`, `WATCHLIST_QUERY`, `PLATFORM_OVERVIEW`, `PORTFOLIO_QUERY`, and `GENERAL_CONVERSATION` alongside existing enums for full backward compatibility. |
| [backend/agent_controller/prompts.py](file:///c:/TRADING%20AGENT/backend/agent_controller/prompts.py) | Added `MARKET_DIRECTION_EXPLANATION_PROMPT`, `WATCHLIST_QUERY_EXPLANATION_PROMPT`, and `PLATFORM_OVERVIEW_EXPLANATION_PROMPT` enforcing strict grounded tool outputs and structured markdown schemas. |
| [backend/agent_controller/tool_registry.py](file:///c:/TRADING%20AGENT/backend/agent_controller/tool_registry.py) | Enriched `_tool_scanner_watchlist` to extract `trend_classification`, `invalidation_condition`, `hypothetical_stop`, `positive_drivers`, and `negative_risks` for each candidate stock. |
| [backend/agent_controller/planner.py](file:///c:/TRADING%20AGENT/backend/agent_controller/planner.py) | Overhauled `classify_user_intent` with high-precision pattern priority. Added multi-step planning and deterministic next-step orchestration for `MARKET_DIRECTION`, `WATCHLIST_QUERY`, and contextual follow-ups. |
| [backend/agent_controller/decision_engine.py](file:///c:/TRADING%20AGENT/backend/agent_controller/decision_engine.py) | Implemented `_build_market_direction_decision` (with 6 mandatory sections and tomorrow-specific handling), `_build_watchlist_query_decision`, `_build_platform_overview_decision`, and `_build_general_conversation_decision`. |
| [frontend/src/pages/AssistantPage.tsx](file:///c:/TRADING%20AGENT/frontend/src/pages/AssistantPage.tsx) | Updated visual category pills and badges to support `MARKET_DIRECTION` (*"Market Bias & Regime"*) and `WATCHLIST_QUERY` (*"Pre-Market Watchlist"*). |
| [tests/agent_controller/test_agent_suite.py](file:///c:/TRADING%20AGENT/tests/agent_controller/test_agent_suite.py) | Added comprehensive automated test `test_context_aware_market_direction_and_intent_routing` verifying the exact 7 requested queries, zero paper orders, and schema compliance. |

---

## 4. Intent Routing & Workflow Improvements

### A. Context-Aware Intent Priority Order
The new `classify_user_intent` in `planner.py` evaluates queries in hierarchical order:
1. **`TRADE_HISTORY`**: Checks for execution keywords (`"latest trade"`, `"last trade"`, `"explain my trade"`, `"trade history"`).
2. **`MARKET_DIRECTION`**: Checks for directional and bias queries (`"which direction"`, `"what direction"`, `"in which direction"`, `"are we bullish or bearish"`, `"trading bias"`, `"market bias"`, `"directional stance"`, `"should we go bullish or bearish"`).
3. **`WATCHLIST_QUERY`**: Checks for specific watchlist retrieval requests (`"in my watchlist"`, `"bullish stocks"`, `"bearish stocks"`, `"which stocks are bullish"`, `"show me my watchlist"`).
4. **`TRADE_DECISION`**: Requires an explicit stock symbol hint paired with action verbs (`buy`, `sell`, `enter position`, `place a paper trade`) or `execute_paper_trade=True`.
5. **`MARKET_RESEARCH`**: Captures candidate discovery and stock screening (`"what should we trade"`, `"which stocks should we consider trading tomorrow"`, `"stocks to trade"`, `"best shares for tomorrow"`, `"momentum stocks"`).
6. **`PORTFOLIO_QUERY`**: Captures balances, positions, and open stops.
7. **`STRATEGY_RESEARCH`**: Captures backtest comparisons, Sharpe ratio queries, and walk-forward evidence.
8. **`PLATFORM_OVERVIEW`**: Captures questions about QuantBench platform, risk engine, and guardrails.
9. **`GENERAL_CONVERSATION`**: Captures retail greetings (`"hello"`, `"good morning"`).

### B. The `MARKET_DIRECTION` 6-Part Conversational Schema
When a market direction query is received, the decision engine synthesizes evidence into the following mandatory schema:
```markdown
### Market Bias
MIXED

### Preferred Direction
WAIT (Defensive / No Directional Paper-Trading Edge)

### Why?
1. Market-Wide Index Direction: NIFTY 50 closed at 25,030.35 (+0.45%) as of 2026-11-06 (BULLISH regime above 50-day SMA).
2. Individual Stock Direction: Watchlist leaders (e.g. ICICIBANK.NS @ ₹1,571.20, RVOL 2.95x) show strong momentum, but display overbought RSI (>75) creating pullback risk.
3. Strategy Evidence: All quantitative strategies (trend_following, momentum_strategy, pullback_strategy, breakout_strategy, mean_reversion) carry RESEARCH_ONLY status with INSUFFICIENT_EVIDENCE. Out-of-sample returns failed to beat cash delivery friction.
4. Capital Preservation Mandate: Preserving cash is mandatory until edge is proven.
[Preceding context notes and next-session pre-market disclaimers appended here]

### Strongest Watchlist Candidates
1. ICICIBANK.NS (ICICI Bank Ltd.)
   - Actual Latest Price & Timestamp: ₹1,571.20 (2026-11-06)
   - Bullish/Bearish Evidence: STRONG BULLISH alignment above SMA-20, SMA-50, SMA-200.
   - Technical Indicators: RSI(14): 79.6 | MACD: 31.33 | Relative Volume: 2.95x | Setup: BREAKOUT
   - Strategy-Validation Status: RESEARCH_ONLY (INSUFFICIENT_EVIDENCE under PS-07/PS-11)
   - Important Risks & Invalidation: Invalidation on breakdown below ₹1,521.70.

### Trading Assessment
WATCHLIST_ONLY
- Market-wide direction: Bullish index trend.
- Individual stock direction: Selective momentum.
- Strategy eligibility: INSUFFICIENT_EVIDENCE.
- Actual paper-trade approval: Zero orders approved.

### Final Recommendation
QuantBench does NOT support taking an aggressive directional paper-trading stance today. We recommend WAIT in 100% cash capital preservation.
```

### C. Tomorrow-Specific and Preceding Context Handling
* **"Tomorrow" Queries:** Automatically detects queries containing `"tomorrow"`, formulating the analysis as a *pre-session quantitative hypothesis* derived from confirmed EOD settlement data. Discloses that pre-session hypotheses are not confirmed intraday execution signals, and that overnight news or opening auction liquidity tomorrow may alter market direction once trading begins.
* **Contextual Follow-ups:** Follow-up questions such as *"So in which direction should we trade?"* automatically retrieve prior session memory (`get_prior_agent_memory`), maintaining continuity with preceding research discussions instead of treating turns in isolation.

---

## 5. Verification & Automated Test Results

### A. Exact Test Query Suite Verification
Automated test `test_context_aware_market_direction_and_intent_routing` in `tests/agent_controller/test_agent_suite.py` verified the exact 7 queries requested:

| Query | Routed Intent | Action Returned | Orders Submitted | Status |
| :--- | :---: | :---: | :---: | :---: |
| **"So in which direction should we trade?"** | `MARKET_DIRECTION` | `MARKET_DIRECTION_ANALYSIS` | 0 | PASS |
| **"Are we bullish or bearish?"** | `MARKET_DIRECTION` | `MARKET_DIRECTION_ANALYSIS` | 0 | PASS |
| **"Which stocks should we trade tomorrow?"** | `MARKET_RESEARCH` | `RESEARCH_WATCHLIST` | 0 | PASS |
| **"Which bullish stocks are in my watchlist?"** | `WATCHLIST_QUERY` | `WATCHLIST_QUERY_RESULTS` | 0 | PASS |
| **"Explain my latest trade."** | `TRADE_HISTORY` | `TRADE_EXPLANATION` | 0 | PASS |
| **"How does QuantBench work?"** | `PLATFORM_OVERVIEW` | `PLATFORM_OVERVIEW_BRIEF` | 0 | PASS |
| **"Should we buy RELIANCE today?"** | `TRADE_DECISION` | `NO_TRADE` (PS-07 Gated) | 0 | PASS |

### B. Full Test Suite Outcomes
1. **Backend Agent Controller Tests:**
   ```powershell
   pytest tests/agent_controller/ -v
   ```
   **Outcome:** 14 passed in 2m 48s (100% PASS).
2. **Frontend Vitest Suite:**
   ```powershell
   npm --prefix frontend test -- --run
   ```
   **Outcome:** 8 passed in 1.66s (100% PASS).
3. **Frontend Production Build:**
   ```powershell
   npm --prefix frontend run build
   ```
   **Outcome:** Vite + TypeScript build succeeded in 8.23s with zero errors.

---

## 6. Safety Controls Enforced

* **Zero Execution for Informational/Research Queries:** Informational, watchlist, and market-direction queries are strictly read-only and never create paper orders or mutate broker account balances.
* **Honest PS-07/PS-11 Guardrails:** Bullish market regimes or high candidate momentum scores never bypass strategy promotion gates. Capital preservation is recommended whenever out-of-sample edge is unverified.
* **Non-Fabrication Policy:** The agent uses only authoritative figures returned by registered tools (`25,030.35` close, `2026-11-06` settlement date, `1,571.20` ICICIBANK close). Tomorrow's open, gaps, or news are never invented.

---

## 7. Remaining Limitations

* **Session Timing:** Market analysis outside active trading hours (09:15–15:30 IST) is necessarily based on the latest authoritative EOD settlement bar and pre-market screening snapshot.
* **Sandbox Network Isolation:** Under standard sandbox execution mode, upstream live Gemini LLM calls fallback gracefully to deterministic synthesis. All deterministic synthesis paths mirror the Gemini response schema.

