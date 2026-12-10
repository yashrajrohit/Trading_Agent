# PS-10 Strategy Execution Research & Economic Viability

Implemented in [`StrategyExecutionResearchService`](file:///C:/TRADING AGENT/backend/execution_research/research/strategy_execution_service.py#L36-L415).

## 1. Viability Classification Rules
In [`classify_viability`](file:///C:/TRADING AGENT/backend/execution_research/research/strategy_execution_service.py#L55-L69):
- `INSUFFICIENT_SAMPLE`: `total_trades < 5`
- `UNPROFITABLE_EVEN_GROSS`: `gross_pnl <= 0`
- `UNPROFITABLE_AFTER_COSTS`: `gross_pnl > 0` and `net_pnl <= 0`
- `MARGINAL_COST_SENSITIVE`: `net_pnl > 0`, but either `stressed_net_2x <= 0` or `net_pnl < 0.5 * gross_pnl`
- `VIABLE_AFTER_COSTS`: positive net PnL surviving 2x cost/slippage stress and retaining at least 50% of gross PnL

## 2. Opportunity Cost vs. Avoided Losses
When an execution filter (`POL_D_LIQUIDITY_AWARE`, `POL_F_COST_AWARE`, `POL_G_COMBINED_EXECUTION`) skips a baseline trade signal, [`_opportunity_cost`](file:///C:/TRADING AGENT/backend/execution_research/research/strategy_execution_service.py#L156-L167) measures both sides against `POL_A_PS03_BASELINE`:
- `opportunity_cost_missed_winners_inr`: sum of `net_pnl` of baseline profitable trades skipped by the alternative policy
- `avoided_losing_trades_inr`: sum of `abs(net_pnl)` of baseline losing trades avoided by the filter
- `net_diff_vs_baseline_inr`: net PnL improvement or degradation vs. baseline

