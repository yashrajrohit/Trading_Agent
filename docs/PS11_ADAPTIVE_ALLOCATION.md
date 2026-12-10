# PS-11 Conservative Adaptive Allocation Engine

Implemented in [`StrategyAllocationEngine.run_adaptive_replay`](file:///C:/TRADING AGENT/backend/strategy_intelligence/allocation/allocation_engine.py). Replays allocation decisions chronologically every `rebalance_interval_sessions` (`20`) sessions using strictly `dates < step_date`:
- **Shrinkage**: `50%` shrinkage toward Equal Weight baseline (`baseline_shrinkage = 0.50`)
- **Smoothing & Step Limits**: EMA smoothing (`smoothing_alpha = 0.30`), max single-rebalance step (`max_weight_step_change = 0.15`), hard turnover cap (`0.35`)
- **Risk & Evidence Controls**: Reverts to `ALLOC_A_EQUAL_WEIGHT` if history `< min_evidence_sessions` (`40`), blocks overweighting of negative-expectancy strategies, and applies `0.50x` exposure scaling if historical drawdown breaches `8.0%`.

