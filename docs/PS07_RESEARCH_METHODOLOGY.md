# PS-07 Research Methodology & Guardrails

## 1. Experiment Reproducibility Protocol
Every experiment binds together six cryptographic hashes (`SHA-256[:16]`):
1. `strategy_config_hash` — normalized `StrategyConfig` parameters.
2. `execution_config_hash` — slippage, transaction costs, and candle ambiguity policy.
3. `risk_config_hash` — `RiskConfig` risk-profile limits.
4. `universe_definition_hash` — sorted symbol membership and `universe_id`.
5. `data_manifest_hash` — dataset date range, symbol count, bar counts, benchmark presence, and checksums.
6. `experiment_config_hash` — master tuple binding `experiment_type`, `strategy_version_id`, dates, seed, and execution config.

## 2. Data Eligibility & Survivorship Honesty
- Prior to execution, `ResearchDataValidator` checks local stored market bars (`MarketDataService` — zero silent external API fetches during research).
- Datasets with < 20% constituent coverage, empty benchmark bars, or < 50 trading sessions are blocked as `DataEligibilityStatus.INELIGIBLE`.
- Using current NIFTY 50 constituents over historical dates lacking archived historical membership automatically records `is_survivorship_bias_free = False` and status `ELIGIBLE_WITH_LIMITATIONS` so survivorship uplift is never mistaken for alpha.

## 3. Parameter Search & Objective Function
- Search spaces (`backend/strategy_research/optimization/search_space.py`) enforce hard parameter bounds (`validate_candidate_params`) and deterministic RNG seeding (`deterministic_rng(seed)`).
- Composite candidate selection score penalizes drawdown and low trade counts:
  - Candidates with trades `< min_trades_for_selection` receive `-1e6`.
  - Valid candidates optimize `net_pnl - drawdown_penalty_weight * max_drawdown_inr`.
- Validation runs select the winning parameter set **strictly on validation dates**, never peeking at `TEST` dates. Rejected candidates are stored in `research_candidates` (`REJECTED`) to preserve the true multiple-testing footprint ($M$).

## 4. Robustness & Cost Stress
`StrategyRobustnessService` checks three dimensions before classifying a configuration:
1. **Parameter Neighborhood**: Tests small local perturbations around numeric parameters; positive-to-negative edge flips mark `PARAMETER_FRAGILE`.
2. **Transaction Cost / Slippage Sweep**: Evaluates slippage levels (default `[0.0, 5.0, 10.0, 20.0, 35.0]` bps); sign collapse at realistic friction triggers `COST_FRAGILE`.
3. **Execution Assumption Sensitivity**: Compares optimistic vs. pessimistic intraday candle ambiguity resolution (`BacktestConfig.execution_config.ambiguity_policy`).
4. **Market Regime Attribution**: Uses PS-02 `WatchlistMarketRegimeDetector` on `^NSEI` benchmark data (`TRENDING_UP`, `RANGE_BOUND`, `HIGH_VOLATILITY`, `TRENDING_DOWN`) to expose single-regime dependency (`REGIME_FRAGILE`).

