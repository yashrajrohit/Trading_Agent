# PS-12 Executive Overview Dashboard

**Route**: `/` (`Executive Overview` tab) | **API**: `GET /api/dashboard/overview`

## Displayed Blocks
1. **Top Safety Banner & Warnings**: Permanently indicates `RESEARCH_ONLY` (`NO EXECUTION`) and surfaces dynamic research honesty warnings (e.g. PS-11 `INSUFFICIENT_EVIDENCE` rationale, non-survivorship-free historical NIFTY 50 coverage, and unavailable L1/L2 microstructure).
2. **8 KPI Cards**:
   - **NIFTY 50 Index (`^NSEI`)**: Live local close (`25,030.35` as of `2026-11-06`), regime (`BULLISH`), and constituent count (`50/50 active`).
   - **Strategies (PS-07 / PS-11)**: Registered strategy count vs promoted count (`0` promoted).
   - **Latest Backtest**: Net return (`-8.72%`), strategy label, and date span cleanly marked `NEGATIVE`.
   - **Paper Account (`SIGNAL_ONLY`)**: Equity (`₹1,000,000.00`), account name (`paper_nifty50_default`), and `0` orders.
   - **PS-09 Latest Allocation**: Latest offline allocation run invested capital (`₹941,897.10`) and optimizer.
   - **PS-10 Avg One-Way Cost**: Mean estimated TCA cost (`16.13 bps`) and order sample size (`500 orders analyzed`).
   - **PS-11 Adaptive Verdict**: Displays `INSUFFICIENT_EVIDENCE` and Adaptive vs Equal Weight net comparison dynamically.
   - **System Health**: Software health (`DEGRADED`/`RESEARCH_ONLY`), DB connection latency, and market data freshness.
3. **Simulated Net Equity Chart**: Recharts curve sourced from persisted `BacktestSnapshotRecord` rows with full `ChartProvenanceBar`.
4. **PS-11 Multi-Strategy Reality Check**: Gross vs Net return, Sharpe, Max DD, Expectancy (INR), Cost Sensitivity flag, and Span.
5. **14-Subsystem Software Health Matrix**: Distinguishes software availability from research profitability.

