# PS-10 Execution Data & Microstructure Limitations

## Purpose
This document records what market and execution data are genuinely available in PS-10 versus what capabilities are explicitly disabled (`UNAVAILABLE`) until suitable intraday/order-book feeds exist.

---

## 1. Available vs. Disabled Microstructure Capabilities

| Capability | Current Status | Provenance Tag | Notes |
| --- | --- | --- | --- |
| Daily NSE OHLCV bars (`MarketDataService`) | Enabled | `OBSERVED_MARKET_DATA` / `EOD_ESTIMATE` | Primary basis for ADV, volatility, and execution simulation |
| Paper orders & fills (`MockBroker` / PS-03) | Enabled (read-only wrapper) | `OBSERVED_PAPER_EXECUTION` | Preserves PS-03 accounting authority |
| Persisted backtest orders & fills (PS-02) | Enabled (read-only) | `SIMULATED` | Explicitly separated from paper execution |
| Pre-trade / post-trade ADV liquidity tiers | Enabled | `EOD_ESTIMATE` | 20-day rolling ADV shares & INR (`<= trade_date - 1`) |
| 1-minute / 5-minute intraday bars | **Disabled** | `UNAVAILABLE` | `IntradayCapabilityReport.intraday_bars_1m_available = False` |
| L1 Bid-Ask spread quotes | **Disabled** | `UNAVAILABLE` | Never fabricated from OHLC high/low |
| L2 order-book depth & queue position | **Disabled** | `UNAVAILABLE` | `DisabledIntradayMicrostructureProvider` stub active |
| Time & Sales tick prints | **Disabled** | `UNAVAILABLE` | Exchange matching-engine queue unobservable |
| True VWAP / TWAP benchmarks | **Disabled** | `UNAVAILABLE` | `enable_true_vwap_twap = False` |
| Exchange-wire latency (ms) | **Disabled** | `UNAVAILABLE` | Only MockBroker deterministic `simulated_latency_ms` exists |

---

## 2. Hard Invariants Enforced in Code

1. **`enable_intraday_microstructure = False`** and **`enable_true_vwap_twap = False`** in [`ExecutionSimulatorSettings`](file:///C:/TRADING AGENT/backend/execution_research/config.py#L35-L44).
2. Calling `TransactionCostAnalyzer.compute_implementation_shortfall(..., CostBenchmarkType.VWAP)` returns `provenance = EvidenceSourceType.UNAVAILABLE` with warning `"VWAP_BENCHMARK_UNAVAILABLE: Genuine intraday tick/bar data is missing."`.
3. `ResearchExecutionSimulator` raises `UnsupportedMicrostructureModeError` if `ExecutionOrderStyle.TWAP_STYLE` or `ExecutionOrderStyle.VWAP_STYLE` execution is requested while `enable_true_vwap_twap = False`.
4. `CostDecompositionItem.spread_cost_inr` remains `None` with `spread_provenance = EvidenceSourceType.UNAVAILABLE`.
5. `MarketImpactEstimator.calibrate_from_observed(...)` refuses calibration (`calibration_eligible = False`) when fewer than `min_calibration_samples` (default `30`) observed PS-03 samples exist.
