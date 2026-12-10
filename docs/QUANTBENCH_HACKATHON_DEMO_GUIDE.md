# QuantBench NSE — Single-Command Hackathon Demo Guide

## Overview

The single-command hackathon demo demonstrates all 8 core PS-02 autonomous trading agent requirements end-to-end on the **isolated paper account `paper_hackathon_demo`** without modifying the protected baseline account (`paper_nifty50_default`) or historical PS-07 through PS-11 research archives.

---

## Commands

### 1. Deterministic Paper Trading & Guardrail End-to-End Demo (Works Offline OR With Gemini)
```powershell
python scripts/paper_hackathon_demo.py --mode deterministic_demo
```
Or via the unified CLI:
```powershell
python main.py --task paper-hackathon-demo
```

### 2. Live Research Evaluation Only (Honest `NO_TRADE` Mode)
```powershell
python scripts/paper_hackathon_demo.py --mode live_research
```

### 3. Single Objective CLI Query
```powershell
python main.py --task agent-run --symbol RELIANCE.NS --strategy trend_following
```

---

## What `deterministic_demo` Verifies Live

1. **Gemini / Fallback Mode Transparency**:
   - Inspects `GEMINI_API_KEY` safely without printing or persisting secrets.
   - Runs in `GEMINI_AUTONOMOUS` when a key is present and live/reachable, or automatically uses explicit `DETERMINISTIC_FALLBACK` offline.
2. **Market Data & Point-in-Time News (`PS-02` + `PS-08`)**:
   - Queries latest NSE OHLCV, ATR/RSI/SMA indicators, and strictly point-in-time `FinancialEventRecord` disclosures via `JournalSourceLoader.find_point_in_time_events`.
3. **Strategy Selection & Cost-Matched Buy-and-Hold Backtest (`PS-07` + `PS-11` + `PS-02 Backtesting`)**:
   - Evaluates PS-07 promotion gates and PS-11 rankings honestly (`RESEARCH_ONLY` / `INSUFFICIENT_EVIDENCE` clearly disclosed).
   - Runs deterministic event-driven backtest compared against a **cost-matched same-universe Buy-and-Hold** benchmark.
4. **Deterministic Risk Sizing, Protective Stop-Loss & Paper Execution (`PS-02 Risk` + `PS-03 MockBroker`)**:
   - Computes share sizing, entry, stop-loss, and target deterministically.
   - Submits BUY order on `paper_hackathon_demo`, processes fill, and immediately attaches a protective `SELL STOP_MARKET` order via `ProtectiveStopCoordinator`.
5. **Automated Plain-Language Trade Journal (`PS-06`)**:
   - Generates a retail-readable narrative combining strategy rationale, cost-matched Buy-and-Hold context, point-in-time news summary, position sizing, and stop-loss explanation.
6. **Human Emergency Kill-Switch Verification**:
   - Trips kill switch (`HALTED`), verifies that new BUY orders are blocked persistently, and resets (`ACTIVE`) after drill verification.
7. **Persistent Agent Research Memory**:
   - Executes a follow-up question querying prior stored sessions (`agent_sessions`, `agent_tool_calls`, `agent_timeline_events`).
8. **Artifact Output**:
   - Writes structured run evidence to `reports/agent_demo/latest_hackathon_demo.json`.

---

## Dashboard UI Demo

Start the FastAPI + React dashboard backend:
```powershell
uvicorn backend.dashboard.api.app:app --host 127.0.0.1 --port 8000
```
Open `http://127.0.0.1:8000` in Chrome/Edge and select **Autonomous Agent** in the left navigation bar to inspect:
- Live Gemini status & fallback pill
- **EMERGENCY STOP / KILL SWITCH** button
- Research plan, tool call latencies, backtest vs Buy-and-Hold comparison, MockBroker positions, protective stop IDs, and plain-language trade journal.

