# PS-11 Execution Cost & Liquidity Integration

[`StrategyIntelligenceValidationRunner.evaluate_cost_aware_allocation`](file:///C:/TRADING AGENT/backend/strategy_intelligence/research/validation_runner.py) integrates PS-10's `NSE_CASH_DELIVERY_2025_EST` cost schedule (`TransactionCostModel`), `SlippageModel`, and `LiquidityAnalyzer` to compare gross allocation vs. 1x statutory net, 20 bps slippage net, capacity-constrained, and liquidity-aware allocations directly against `ALLOC_A_EQUAL_WEIGHT`.

