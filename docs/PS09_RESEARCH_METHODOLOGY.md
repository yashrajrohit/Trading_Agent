# PS-09 Portfolio Research Methodology (`backend/portfolio_construction/research/portfolio_research_service.py`)

## 1. Fair Benchmark Design
All six allocators (`Equal Weight`, `Volatility Adjusted`, `Risk Parity`, `Mean Variance`, `Maximum Diversification`, and `Constrained Risk Budgeting`) execute on the **identical**:
- NSE trading calendar (`HistoricalCalendar.build_trading_dates`)
- Point-in-time candidate pool & rankings strictly sliced `<= rebalance_date`
- Initial capital (`₹10,00,000`), rebalance cadence (`20` sessions default), next-session open execution prices, `TransactionCostModel`, `SlippageModel`, and hard constraints.

## 2. Metrics Reported
Computes Total Return %, CAGR %, Annualized Volatility %, Sharpe Ratio (Rf=6%), Sortino Ratio, Max Drawdown %, Calmar Ratio, Win Rate %, Profit Factor, Mean Turnover %, Average Cash %, Average Holdings, Max Industry/Sector Concentration %, Mean Diversification Ratio, Transaction Costs, Slippage Estimate, Exposure-Adjusted Return %, and Excess Return vs Equal Weight Baseline.

