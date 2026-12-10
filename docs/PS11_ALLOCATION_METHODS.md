# PS-11 Capital Allocation Methods (`ALLOC_A` through `ALLOC_I`)

Implemented in [`StrategyAllocationEngine`](file:///C:/TRADING AGENT/backend/strategy_intelligence/allocation/allocation_engine.py) by delegating numerical optimization and PSD risk calculations directly to PS-09 [`OptimizerRegistry`](file:///C:/TRADING AGENT/backend/portfolio_construction/optimization/optimizer_registry.py):

| Method | Description & Reuse Backing |
| --- | --- |
| `ALLOC_A_EQUAL_WEIGHT` | Mandatory equal-weight baseline (`1/N` across active strategies within cash reserve) |
| `ALLOC_B_EQUAL_RISK_CONTRIBUTION` | PS-09 `OptimizerType.RISK_PARITY` balancing risk contributions |
| `ALLOC_C_INVERSE_VOLATILITY` | PS-09 `OptimizerType.VOLATILITY_ADJUSTED` (`w_i ∝ 1 / sigma_i`) |
| `ALLOC_D_RISK_BUDGETING` | PS-09 `OptimizerType.CONSTRAINED_RISK_BUDGETING` with configurable budgets |
| `ALLOC_E_ROBUST_MEAN_VARIANCE` | PS-09 `OptimizerType.MEAN_VARIANCE` using `0.25x` shrunk expected returns (never unshrunk means) |
| `ALLOC_F_PERFORMANCE_AWARE` | Rolling net Sharpe tilt with `50%` baseline shrinkage & negative-expectancy block |
| `ALLOC_G_DIVERSIFICATION_AWARE` | PS-09 `OptimizerType.MAXIMUM_DIVERSIFICATION` |
| `ALLOC_H_REGIME_AWARE` | Point-in-time `MarketRegimeDetector` payoff tilt with `50%` equal-weight shrinkage |
| `ALLOC_I_COMBINED_ADAPTIVE` | Inverse-vol + net Sharpe + cost penalty + baseline shrinkage + EMA smoothing + max step + drawdown throttle |

Every method enforces `long_only = True`, `min_cash_reserve_pct` (`5.0%`), `max_strategy_weight` (`45%`), `max_family_allocation` (`65%`), `max_cluster_allocation` (`70%`), `max_turnover_per_rebalance` (`0.35`), and reverts to `ALLOC_A_EQUAL_WEIGHT` with `fallback_used = True` whenever active strategies `< min_eligible_strategies` (`2`) or history `< min_evidence_sessions`.

