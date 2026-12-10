# PS-11 Strategy Performance Intelligence

Implemented in [`StrategyPerformanceAnalyzer`](file:///C:/TRADING AGENT/backend/strategy_intelligence/performance/performance_analyzer.py). Reuses PS-02 `BacktestSnapshotRecord` / `BacktestTradeRecord` and `BacktestService(save=False)` equity curves to compute gross/net return, CAGR, Sharpe, Sortino, max drawdown, Calmar, profit factor, expectancy, win rate, average win/loss, turnover, monthly trade frequency, exposure, annualized volatility, OOS split, persistence score, rolling trading-session windows (`20`, `60`, `120`, `252` sessions strictly), and `1x / 1.5x / 2x` cost drag sensitivity.

