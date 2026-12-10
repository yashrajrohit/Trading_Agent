# PS-11 Known Limitations & Non-Goals

1. **Non-Survivorship-Free Constituents**: NIFTY 50 constituent history reflects current constituents (`49` active liquid symbols + `TMPV.NS` inactive/insufficient data); `is_survivorship_bias_free = False` on all experiments.
2. **Negative Baseline Strategy Expectancy & Inactive Sleeves**: Over `2026-01-01..2026-10-30`, active PS-02 strategies exhibit negative net returns after statutory/slippage costs, while `mean_reversion` produces `0` trades (`INACTIVE`) due to `StrategyConfig.regime_matrix`. Adaptive allocation across negative-expectancy building blocks cannot manufacture positive alpha.
3. **Asymmetric PS-07 Validation Depth**: Stored PS-07 validation/robustness records exist mainly for `trend_following`, whereas `momentum` and `pullback` have missing PS-07 statistical/robustness records in SQLite (`missing_evidence` explicitly surfaced).
4. **Zero Live Paper History**: PS-03 `paper_nifty50_default` runs in `SIGNAL_ONLY` mode (`0` fills), so PS-11 evaluates EOD backtest simulations rather than live exchange execution.
5. **Research-Only Mandate**: No automatic strategy promotion, live/paper execution, or production signal suppression exists anywhere in PS-11.

