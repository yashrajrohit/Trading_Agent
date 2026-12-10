# PS-07 Statistical Validation & Hypothesis Testing Safeguards

Implemented in [`StatisticalValidationService`](file:///C:/TRADING%20AGENT/backend/strategy_research/services/statistical_validation_service.py).

## 1. Non-Parametric Trade-Level Uncertainty Quantification
Rather than assuming Gaussian returns or relying solely on point Sharpe ratios:
1. **Seeded IID Bootstrap** (`bootstrap_samples`, default `2000`, `deterministic_rng(seed)`): Resamples observed trade net P&Ls with replacement to compute the `confidence_level` (`95%`) mean expectancy interval `[ci_lower_mean_pnl_inr, ci_upper_mean_pnl_inr]`.
2. **Circular Block Bootstrap** (`block_size`, default `5`): Wraps cyclic trade blocks of length $b = \min(\text{block\_size}, n)$ to preserve short-horizon autocorrelation and regime clustering, yielding `[block_ci_lower_mean_pnl_inr, block_ci_upper_mean_pnl_inr]`. When the IID CI excludes zero while the Circular Block CI crosses zero, PS-07 issues an explicit `Dependence caution` warning.
3. **Wilson Score Binomial Win-Rate CI**: Computes `[win_rate_ci_lower_pct, win_rate_ci_upper_pct]` without unstable normal-approximation blowups at small $n$.

## 2. Multiple-Testing Bias & Deflated Expectancy Warnings
- `candidates_tested_in_search` ($M$) and `strategy_versions_evaluated` ($V$) are recorded explicitly.
- Whenever $M > 1$, PS-07 appends a warning noting that unadjusted confidence intervals understate false discovery probability, alongside a `deflated_sharpe_note` stating sample sufficiency ($n \ge 30$).

## 3. Conservative Statistical Classifications
| Classification | Condition / Meaning |
|---|---|
| `INSUFFICIENT_SAMPLE` | $n = 0$ or $n < \text{minimum\_trade\_count}$ (`30`) with $\bar{x} \ge 0$ |
| `NEGATIVE_EXPECTANCY` | $\bar{x} \le 0$ (or $\bar{x} < 0$ at small $n$) |
| `OOS_EVIDENCE_SUPPORTED` | $n \ge 30$, `is_out_of_sample=True`, AND `block_ci_lower_mean_pnl_inr > 0` |
| `REQUIRES_MORE_VALIDATION` | $\bar{x} > 0$, `ci_lower > 0`, but `block_ci_lower <= 0` |
| `POSITIVE_BUT_UNCERTAIN` | $\bar{x} > 0$, `ci_upper > 0`, both lower bounds cross zero |
| `INCONCLUSIVE` | Otherwise |

Only non-negative classifications passing `stat_ok` (`not in {INSUFFICIENT_SAMPLE, NEGATIVE_EXPECTANCY}`) may satisfy [`StrategyPromotionService`](file:///C:/TRADING%20AGENT/backend/strategy_research/services/promotion_service.py).

