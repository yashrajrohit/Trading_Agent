# PS-11 Strategy Ranking & Scoring Methodology

Implemented in [`StrategyRankingEngine`](file:///C:/TRADING AGENT/backend/strategy_intelligence/intelligence/ranking_correlation.py). Uses versioned weights [`StrategyScoringWeights`](file:///C:/TRADING AGENT/backend/strategy_intelligence/config.py#L25-L35) (`ps11_score_v1.0`):

- `oos_performance` (`0.20`)
- `execution_cost_viability` (`0.15`)
- `statistical_confidence` (`0.12`)
- `robustness` (`0.12`)
- `walk_forward_consistency` (`0.12`)
- `risk_stability` (`0.12`)
- `diversification_benefit` (`0.08`)
- `capacity` (`0.05`)
- `data_quality` (`0.04`)

Missing PS-07 validations or missing correlations contribute `0.0` weighted points without rescaling denominators upward (`is_missing = True`, explicit `missing_data_warnings`). Rankings carry an explicit disclaimer that scores are research diagnostics and **never** represent probabilities of future profitability.

