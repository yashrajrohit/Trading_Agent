# PS-09 Signal Ranking Engine (`backend/portfolio_construction/ranking/signal_ranker.py`)

## 1. Feature Decomposition & Versioning
Ranking weights are versioned (`ps09_rank_v1.0` default):
- `strategy_quality_weight = 0.20` (out-of-sample Sharpe / expectancy when present)
- `risk_adjusted_signal_weight = 0.25` (cross-sectionally min-max scaled `signal_strength * (0.6 + 0.4 * confidence)`)
- `liquidity_weight = 0.15` (20-day ADV value INR)
- `regime_compatibility_weight = 0.15` (strategy alignment vs point-in-time `market_regime`)
- `data_quality_weight = 0.15`
- `momentum_weight = 0.10` (trailing 20-session price change strictly `<= decision_date`)
- **Penalties**: `event_risk_penalty_max = 15.0` and `concentration_penalty_max = 10.0` (2.0 pts per redundant industry peer).

## 2. Missing-Value & Anti-Bias Guarantees
- Missing features (`None`) contribute **0.0** and are logged explicitly in `missing_inputs` rather than imputed upward.
- Ranking is purely cross-sectional and point-in-time; out-of-sample predictive utility is tested empirically rather than assumed.

