# PS-09 Chronological Walk-Forward & Untouched Holdout Validation

## 1. Fold Construction
`PortfolioResearchService.run_walk_forward()` carves out an explicit final **untouched holdout window** (`holdout_months = 1` default, chronologically after all walk-forward folds) before partitioning the preceding history via PS-07 `WalkForwardResearchService.build_folds()` (`Rolling`, e.g., `train = 3m`, `validation = 1m`, `test = 1m`, `step = 1m`).

## 2. Anti-Leakage Discipline
- All covariance matrices, trailing volatilities, candidate rankings, and Mean-Variance trailing expected return inputs ($\mu$) at any decision date $t$ strictly use bars with `date <= t`.
- Test folds are never used to tune optimization weights, covariance shrinkage, or thresholds.
- The untouched final holdout is evaluated **once** strictly for final auditing (`holdout_preserved_untouched = True`).

