# PS-10 — Phase 0: Baseline Repository Audit

## 1. Existing Execution Architecture
The PS-02 through PS-09 quantitative paper trading platform contains three distinct execution/analytics surfaces inside `C:/TRADING AGENT/`:
- **PS-02 Historical Backtest Execution (`backend/backtesting/`)**: [`BacktestEngine`](file:///C:/TRADING%20AGENT/backend/backtesting/engine/backtest_engine.py), [`ExecutionSimulator`](file:///C:/TRADING%20AGENT/backend/backtesting/execution/execution_simulator.py#L30-L315), [`SlippageModel`](file:///C:/TRADING%20AGENT/backend/backtesting/execution/slippage_model.py#L10-L60), and [`TransactionCostModel`](file:///C:/TRADING%20AGENT/backend/backtesting/execution/transaction_cost_model.py#L11-L55) (`10` saved runs, **`2,702` simulated orders**, **`2,702` fills**, **`1,351` trades** in `data/market_data.db`).
- **PS-03 MockBroker & Paper Trading (`backend/paper_trading/`)**: [`PaperExecutionEngine`](file:///C:/TRADING%20AGENT/backend/paper_trading/execution/paper_execution_engine.py#L35-L294), `MockBroker`, and `PaperTradingStorage` (`1` account `paper_nifty50_default`, `₹1,000,000.00`, `SIGNAL_ONLY` mode -> `0` live paper orders/fills currently persisted).
- **PS-06 Trade Journal & Execution Analytics (`backend/trade_journal/`)**: [`TradeJournalService`](file:///C:/TRADING%20AGENT/backend/trade_journal/services/trade_journal_service.py#L64-L414) and [`ExecutionAnalyticsService`](file:///C:/TRADING%20AGENT/backend/trade_journal/services/execution_analytics_service.py#L37-L260) (`0` journal rows, `3` analytics rows in `data/market_data.db`).

---

## 2. Existing Order Lifecycle & Order-Type Support
- PS-03 [`PaperOrder`](file:///C:/TRADING%20AGENT/backend/paper_trading/schemas/order_schema.py#L10-L90) defines a 12-state machine (`CREATED` -> `PENDING_VALIDATION` -> `PENDING_RISK_APPROVAL` -> `SUBMITTED` -> `ACCEPTED` -> `PARTIALLY_FILLED` -> `FILLED`, plus `REJECTED`, `RISK_REJECTED`, `BROKER_REJECTED`, `CANCELLED`, `EXPIRED`) and supports `MARKET`, `LIMIT`, `STOP_MARKET`, and `STOP_LIMIT` with `DAY`/`GTC` TIF.
- PS-02 `SimulatedOrder` uses `MARKET`, `LIMIT`, `STOP_MARKET`, `STOP_LIMIT` with `PENDING`/`ACCEPTED`/`PARTIALLY_FILLED`/`FILLED`/`CANCELLED`/`EXPIRED`/`REJECTED`.

---

## 3. Existing Fill, Slippage, Cost & Latency Methodology
- **Fill Model**: PS-02/PS-03 enforce volume-participation partial fills (`max_volume_participation_rate = 5%` default) and conservative daily OHLC stop/target ambiguity (`CONSERVATIVE_STOP_FIRST`). When PS-04 feed volume is unavailable, PS-03 defaults to `HOLD_NO_FILL`.
- **Slippage Model (`SlippageModel`)**: Supports `FIXED_BPS` (`5.0` bps default), `PERCENTAGE`, `VOLUME_PARTICIPATION`, and `VOLATILITY_ADJUSTED` with directional adversity (`BUY >= ref`, `SELL <= ref`).
- **Transaction Cost Model (`TransactionCostModel`)**: Implements `NSE_CASH_DELIVERY_2025_EST` (`cost_effective_date = "2024-10-01"` in PS-03): Brokerage, STT (`0.10%` buy/sell), NSE txn (`0.00297%`), SEBI (`0.0001%`), Stamp duty (`0.015%` buy only), and GST (`18%` on services).
- **Latency (`LatencyConfig`)**: Supports deterministic `ZERO`, `FIXED`, or seeded `DETERMINISTIC_RANDOM` (`20–150 ms`, seed `42`) purely in PS-03 `PaperExecutionEngine` simulation; **real exchange latency is unavailable**.

---

## 4. Existing Execution Analytics (PS-06) & Market Data Resolution (PS-04)
- **PS-06 [`ExecutionAnalyticsService`](file:///C:/TRADING%20AGENT/backend/trade_journal/services/execution_analytics_service.py#L43-L260)** already computes per-episode `ItemizedCosts`, fill-weighted prices, completion rate, duration, and non-look-ahead slippage vs PS-04 observations or fill references. PS-10 must **reuse and extend** this service rather than building a competing trade journal.
- **PS-04 Data Resolution (`49` stored `ForwardMarketObservationRecord` rows + `5y` local EOD Parquet)**: Delayed Yahoo/EOD quotes only. **Missing capabilities** (must stay marked `UNAVAILABLE` / disabled by default):
  - Level-1 bid/ask quotes & spreads
  - Level-2 market depth & order-book snapshots
  - Exchange tick-by-tick prints, queue position & order-flow imbalance
  - Genuine intraday VWAP/TWAP schedules (cannot be fabricated from daily OHLCV)

---

## 5. Existing Research, Portfolio & Liquidity Interfaces
- **PS-02 `BacktestService`**: Exposes `run_backtest(..., save=False)` and [`run_cost_sensitivity()`](file:///C:/TRADING%20AGENT/backend/backtesting/backtest_service.py#L158-L196).
- **PS-07 `WalkForwardResearchService`**: Provides chronological rolling fold construction (`build_folds`).
- **PS-09 `PortfolioConstructionService`**: Persists `PortfolioConstructionRunRecord` allocations (`2` stored runs) with `target_shares`, `allocated_capital_inr`, `adv_participation_pct`, and `estimated_days_to_complete` at `5%` ADV cap.
- **PS-08A `EventRiskResearchService`**: Provides point-in-time `available_at_utc` disclosure records.

---

## 6. Duplication Risks, Data Gaps & Integration Risks
- **Biggest Duplication Risk**: Re-creating PS-03 MockBroker, re-writing PS-06 `ExecutionAnalyticsService` / `TradeDiscoveryService`, or re-coding PS-02 `TransactionCostModel` / `SlippageModel`. Mitigation: wrap them directly through read-only adapters (`PaperExecutionAdapter`, `JournalAdapter`, `MarketDataAdapter`, `PortfolioAdapter`).
- **Data Provenance Risk**: With `0` live PS-03 paper orders currently in SQLite, confusing simulated PS-02 fills or EOD estimates with `OBSERVED_PAPER_EXECUTION` would misrepresent reality. Every PS-10 schema record will mandate explicit `EvidenceSourceType` classification (`OBSERVED_PAPER_EXECUTION`, `OBSERVED_MARKET_DATA`, `EOD_ESTIMATE`, `SIMULATED`, `MODEL_ESTIMATE`, `UNAVAILABLE`).

---

## 7. Mandatory Reuse Matrix

| PS-10 Requirement | Existing Subsystem Inspected | Exact Reuse / Extension Action |
|---|---|---|
| Paper order & fill records | PS-03 `PaperTradingStorage` (`PaperOrder`, `PaperFill`) | **Read-only reuse** (`PaperExecutionAdapter`) |
| Historical backtest orders & fills | PS-02 `BacktestStorage` (`BacktestOrderRecord`, `BacktestFillRecord`, `BacktestTradeRecord`) | **Read-only reuse** tagged `SIMULATED` |
| Trade episodes & basic analytics | PS-06 `TradeJournalService`, `ExecutionAnalyticsService` | **Reuse & extend** (`JournalAdapter`) |
| Transaction costs | PS-02/PS-03 `TransactionCostModel`, `TransactionCostConfig` | **Reuse directly** (`0` duplicate fee math) |
| Slippage estimation | PS-02/PS-03 `SlippageModel`, `SlippageConfig` | **Reuse directly** + research stress multipliers |
| Market prices & ADV volume | PS-02 `MarketDataService`, PS-04 `ForwardMarketObservationRecord` | **Reuse** (`MarketDataAdapter`) |
| Strategy execution simulation | PS-02 `BacktestService.run_backtest(..., save=False)` | **Reuse** across cost/slippage/participation scenarios |
| Walk-forward validation | PS-07 `WalkForwardResearchService` | **Reuse** chronological fold builder |
| Portfolio capacity inputs | PS-09 `PortfolioConstructionRepository` / `CapitalAllocationPlan` | **Read-only reuse** (`PortfolioAdapter`) |
| Intraday / L1 / L2 / Tick / VWAP | Not available in PS-04 | **Disabled by default** (`UNAVAILABLE` provenance) |

