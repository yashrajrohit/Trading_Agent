# PS-11 Chronological Walk-Forward & Holdout Validation

[`StrategyIntelligenceValidationRunner.run_walk_forward_and_holdout`](file:///C:/TRADING AGENT/backend/strategy_intelligence/research/validation_runner.py) reuses PS-07 `WalkForwardResearchService.build_folds` (`window_mode="ROLLING"`), isolates trailing `holdout_months` strictly untouched until final single-pass evaluation (`is_holdout=True`), computes seeded bootstrap 95% confidence intervals (`BootstrapComparisonStats`), flags multiple-testing selection risk, and classifies outcomes transparently (`EQUAL_WEIGHT_SUPERIOR`, `COSTS_ELIMINATE_ADVANTAGE`, `ADAPTIVE_TOO_UNSTABLE`, `INSUFFICIENT_EVIDENCE`, or `ADAPTIVE_SUPERIOR`).

