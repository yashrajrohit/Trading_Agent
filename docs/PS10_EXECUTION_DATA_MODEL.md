# PS-10 Execution Data Model & Provenance Classification

Implemented across [`enums.py`](file:///C:/TRADING AGENT/backend/execution_research/enums.py), [`schemas.py`](file:///C:/TRADING AGENT/backend/execution_research/schemas.py), and [`ExecutionDataNormalizer`](file:///C:/TRADING AGENT/backend/execution_research/adapters/execution_data_normalizer.py).

## 1. Unified Normalized Schemas
- [`NormalizedFillRecord`](file:///C:/TRADING AGENT/backend/execution_research/schemas.py#L21-L42): captures `fill_id`, `order_id`, `symbol`, `side`, `quantity`, `reference_price`, `fill_price`, signed `slippage_bps`, `slippage_amount`, `transaction_cost`, itemized statutory charges (`brokerage`, `stt`, `exchange_charges`, `sebi_charges`, `stamp_duty`, `gst`), normalized IST/UTC timestamps, `market_source`, and `provenance`.
- [`NormalizedExecutionOrder`](file:///C:/TRADING AGENT/backend/execution_research/schemas.py#L44-L73): aggregates fill children alongside requested/filled/remaining counts, `average_fill_price`, lifecycle timestamps (`created_at_ist` through `cancelled_at_ist`), `simulated_latency_ms`, quality state (`ExecutionDataQualityStatus`), and quality issue diagnostics (`QTY_MISMATCH`, `INVALID_ORDER_QUANTITIES`, `MISSING_EXECUTION_REFERENCE`, `DAILY_OHLCV_SIMULATION_ONLY`, etc.).

## 2. Provenance & Quality Tagging (`EvidenceSourceType`)
- `OBSERVED_PAPER_EXECUTION`: orders & fills read from PS-03 `MockBroker` / `PaperTradingStorage`
- `OBSERVED_MARKET_DATA`: historical OHLCV bars from NSE via `MarketDataService`
- `EOD_ESTIMATE`: point-in-time ADV/volatility liquidity classifications
- `SIMULATED`: counterfactual simulations & persisted PS-02 `BacktestOrderRecord`/`BacktestFillRecord` rows
- `MODEL_ESTIMATE`: theoretical fixed/linear/square-root/volatility market-impact estimates
- `UNAVAILABLE`: unobservable capabilities (L1 bid/ask spreads, VWAP/TWAP benchmarks, exchange-wire latency)

