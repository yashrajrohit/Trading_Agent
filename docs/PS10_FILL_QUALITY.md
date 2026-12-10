# PS-10 Fill Quality, Lifecycle & Simulated Latency

Implemented in [`FillQualityAnalyzer`](file:///C:/TRADING AGENT/backend/execution_research/execution_quality/fill_quality.py#L14-L74).

## 1. Metrics Computed
- `filled_orders`: count with `order_status == "FILLED"`
- `partially_filled_orders`: count with `order_status == "PARTIALLY_FILLED"` or `0 < filled_quantity < requested_quantity`
- `unfilled_orders`: count with `filled_quantity == 0`
- `cancelled_orders`, `rejected_orders`, `expired_orders` & percentage rates
- `mean_fill_ratio = sum(filled_quantity) / sum(requested_quantity)`
- `mean_fills_per_order = total_fills / total_orders`
- `completion_rate_pct = 100 * (filled + partial) / total_orders`

## 2. Latency & PS-06 Reuse
- `mean_simulated_latency_ms`: computed strictly from MockBroker's deterministic `(eligible_at - accepted_at)` delta when both timestamps exist.
- `real_exchange_latency_status`: permanently tagged `EvidenceSourceType.UNAVAILABLE` because NSE matching-engine timestamps are not observable.
- `ps06_reused_metrics`: preserves read-only summary metrics queried via PS-06's `ExecutionAnalyticsService` alongside `PaperTradingStorage` inspection in `ExecutionDataNormalizer`.

