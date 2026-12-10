# PS-09 Portfolio Optimization Methods & Fallback Policy (`backend/portfolio_construction/optimization/`)

All optimizers obey shared linear/non-linear bounds (`long_only=True`, single-stock, industry, sector, strategy, `max_holdings`, and `min_cash_reserve_pct`) and execute under SciPy `SLSQP` (`max_iterations = 500`, `tolerance = 1e-8`) with analytical projection cleanup.

## Supported Methods (`OptimizerRegistry`)
1. **Method A — Equal Weight (`equal_weight`)**: Primary baseline assigning $w_i \propto 1/N$, projected to sector/industry/stock caps.
2. **Method B — Volatility Adjusted (`volatility_adjusted`)**: Inverse-volatility allocation $w_i \propto 1/\sigma_i$ normalized under caps.
3. **Method C — Risk Parity (`risk_parity`)**: Minimizes $\sum_i \left(RC_i - \frac{\sigma_p}{N}\right)^2$. Flags `APPROXIMATE_RISK_PARITY_DUE_TO_CAPS` whenever position/industry limits prevent exact risk equalization.
4. **Method D — Regularized Mean-Variance (`mean_variance`)**: Minimizes $-\mu^T w + \frac{\lambda}{2} w^T \Sigma w + \gamma \|w\|_2^2$ (`risk_aversion = 2.0`, `l2_regularization = 0.01`). Strictly validates finite trailing point-in-time $\mu$; reduces cleanly to regularized minimum-variance if $\mu$ is absent and flags expected-return uncertainty.
5. **Method E — Maximum Diversification (`maximum_diversification`)**: Maximizes Diversification Ratio $DR(w) = \frac{w^T \sigma}{\sqrt{w^T \Sigma w}}$.
6. **Method F — Constrained Risk Budgeting (`constrained_risk_budgeting`)**: Minimizes $\sum_i \left(\frac{RC_i}{\sigma_p} - b_i\right)^2$ against normalized user budgets (`symbol`, `sector`, or `strategy`).

## Explicit Fallback Policy
When any requested optimizer fails (`NaN` returns, missing covariance, solver failure, or constraint infeasibility):
- Failure details are recorded in `original_failure_reason` and `fallback_from`.
- `OptimizerRegistry` invokes `fallback_optimizer` (`equal_weight` default), revalidates all hard constraints, and classifies status strictly as `SolverStatus.FALLBACK_USED`. Fallback weights are never disguised as optimized outputs.

