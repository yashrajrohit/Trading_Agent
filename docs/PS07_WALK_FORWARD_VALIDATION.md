# PS-07 Walk-Forward Validation & OOS Contamination Protection

## 1. Chronological Fold Construction
[`WalkForwardResearchService.build_folds`](file:///C:/TRADING%20AGENT/backend/strategy_research/services/walk_forward_service.py#L41-L83) partitions `[start_date, end_date]` into strictly disjoint sequential windows using 30-day nominal month steps (`training_months`, `validation_months`, `test_months`, `step_months`):

- **EXPANDING Mode**: Each fold starts `train_start` at `start_date` and advances `train_end`, expanding historical context across folds.
- **ROLLING Mode**: Each fold shifts `train_start` forward with `cursor` by `step_months`, keeping a fixed-length training window.
- Strict temporal ordering enforced on every fold:
  `train_start <= train_end < validation_start <= validation_end < test_start <= test_end`.

If the date span is too short to form even a single complete `(Train + Validation + Test)` fold, `run_walk_forward()` marks the experiment `FAILED`, records `failure_reason`, and raises `ValueError("Insufficient span...")`.

## 2. Leak-Free Fold Execution Protocol
Inside every fold `i`:
1. Generate bounded parameter candidates (`candidate_budget` / `custom_space`).
2. Backtest each candidate on `TRAIN` (`tag = WF{i}_TR_{j}`) and `VALIDATION` (`tag = WF{i}_VAL_{j}`).
3. Rank candidates **exclusively by Validation composite score** (`min_trades_for_selection` enforced).
4. Freeze the winning parameters + `selected_config_hash`.
5. Run the single frozen configuration **once** on `TEST` (`tag = WF{i}_TEST`). Rejected candidates never execute on `TEST`.
6. Persist each fold cleanly into `research_walk_forward_folds`.

## 3. Pooled Trade-Level OOS Aggregation
Rather than stitching equity curves with artificial resets, PS-07 aggregates **completed out-of-sample trade P&Ls** across folds (`pooled_oos_trades`, `pooled_oos_net_pnl`, `profitable_folds_count`, `completed_folds_count`) so fold-to-fold consistency and sample-size shortfalls remain explicit.

## 4. Strict Hold-Out Out-of-Sample Contamination Detection
[`OutOfSampleService`](file:///C:/TRADING%20AGENT/backend/strategy_research/services/out_of_sample_service.py) checks `research_experiment_runs` / prior OOS evaluations matching the same `(strategy_version_id, test_start, test_end)` window:
- First evaluation with frozen parameters -> `is_contaminated = False`.
- Any repeated re-evaluation on the same hold-out window -> `is_contaminated = True`, appended `"CONTAMINATION"` warning, and blocked by [`StrategyPromotionService`](file:///C:/TRADING%20AGENT/backend/strategy_research/services/promotion_service.py) via `checks["oos_uncontaminated"] = False`.

