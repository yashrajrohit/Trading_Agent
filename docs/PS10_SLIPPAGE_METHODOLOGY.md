# PS-10 Slippage Methodology

Implemented in [`SlippageAnalyzer`](file:///C:/TRADING AGENT/backend/execution_research/slippage/slippage_analyzer.py#L23-L100).

## 1. Sign & Formula
For every normalized fill with a valid positive `reference_price`:
- **BUY orders**: `slippage_bps = + ((fill_price - reference_price) / reference_price) * 10,000`
- **SELL orders**: `slippage_bps = - ((fill_price - reference_price) / reference_price) * 10,000`

Positive `slippage_bps` always indicates an **adverse** execution price relative to the reference price (`adverse_pct` tracks fills with `slippage_bps > 0`; `favorable_pct` tracks fills with `slippage_bps < 0`).

## 2. Provenance Separation & Summary Statistics
[`SlippageAnalyzer.analyze`](file:///C:/TRADING AGENT/backend/execution_research/slippage/slippage_analyzer.py#L59-L100) never pools observed paper fills with simulated backtest fills without distinction:
- `OBSERVED_PAPER_EXECUTION` mean bps (`MockBroker` fills from PS-03)
- `SIMULATED` mean bps (persisted `BacktestFillRecord` rows from PS-02)
- `EOD_ESTIMATE` model-impact mean bps

For each group (`by_symbol`, `by_order_type`, `by_strategy`), `_summarize_group` computes sample count, `mean_bps`, `median_bps`, `p75_bps`, `p95_bps`, `adverse_pct`, `favorable_pct`, and `total_slippage_inr`.

