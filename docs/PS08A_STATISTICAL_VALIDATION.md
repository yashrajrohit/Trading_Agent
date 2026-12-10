# PS-08A Statistical Validation & Acceptance Discipline

## 1. Event Study Inference (`EventImpactAnalysisService`)
For every group (category, sentiment polarity, importance bucket `0-20 / 21-40 / 41-60 / 61-80 / 81-100`, and market regime):
- **Minimum Sample Guard**: `min_category_sample_size = 15` (`sufficient_sample` flag prevents small-sample over-interpretation).
- **Seeded Non-Parametric Bootstrap**: `1,000` resamples (`random_seed = 42` default) compute 95% confidence intervals `[ci_lower_pct, ci_upper_pct]` when `n >= 3`.
- **Two-Sided Sign-Flip Permutation Test**: Computes empirical `p_value_permutation` under sign symmetry `H0: E[AR] = 0`.
- **Effect Size**: Standardized Cohen's `d` (`mean_ab / std_ab`).
- **Benjamini-Hochberg FDR Adjustment**: `_benjamini_hochberg()` adjusts raw permutation p-values across simultaneous category/factor tests into `p_value_bh_adjusted` to control false discoveries.

## 2. Strategy Validation (`EventAwareStrategyResearchService`)
- **Identical Control Baseline**: Reproduces PS-07 baseline via `BacktestService.run_backtest(..., save=False, entry_gate=None)`.
- **Counterfactual Skipped-Trade Opportunity Cost**: Matches blocked candidate entry plans (`decision_date` within 0..4 calendar days) against executed baseline trades to quantify `avoided_losing_trades` vs `missed_profitable_trades` (`net_opportunity_benefit`).
- **Statistical Bootstrap**: Reuses PS-07 `StatisticalValidationService.validate_trade_pnls()` (IID + Circular Block Bootstrap & Wilson CIs).
- **Chronological Walk-Forward (`run_walk_forward_validation`)**: Uses PS-07 `WalkForwardResearchService.build_folds()` on chronological out-of-sample test spans.
- **Strict Acceptance Classification (`StrategyAcceptanceStatus`)**:
  - `RESEARCH_VALIDATED`: Higher net P&L, non-worse drawdown, survivorship-clean sample (`>= 15` events, `>= 10` trades).
  - `ELIGIBLE_WITH_LIMITATIONS`: Improved return & non-worse drawdown with survivorship/sample caveats.
  - `REJECTED_NEGATIVE_IMPACT`: Degraded net P&L without drawdown reduction (logged openly and never suppressed).
  - `INSUFFICIENT_EVIDENCE`: Zero blocked entries, `< 10` trades, or inconclusive return/drawdown tradeoff.

