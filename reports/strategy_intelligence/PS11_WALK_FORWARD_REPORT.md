# PS-11 Walk-Forward & Untouched Holdout Report
- Experiment ID: `PS11WF_CF493310C4` | Span: `2026-01-01..2026-10-30` | Holdout: `2026-09-30..2026-10-30` (`preserved_untouched=True`)
- Conclusion: **`INSUFFICIENT_EVIDENCE`** — Both Adaptive (-4.14%) and Equal Weight (-4.20%) lost money out-of-sample across 5 folds (95% CI [-0.034, 0.066]%); zero positive edge established.
- Failures Detected: `['NEGATIVE_OOS_EXPECTANCY', 'STATISTICALLY_INSIGNIFICANT_DIFFERENCE_CI_INCLUDES_ZERO']`

| Fold / Holdout | Span | Equal Weight % | Adaptive % | Diff % | Adaptive Turnover |
|---|---|---:|---:|---:|---:|
| Fold 1 | `2026-05-01..2026-05-30` | -0.68% | -0.62% | +0.06% | 0.0000 |
| Fold 2 | `2026-05-31..2026-06-29` | -1.05% | -0.97% | +0.08% | 0.0053 |
| Fold 3 | `2026-06-30..2026-07-29` | 0.25% | 0.19% | -0.06% | 0.0090 |
| Fold 4 | `2026-07-30..2026-08-28` | -0.37% | -0.42% | -0.05% | 0.0167 |
| Fold 5 | `2026-08-29..2026-09-27` | -2.40% | -2.35% | +0.05% | 0.0138 |
| HOLDOUT | `2026-09-30..2026-10-30` | 0.00% | -0.00% | +0.00% | 0.0062 |
