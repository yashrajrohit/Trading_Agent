# PS-10 Transaction Cost Analysis Overview

[`TransactionCostAnalyzer.analyze_orders`](file:///C:/TRADING AGENT/backend/execution_research/cost_analysis/tca_service.py#L95-L200) aggregates order-level cost decompositions into [`TransactionCostAnalysisReport`](file:///C:/TRADING AGENT/backend/execution_research/tca_service.py#L182-L199):
- `total_notional_inr`: sum of `filled_quantity * average_fill_price`
- `total_brokerage_inr`, `total_statutory_charges_inr`, `total_slippage_inr`
- `total_execution_cost_inr = brokerage + statutory + slippage` (excludes hypothetical `MODEL_ESTIMATE` impact from realized cost so modeled and realized figures never mix)
- `mean_cost_bps`: notional-weighted mean execution cost in basis points (`sum(cost_bps * notional) / total_notional_inr`)
- `total_market_impact_estimate_inr`: reported separately under `MODEL_ESTIMATE`
- `net_pnl_after_costs_inr = gross_pnl_inr - total_execution_cost_inr` when `gross_pnl_inr` is supplied
- `spread_provenance = EvidenceSourceType.UNAVAILABLE`

