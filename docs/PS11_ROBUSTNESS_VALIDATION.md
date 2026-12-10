# PS-11 Robustness & PS-08A Event-Risk Validation

[`StrategyIntelligenceValidationRunner.run_robustness_and_event_validation`](file:///C:/TRADING AGENT/backend/strategy_intelligence/research/validation_runner.py) stresses `ALLOC_I_COMBINED_ADAPTIVE` against `ALLOC_A_EQUAL_WEIGHT` across cost multipliers (`1.5x`, `2.0x`), `30 bps` slippage, `40%` turnover penalty, tight liquidity cap, universe strategy removal, seeded weight perturbations (`seed=42`), 10-session regime classification lag, and PS-08A point-in-time disclosure filtering (`available_at_utc <= decision_timestamp_utc`).

