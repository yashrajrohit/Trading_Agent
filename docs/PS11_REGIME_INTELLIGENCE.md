# PS-11 Market Regime Intelligence

Implemented in [`StrategyRegimeAnalyzer`](file:///C:/TRADING AGENT/backend/strategy_intelligence/intelligence/ranking_correlation.py). Reuses PS-02 [`MarketRegimeDetector`](file:///C:/TRADING AGENT/backend/watchlist/market_regime.py#L24-L100) point-in-time on `^NSEI` (`<= as_of_date`) alongside `BacktestResult.regime_breakdowns` across `BULLISH`, `BEARISH`, `SIDEWAYS`, `MIXED`, `HIGH_VOLATILITY`, and `UNKNOWN`, outputting `regime_conditioned_eligibility` and transition-lag warnings.

