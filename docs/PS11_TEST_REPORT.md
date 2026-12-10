# PS-11 Test & Verification Report

## 1. Automated Pytest Regression Results

### Targeted PS-11 Test Suites (`8` Tests)
- **Command**: `python -m pytest tests/test_strategy_intelligence_universe_eligibility_ranking_perf.py tests/test_strategy_intelligence_correlation_regime_allocation.py tests/test_strategy_intelligence_portfolio_adaptive_walkforward_safety.py -v`
- **Outcome**: **`8 passed` in `13.07s`** (0 failed, 0 skipped)
- **Verified Behaviors**:
  1. `test_universe_eligibility_point_in_time_and_gates`: verifies `ELIGIBLE_FOR_ALLOCATION_RESEARCH`, `UNAVAILABLE` (future `available_from_date`), `RESEARCH_ONLY` + `positive_allocation_blocked=True` (negative expectancy), `INACTIVE` (zero trades & manual toggle), `INSUFFICIENT_EVIDENCE` (`< 20` sessions), and `REJECTED` (drawdown breach).
  2. `test_performance_rolling_trading_sessions_and_transparent_ranking`: verifies `20/60/120/252` trading-session sufficiency flags, zero-variance inactive exclusion, zero upward imputation on missing PS-07 validations (`weighted_contribution == 0.0`), and score disclaimer.
  3. `test_correlation_sign_clusters_misalignment_and_zero_variance_guard`: verifies `+1.0` duplicate correlation, `-1.0` inverse correlation, inner date alignment on partial overlaps (`45` sessions), connected cluster detection, and Effective N / Diversification Ratio.
  4. `test_all_nine_allocation_methods_constraints_and_fallback_provenance`: exercises `ALLOC_A_EQUAL_WEIGHT` through `ALLOC_I_COMBINED_ADAPTIVE` enforcing cash reserve, single-strategy cap, and explicit `FALLBACK_USED` provenance when strategies `< min_eligible_strategies`.
  5. `test_regime_intelligence_analyzer`: verifies regime breakdown aggregation and regime-conditioned eligibility.
  6. `test_multi_strategy_portfolio_shared_capital_and_conflict_policies`: verifies shared capital ceiling (`<= 95%` deployed, no negative cash) and all 4 conflict-resolution policies (`NET_COMPATIBLE_EXPOSURE`, `PRIORITY_ALLOCATION_WEIGHTED`, `RISK_WEIGHTED_AGGREGATION`, `SUBPORTFOLIO_ISOLATION`).
  7. `test_no_lookahead_adaptive_replay_walk_forward_cost_and_persistence`: verifies bit-for-bit identical frozen weights under severe future crashes injected after `cutoff_date`, `NoLookAheadViolationError` on inverted timestamps, chronological adaptive steps (`cutoff < step_date`), untouched holdout, bootstrap stats, cost erosion, capital budgets, and isolated PS-11 persistence without touching upstream tables.
  8. `test_safety_constraints_cannot_be_bypassed`: verifies `SafetyConstraintViolationError` whenever non-research switches are altered.

### Complete Offline Platform Suite (Executed After Final Code Edits)
- **Command**: `python -m pytest tests/ -v -m "not integration"`
- **Outcome**: **`162 passed, 4 deselected` in `112.50s` (`0:01:52`)**
- **Failed**: `0` | **Skipped**: `0` | **Deselected**: `4` (live-network `@pytest.mark.integration` tests excluded by `-m "not integration"`).

---

## 2. Live NIFTY 50 Smoke & Pipeline Verification (`data/market_data.db`)

| Command | Exit | Key Observed Evidence |
|---|---:|---|
| `python main.py --task strategy-universe --start-date 2026-01-01 --end-date 2026-10-30 --as-of-date 2026-10-30` | `0` | `5` strategies: `4` active `RESEARCH_ONLY` (`breakout`, `momentum`, `pullback`, `trend_following`), `1` `INACTIVE` (`mean_reversion`) |
| `python scripts/run_strategy_intelligence.py --start-date 2026-01-01 --end-date 2026-10-30 --as-of-date 2026-10-30` | `0` | `PS11EXP_0DE06E7BE2`: `overall_conclusion=INSUFFICIENT_EVIDENCE`, Equal Weight `-5.19%` vs Adaptive `-4.76%`, `5` WF folds + untouched holdout, `0/8` robustness scenarios survived positively, PS-08A `POL_B_EARNINGS_WINDOW` compared (`81 -> 80` trades, `-₹104,647 -> -₹101,591.12`) |
| `python main.py --task strategy-intelligence-report` | `0` | Re-exported all 14 report bundles (`31` MD/JSON/CSV files) in `reports/strategy_intelligence/` |

---

## 3. Protected Upstream State Check (Before vs. After All PS-11 Runs)
Identical counts before and after every PS-11 command (`0` unintended mutations):
- `BacktestRunRecord=10`, `BacktestOrderRecord=2702`, `BacktestFillRecord=2702`, `BacktestTradeRecord=1351`
- `PaperAccountRecord=1`, `PaperOrderRecord=0`, `PaperFillRecord=0`
- `PortfolioSnapshotRecord=1` (PS-05), `TradeJournalRecord=0` / `TradeAnalyticsRecord=3` (PS-06)
- `ResearchExperimentRecord=19` (PS-07), `EventAwareStrategyExperimentRecord=2` (PS-08A)
- `PortfolioConstructionRunRecord=2` (PS-09), `ExecutionResearchExperimentRecord=3` (PS-10)

