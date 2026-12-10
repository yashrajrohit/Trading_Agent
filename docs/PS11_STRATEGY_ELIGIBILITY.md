# PS-11 Strategy Eligibility Gates

Implemented in [`EligibilityGateConfig`](file:///C:/TRADING AGENT/backend/strategy_intelligence/config.py#L14-L22) and [`StrategyUniverseEligibilityEngine`](file:///C:/TRADING AGENT/backend/strategy_intelligence/intelligence/universe_eligibility.py).

- **States**: `ELIGIBLE_FOR_ALLOCATION_RESEARCH`, `ELIGIBLE_WITH_LIMITATIONS`, `RESEARCH_ONLY`, `INSUFFICIENT_EVIDENCE`, `REJECTED`, `INACTIVE`, `UNAVAILABLE`.
- **Configurable Gates**: `point_in_time_availability`, `active_status`, `version_consistency`, `min_oos_observations` (`>= 20` sessions), `min_research_trades` (`>= 10`), `statistical_validation`, `robustness`, `positive_net_expectancy`, `drawdown_constraint` (`<= 25%`), and `transaction_cost_viability`.
- Negative net expectancy sets `positive_allocation_blocked = True` and classifies the strategy as `RESEARCH_ONLY`. Zero-trade strategies (`mean_reversion`) classify cleanly as `INACTIVE`.

