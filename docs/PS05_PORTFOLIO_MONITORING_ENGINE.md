# PS-05 — Portfolio Monitoring Engine

## 1. Overview
PS-05 (`backend/portfolio_monitoring/`) is the read-only operational observability, valuation, exposure, risk-utilization, drawdown, immutable snapshotting, alerting, and reconciliation reporting layer for the PS-02 / PS-03 / PS-04 NSE NIFTY 50 paper-trading platform.

## 2. Non-Negotiable Architectural Boundaries
1. **PS-03 Remains Accounting Authority**:
   - PS-05 reads `PaperAccount`, `PaperPosition`, `PaperOrder`, `PaperFill`, and `PaperTransaction` through `PortfolioStateService` (`PaperTradingStorage`) strictly in read-only mode.
   - PS-05 never alters cash balances, open positions, orders, fills, realized P&L ledgers, or backtest records.
2. **PS-04 Remains Market-Data Authority**:
   - Market marks, data mode (`REALTIME`, `DELAYED`, `END_OF_DAY`, `HISTORICAL`, `UNKNOWN`), and quality/freshness status are consumed from PS-04 (`ForwardDataRecorder` / `MarketFeedService`).
   - Outside NSE regular session hours, valid session-closing marks are classified as `MARKET_CLOSED` / `MARKET_CLOSED_MARK` rather than raising false live-feed outages, while multi-session stale or missing prices are surfaced transparently as `STALE`, `PARTIALLY_STALE`, or `UNAVAILABLE` (with `total_equity = None`, never fabricated `0.0`).
3. **Reconciliation Is Strictly Read-Only**:
   - `ReconciliationMonitor` executes PS-03 `AccountReconciler.reconcile(...)` in memory alongside balance-sheet invariant and position cost-basis checks. Discrepancies are persisted as `CRITICAL` reconciliation alerts with full JSON evidence; PS-05 never auto-repairs ledger mismatches.

## 3. CLI Usage (`main.py` & `scripts/run_portfolio_monitor.py`)
All 11 tasks target `--account <id_or_name>` (defaulting to `paper_nifty50_default`):
- `python main.py --task portfolio-status`
- `python main.py --task portfolio-positions`
- `python main.py --task portfolio-exposure`
- `python main.py --task portfolio-risk --risk-profile BALANCED`
- `python main.py --task portfolio-drawdown`
- `python main.py --task portfolio-snapshot`
- `python main.py --task portfolio-history --top 20`
- `python main.py --task portfolio-alerts [--ack-alert ALT_...] [--resolve-alert ALT_...]`
- `python main.py --task portfolio-reconcile`
- `python main.py --task portfolio-report --output-format markdown [--snapshot]`
- `python main.py --task portfolio-monitor [--live-feed]`

Standalone script:
- `python scripts/run_portfolio_monitor.py --account paper_nifty50_default --export`

