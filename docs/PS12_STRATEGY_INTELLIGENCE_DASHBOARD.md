# PS-12 Strategy Intelligence & Adaptive Allocation View (PS-11)

**Route**: `Strategy Intelligence` | **API**: `GET /api/dashboard/strategy-intelligence`

Visualizes the latest `FULL_STRATEGY_INTELLIGENCE` experiment (`StrategyIntelligenceExperimentRecord`), falling back to individual component snapshots when absent. Displays:
- Overall conclusion badge (`INSUFFICIENT_EVIDENCE` shown unmasked).
- `conclusion_rationale` banner (honestly reporting net losses of both Combined Adaptive `-4.84%` and Equal Weight `-5.07%`).
- Allocation Method Horse-Race table (`ALLOC_A_EQUAL_WEIGHT` through `ALLOC_I_COMBINED_ADAPTIVE`) with net returns, diff vs equal weight, Sharpe, Max DD, Diversification Ratio, and Effective Number of Strategies.
- Strategy Composite Health Ranking & Cost Sensitivity indicators.

