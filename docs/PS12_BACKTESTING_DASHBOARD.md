# PS-12 Historical Backtesting Archive View

**Route**: `Backtests Archive` | **APIs**: `GET /api/dashboard/backtests`, `GET /api/dashboard/backtests/{backtest_id}`

- **Run Archive**: Lists persisted `BacktestRunRecord` rows (strategy filter supported) displaying initial capital, final equity, total return (with honest crimson coloring for negative returns), Sharpe ratio, maximum drawdown, total trades, and status.
- **Interactive Run Detail**: Clicking any row fetches persisted `BacktestSnapshotRecord` equity & drawdown curves plus up to 200 `BacktestTradeRecord` fills showing **Gross PnL**, itemized **Transaction Cost**, **Net PnL**, and exit reasons.
- **Mandatory Bias Disclosures**: Always surfaces non-survivorship-free universe caveats and simulated EOD delivery assumptions from `config_json`/`warnings_json`.

