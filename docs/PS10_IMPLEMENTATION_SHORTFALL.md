# PS-10 Transaction Cost Analysis & Implementation Shortfall

Implemented in [`TransactionCostAnalyzer`](file:///C:/TRADING AGENT/backend/execution_research/cost_analysis/tca_service.py#L24-L200).

## 1. Itemized Statutory & Execution Cost Decomposition
PS-10 reuses PS-02's [`TransactionCostModel`](file:///C:/TRADING AGENT/backend/backtesting/execution/transaction_cost_model.py) (`NSE_CASH_DELIVERY_2025_EST`, effective `2024-10-01`) with zero duplicate fee tables:
- Brokerage (`brokerage_inr`)
- Statutory charges (`stt + exchange_charges + sebi_charges + stamp_duty + gst`) — falls back cleanly to `(total_transaction_cost - brokerage)` if serialized fill breakdown lacks itemized fields, without double-counting (`cost_accounting_status` marks `RECONSTRUCTED_FROM_SOURCE` vs `ALREADY_IN_NET_PNL`).
- Realized/Simulated slippage (`slippage_cost_inr`)
- Bid-Ask spread (`spread_cost_inr = None`, `spread_provenance = EvidenceSourceType.UNAVAILABLE`)
- Counterfactual Market Impact (`market_impact_estimate_inr`, `MODEL_ESTIMATE`)

## 2. Sign-Consistent Implementation Shortfall
Implemented in [`TransactionCostAnalyzer.compute_implementation_shortfall`](file:///C:/TRADING AGENT/backend/execution_research/cost_analysis/tca_service.py#L33-L93):
For `DECISION_PRICE`, `ARRIVAL_PRICE`, or `PREVIOUS_CLOSE`:
- **Adverse Cost Sign** (`sign = +1` for `BUY`, `sign = -1` for `SELL`):
  $$
  \text{IS}_{\text{bps}} = \text{sign} \cdot \frac{P_{\text{exec}} - P_{\text{bench}}}{P_{\text{bench}}} \times 10{,}000
  $$
  $$
  \text{Monetary Shortfall} = \text{sign} \cdot Q_{\text{filled}} \cdot (P_{\text{exec}} - P_{\text{bench}})
  $$
- **Unfilled Opportunity Cost** (when `requested_quantity > filled_quantity` and `terminal_price > 0`):
  $$
  \text{Opportunity Cost} = \text{sign} \cdot (Q_{\text{req}} - Q_{\text{filled}}) \cdot (P_{\text{terminal}} - P_{\text{bench}})
  $$
- **`CostBenchmarkType.VWAP`**: Returns `provenance = EvidenceSourceType.UNAVAILABLE` with `"VWAP_BENCHMARK_UNAVAILABLE: Genuine intraday tick/bar data is missing."`.

