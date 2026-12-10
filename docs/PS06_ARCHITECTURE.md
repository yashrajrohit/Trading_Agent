# PS-06 — Architecture, Trade Identity & Lifecycle Design

## 1. Architecture Diagram
```mermaid
flowchart TD
    S["PS-02 Strategy / Plans"] --> L["JournalSourceLoader (Read-Only)"]
    P["PS-03 Orders / Fills / Positions / Ledger"] --> L
    M["PS-04 Observations (event_ts <= exec_ts)"] --> L
    PM["PS-05 Portfolio Snapshot (Optional Cross-Check)"] --> L

    L --> D["TradeDiscoveryService (0 -> >0 -> 0 Episodes)"]
    L --> A["SignalAttributionService + OriginalTradePlanSnapshot"]
    D --> E["LifecycleService (Append-Only Dedupe Events)"]
    D --> EX["ExecutionAnalyticsService (VWAP, Slippage, Costs)"]
    D --> PNL["TradePnLService (Weighted-Avg Replay vs PS-03)"]
    A --> RR["TradeRiskAnalyticsService (Immutable Initial Risk R)"]
    EX --> Q["TradeQualityAnalyzer (10 Dimensions)"]
    PNL --> ST["StrategyAnalyticsService (Completed / Strategy / Process)"]
    D --> REC["JournalReconciliationService (Read-Only Parity Check)"]
    ST --> REP["TradeReportGenerator (JSON / Markdown / CSV)"]
```

## 2. Deterministic Trade Episode Identity Rules
Because PS-03 `paper_positions` maintains one upserted row per `(account_id, symbol)` (`uq_paper_account_symbol_pos`), PS-06 discovers distinct trade episodes directly from chronological PS-03 orders and fills per `(account_id, symbol)`:
1. **Position Holding Cycle (`0 -> >0 -> 0`)**:
   - First `BUY` fill starting from `running_qty == 0` opens an episode anchored by `order_id` (`trade_id = TRD_<SHA256(account_id|symbol|direction|anchor_id)[:14]>`).
   - Subsequent `BUY` additions (scaling in) and partial `SELL` exits while `running_qty > 0` belong to the same episode (`OPEN` -> `PARTIALLY_CLOSED`).
   - When `running_qty` reaches `0`, the episode transitions to `CLOSED`. Any subsequent `BUY` starts a **new** distinct `trade_id`.
2. **Terminal Unfilled & Open Orders**:
   - Orders with `filled_quantity == 0` in `CANCELLED`, `REJECTED`/`RISK_REJECTED`/`BROKER_REJECTED`, or `EXPIRED` become isolated non-executed journal episodes (`is_executed=False`) so unrelated rejected orders never merge into later winning trades.
3. **Anomalous Source Records**:
   - Any `SELL` fill with `running_qty == 0` is quarantined as `REQUIRES_REVIEW` (`ANOM_<id>`) with an append-only `RECONCILIATION_EXCEPTION` event.

## 3. Future Web API Integration Mapping
No web framework exists in `requirements.txt`. When FastAPI endpoints are introduced later, [`TradeJournalService`](file:///c:/TRADING%20AGENT/backend/trade_journal/services/trade_journal_service.py) maps directly to:
- `GET /api/journal/{account_id}/trades` -> `get_trade_history`
- `GET /api/journal/{account_id}/trades/{trade_id}` -> `get_trade`
- `GET /api/journal/{account_id}/trades/{trade_id}/events` -> `get_trade_events`
- `GET /api/journal/{account_id}/trades/{trade_id}/execution` -> `get_trade_execution_analytics`
- `GET /api/journal/{account_id}/performance` -> `get_overall_performance`
- `GET /api/journal/{account_id}/strategies` -> `get_strategy_performance`
- `GET /api/journal/{account_id}/quality` -> `get_behavioral_analytics`
- `GET /api/journal/{account_id}/reconciliation` -> `run_journal_reconciliation`
- `POST /api/journal/{account_id}/sync` -> `sync_trade_lifecycle`
- `POST /api/journal/{account_id}/trades/{trade_id}/annotations` -> `add_trade_annotation`

