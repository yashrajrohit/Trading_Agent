# PS-09 Database Schema (`backend/database/models.py`)

PS-09 adds **10 relational SQLite tables** initialized automatically via `init_db()` without modifying any PS-02 through PS-08A tables.

1. **`portfolio_construction_runs`** (`PortfolioConstructionRunRecord`): `allocation_run_id`, `decision_date`, `operating_mode`, `optimizer_used`, `solver_status`, `fallback_used`, `total_capital_inr`, `invested_capital_inr`, `cash_reserve_inr`, `config_hash`, `dataset_hash`, `created_at_utc`, `plan_json`.
2. **`portfolio_candidates`** (`PortfolioCandidateRecord`): `record_uid`, `allocation_run_id`, `candidate_id`, `symbol`, `strategy_id`, `decision_date`, `eligibility_status`, `rank_position`, `total_score`, `candidate_json`.
3. **`portfolio_optimization_results`** (`PortfolioOptimizationResultRecord`): `opt_result_id`, `allocation_run_id`, `optimizer_name`, `optimizer_version`, `solver_status`, `converged`, `fallback_used`, `estimated_volatility_pct`, `diversification_ratio`, `result_json`.
4. **`portfolio_constraint_results`** (`PortfolioConstraintResultRecord`): `check_uid`, `allocation_run_id`, `constraint_name`, `severity`, `passed`, `limit_value`, `observed_value`, `details`.
5. **`portfolio_allocations`** (`PortfolioAllocationRecord`): `alloc_uid`, `allocation_run_id` (FK ON DELETE CASCADE), `symbol`, `strategy_id`, `target_weight`, `actual_weight`, `target_shares`, `allocated_capital_inr`, `stop_loss_risk_inr`, `risk_contribution_pct`, `allocation_json`.
6. **`portfolio_risk_snapshots`** (`PortfolioRiskSnapshotRecord`): `risk_snap_id`, `allocation_run_id`, `estimation_date`, `covariance_method`, `portfolio_volatility_pct`, `diversification_ratio`, `dataset_hash`, `risk_json`.
7. **`portfolio_rebalance_runs`** (`PortfolioRebalanceRecord`): `rebalance_id`, `decision_date`, `rebalance_mode`, `should_rebalance`, `estimated_turnover_pct`, `estimated_total_costs_inr`, `post_rebalance_cash_inr`, `paper_execution_performed`, `config_hash`, `created_at_utc`, `rebalance_json`.
8. **`portfolio_research_experiments`** (`PortfolioResearchExperimentRecord`): `experiment_id`, `experiment_type` (`COMPARISON`, `WALK_FORWARD`, `ROBUSTNESS`), `start_date`, `end_date`, `is_survivorship_bias_free`, `config_hash`, `created_at_utc`, `result_json`.
9. **`portfolio_research_folds`** (`PortfolioResearchFoldRecord`): `fold_uid`, `experiment_id` (FK ON DELETE CASCADE), `fold_index`, `train_start`, `train_end`, `test_start`, `test_end`, `is_holdout`, `fold_json`.
10. **`portfolio_allocation_audits`** (`PortfolioAllocationAuditRecord`): `audit_uid`, `allocation_run_id`, `symbol`, `decision`, `event_risk_status`, `explanation`, `created_at_utc`.

