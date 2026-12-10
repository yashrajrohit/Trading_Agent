# PS-11 No-Lookahead & Anti-Survivorship Design

1. **Strict Chronological Cutoff (`assert_chronological_cutoff`)**:
   In [`validators.py`](file:///C:/TRADING AGENT/backend/strategy_intelligence/validators.py#L21-L26) and [`StrategyAllocationEngine.compute_allocation`](file:///C:/TRADING AGENT/backend/strategy_intelligence/allocation/allocation_engine.py), every weight calculation accepts `information_cutoff_date <= decision_date` and slices synchronized strategy returns via `hist_returns_df[hist_returns_df.index <= information_cutoff_date]`. Injecting crashes or extreme gains after `information_cutoff_date` produces bit-for-bit identical frozen weights.
2. **Chronological Adaptive Replay (`run_adaptive_replay`)**:
   At each rebalance step `t`, weights are computed from dates strictly `< t` (`information_cutoff_date = dates[idx - 1]`), frozen, and evaluated forward across `[t, t_next)`.
3. **Point-in-Time Strategy Availability & No Survivorship Filtering**:
   [`StrategyUniverseEligibilityEngine`](file:///C:/TRADING AGENT/backend/strategy_intelligence/intelligence/universe_eligibility.py) enforces `available_from_date <= as_of_date`, preserves failed/negative-expectancy strategies (`RESEARCH_ONLY`), zero-trade inactive strategies (`INACTIVE`), and rejected strategies (`REJECTED`) without retrospective pruning, while marking `is_survivorship_bias_free = False` when current index constituents are used.
4. **PS-08A Point-in-Time Event Integration**:
   Reuses `PointInTimeEventFilter` enforcing `available_at_utc <= decision_timestamp_utc`.
5. **Untouched Holdout Preservation**:
   [`StrategyIntelligenceValidationRunner.run_walk_forward_and_holdout`](file:///C:/TRADING AGENT/backend/strategy_intelligence/research/validation_runner.py) reserves the trailing `holdout_months` block completely outside walk-forward folds and evaluates it strictly once after fold completion without tuning.

