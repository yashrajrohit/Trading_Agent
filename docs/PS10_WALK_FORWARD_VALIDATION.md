# PS-10 Chronological Walk-Forward Execution Validation

Implemented in [`StrategyExecutionResearchService.run_walk_forward`](file:///C:/TRADING AGENT/backend/execution_research/research/strategy_execution_service.py#L295-L367).

## 1. Chronological Split & Holdout Isolation
1. **Benchmark Trading Calendar**: Fetches NSE trading dates strictly bounded to `[start_date, end_date]` via `MarketDataService.get_benchmark_data()`.
2. **Untouched Final Holdout**: Reserves trailing holdout sessions (`holdout_months`, bounded cleanly by `min(max(15, holdout_months * 21), max(15, len(all_dates) // 4))` when `>= 40` sessions exist) so the holdout window is excluded from rolling fold construction.
3. **Rolling Folds (PS-07 Reuse)**: Invokes `WalkForwardResearchService.build_folds(..., window_mode="ROLLING")` across `start_date..wf_end`, persisting fold metadata into [`ExecutionResearchFoldRecord`](file:///C:/TRADING AGENT/backend/database/models.py#L2290-L2303).
4. **Out-of-Sample Policy Evaluation**: Runs each candidate policy (`POL_A_PS03_BASELINE`, `POL_B_CONSERVATIVE_SLIPPAGE`, etc.) strictly inside `test_start..test_end` per fold and once across `holdout_start..holdout_end`, computing comparative net PnL, Sharpe, drawdown, and opportunity cost with `save=False` against `BacktestService`.

