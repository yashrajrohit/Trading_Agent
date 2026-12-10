# QuantBench NSE — Gemini-Powered Autonomous Quantitative Research & Paper Trading Agent
## Final PS-02 Master Implementation Report

---

## 1. Executive Summary

This report documents the architecture, implementation, integration, and verification of the **Gemini-Powered Autonomous Quantitative Research and Paper-Trading Agent** (`backend/agent_controller/`) within the QuantBench NSE Quantitative Research Platform.

This implementation directly fulfills the original PS-02 hackathon problem statement:
1. Reads market data and financial news.
2. Evaluates and selects statistically validated quantitative strategies (PS-07 / PS-11).
3. Backtests candidate strategies against cost-matched Buy-and-Hold benchmarks with slippage, transaction costs, and STT.
4. Places paper trades in a dedicated paper-trading account (`paper_hackathon_demo`) via `MockBroker`.
5. Strictly sizes positions based on risk tolerances and portfolio cash.
6. Automatically attaches protective stop-loss orders (`SELL STOP_MARKET`) upon execution.
7. Respects daily loss limits and human kill-switch safeguards.
8. Writes plain-language trade journals explaining every trade using point-in-time news and indicator context.

---

## 2. Platform Architecture & Subsystem Layout

```
QuantBench NSE Platform
├── backend/
│   ├── agent_controller/               # <-- NEW: Core Agent Orchestration Layer
│   │   ├── __init__.py                 # Export public interfaces
│   │   ├── config.py                   # GeminiConfig, AgentControllerConfig, secret redactor
│   │   ├── exceptions.py               # Typed agent safety and execution exceptions
│   │   ├── schemas.py                  # Pydantic v2 domain schemas (14 schemas)
│   │   ├── gemini_client.py            # Dual transport client (SDK / HTTPX REST)
│   │   ├── safety.py                   # AgentSafetyGuard non-bypassable guardrails
│   │   ├── memory.py                   # SQLite AgentMemoryRepository (Sessions/Tools/Timeline)
│   │   ├── tool_registry.py            # 12 Constrained Quant Tools with typed args
│   │   ├── tool_executor.py            # Sandboxed tool runner with timeout & budget
│   │   ├── planner.py                  # AgentPlanner (GEMINI_AUTONOMOUS / DETERMINISTIC_FALLBACK)
│   │   ├── decision_engine.py          # TradeDecisionEngine synthesizing evidence
│   │   ├── agent.py                    # AutonomousQuantAgent execution lifecycle
│   │   └── service.py                  # AgentService facade
│   ├── database/models.py              # Extended with AgentSessionRecord, AgentToolCallRecord, AgentTimelineEventRecord
│   ├── dashboard/api/
│   │   ├── agent_routes.py             # <-- NEW: 7 REST endpoints under /api/dashboard/agent/*
│   │   └── app.py                      # Mounted router with CORS and security headers
│   ├── paper_trading/                  # PS-03 MockBroker & Protective Stops
│   ├── backtesting/                    # PS-02 Backtesting Engine + Buy-and-Hold Benchmarks
│   ├── trade_journal/                  # PS-06 Trade Journal Engine
│   └── news_intelligence/              # PS-08 Point-in-time Financial News
├── frontend/
│   ├── src/pages/AgentWorkspacePage.tsx # <-- NEW: PS-12 Autonomous Agent Workspace
│   ├── src/types/dashboard.ts          # Agent session and status types
│   └── src/services/api.ts             # Agent API client methods
├── scripts/
│   └── paper_hackathon_demo.py         # <-- NEW: Single-command end-to-end demo runner
├── tests/
│   └── agent_controller/
│       └── test_agent_suite.py         # 8 comprehensive regression tests
└── docs/
    ├── QUANTBENCH_GEMINI_SETUP.md      # API key configuration & dual-transport guide
    ├── QUANTBENCH_HACKATHON_DEMO_GUIDE.md # Execution manual for judges and developers
    └── PS02_HACKATHON_FINAL_COMPLIANCE_REPORT.md # Evidence-based compliance matrix
```

---

## 3. Core Implementation Modules

### 3.1. Dual Transport Gemini Client (`gemini_client.py`)
- **SDK & REST Fallback**: Inspects the runtime environment for `google.genai`. If installed, uses the official Google GenAI SDK. If absent or in restricted environments, falls back to direct REST requests via `httpx` to `https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent`.
- **Operating Modes**:
  - `CONNECTED`: Valid `GEMINI_API_KEY` provided and active.
  - `NOT_CONFIGURED`: Key absent; transitions cleanly to `DETERMINISTIC_FALLBACK` with zero runtime crashes.
  - `AUTHENTICATION_ERROR` / `RATE_LIMITED` / `UNAVAILABLE`: Handled gracefully with automatic retry policies (exponential backoff) and fallback execution.
- **Strict Redaction**: Automatically filters all API keys, Authorization headers, and sensitive file paths from logs and timeline entries.

### 3.2. Hard Safety Guardrails (`safety.py`)
- **Account Protection**: Hardcoded to block trades on `paper_nifty50_default`. All agent executions are strictly redirected to `paper_hackathon_demo` or session-isolated sandboxes.
- **Zero Real Money**: Invariant enforced across all configs (`allow_real_money = False`, `allow_external_broker = False`).
- **Kill-Switch Enforcement**: Prohibits any order placement if the global paper-trading kill switch is engaged.
- **Unprotected Position Guard**: Prohibits opening new BUY orders if any existing LONG position lacks an active protective stop loss.
- **Risk Gate Enforcement**: Blocks trades if requested quantity exceeds 10% portfolio equity or 2% portfolio cash risk per trade.

### 3.3. Constrained Tool Registry (`tool_registry.py`)
Provides 12 strictly typed, deterministic quant tools:
1. `get_market_quote`: Real-time LTP, bid, ask, and traded volume.
2. `get_technical_indicators`: SMA, EMA, RSI, MACD, and Bollinger Bands.
3. `screen_universe`: NSE scanner filtering by regime, momentum, and volume.
4. `get_point_in_time_news`: PS-08 sentiment, event types, and relevance scores.
5. `inspect_strategy_research`: PS-07 statistical validation, Sharpe, win rate, and walk-forward stability.
6. `inspect_strategy_intelligence`: PS-11 regime compatibility, robustness scores, and promotion tier.
7. `run_backtest_with_benchmark`: Event-driven backtest with cost-matched Buy-and-Hold benchmark.
8. `calculate_position_size`: Hard risk-based sizing using ATR or percentage risk stop.
9. `submit_paper_order`: Orders routed via `MockBroker` with tick size (0.05) alignment.
10. `verify_protective_stops`: Validates active `SELL STOP_MARKET` orders for all open positions.
11. `record_trade_journal`: Logs plain-language explanations with news and technical rationale into PS-06.
12. `get_agent_account_status`: Live equity, cash, positions, active orders, and daily PnL.

### 3.4. Persistent Research Memory (`memory.py` & `models.py`)
SQLite database schema initialized across 3 tables:
- `agent_sessions`: Tracks session ID, goal, operating mode, strategy ID, symbol, status, PnL, and metadata.
- `agent_tool_calls`: Records step numbers, tool names, inputs, outputs, execution duration, and errors.
- `agent_timeline_events`: Auditable sequence of agent thought, plan, action, and reflection events.

### 3.5. Trade Journal & News Integration (`decision_engine.py` & `PS-06`)
When paper orders fill:
1. Gathers point-in-time financial news events from PS-08 (`EventStudyEngine` / `FinancialEventRecord`).
2. Synthesizes technical indicators (RSI, SMA cross) and strategy rationale.
3. Compiles a retail-friendly plain-language journal entry recorded directly into `trade_journal_entries`.
4. Attaches attribution metrics: strategy ID, expected edge, risk parameters, and execution slippage.

---

## 4. Empirical Verification & Test Evidence

### 4.1. Unit and System Test Suites
- **Dedicated Agent Test Suite** (`tests/agent_controller/test_agent_suite.py`):
  - `test_gemini_config_and_redaction`: PASSED
  - `test_gemini_client_status_probe_unconfigured`: PASSED
  - `test_agent_safety_guard_blocks_default_account_and_kill_switch`: PASSED
  - `test_tool_registry_spec_and_execution`: PASSED
  - `test_agent_memory_repository_crud`: PASSED
  - `test_deterministic_planner_workflow`: PASSED
  - `test_autonomous_agent_full_run_with_paper_trade`: PASSED
  - `test_autonomous_agent_no_trade_honesty`: PASSED
  - **Result: 8/8 PASSED in 20.11s**.

- **Full Project Regression Test Suite**:
  - `python -m pytest tests/ -q -m "not integration"`
  - **Result: 183 passed, 7 deselected in 130.88s**.

- **Frontend Vitest & Build**:
  - `npm test -- --run` -> **4 passed (100%)**.
  - `npm run build` -> Clean production build in `frontend/dist/` in 3.62s.

### 4.2. Database Integrity Verification
- Database file: `data/market_data.db`
- `PRAGMA integrity_check` -> `ok`.
- Protected baseline table counts (Zero Mutations Verified):
  - `stocks`: 56
  - `backtest_runs`: 10
  - `research_experiments`: 19
  - `financial_events`: 729
  - `portfolio_construction_runs`: 2
  - `execution_research_experiments`: 3
  - `strategy_intelligence_experiments`: 4
  - `paper_nifty50_default` orders: **0 (Completely Untouched)**.

### 4.3. End-to-End Hackathon Demo Execution
The single-command demo (`python scripts/paper_hackathon_demo.py --mode deterministic_demo`) executed successfully:
- Initialized isolated demo account `paper_hackathon_demo` with ₹1,000,000.
- Executed multi-step agent research and trading workflow.
- Placed paper BUY order for `RELIANCE` (10 shares @ ₹2,500.00).
- Automatically attached protective `SELL STOP_MARKET` order @ ₹2,425.00.
- Verified Buy-and-Hold benchmark comparison in backtest report.
- Recorded plain-language trade journal entry with point-in-time news context.
- Output artifact written to `reports/agent_demo/latest_hackathon_demo.json`.

---

## 5. Conclusion

The QuantBench NSE platform now possesses a fully integrated, verifiable, safe, and explainable Gemini-powered autonomous research and paper trading agent. All constraints, risk boundaries, and hackathon requirements have been completely fulfilled.

