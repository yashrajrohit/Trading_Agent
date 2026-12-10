# PS-05 — Automated Test & E2E Smoke Verification Report

## 1. Automated Test Suite Results
- **Command**: `pytest tests/ -v -m "not integration"`
- **Observed Result**: `127 passed, 4 deselected in 20.87s` (0 failures, 0 errors; 4 integration-marked tests deselected per `-m "not integration"`).
- **New PS-05 Test Suites (7 test functions across 3 files)**:
  1. `tests/test_portfolio_monitoring_core.py`:
     - `test_config_validation_and_deterministic_hash` (PASSED)
     - `test_empty_portfolio_and_accounting_invariant_with_trades` (PASSED)
     - `test_stale_market_closed_and_missing_price_integrity` (PASSED)
     - `test_drawdown_concentration_risk_and_readonly_tamper_reconciliation` (PASSED)
  2. `tests/test_portfolio_monitoring_integration_and_invariants.py`:
     - `test_ps03_ps04_ps05_isolation_readonly_idempotency_and_restart` (PASSED)
  3. `tests/test_portfolio_monitoring_edge_cases.py`:
     - `test_invalid_price_determinism_escalation_and_snapshot_comparison` (PASSED)
     - `test_snapshot_persistence_failure_does_not_corrupt_ps03` (PASSED)

## 2. Invariants Verified Directly in Tests
1. **Account Isolation**: Verified separate isolated accounts (`acc_alpha`, `acc_beta`) with non-overlapping valuations, alerts, exposures, and snapshot histories.
2. **Read-Only PS-03 Proof**: Verified zero changes to all `paper_accounts`, `paper_orders`, `paper_fills`, `paper_positions`, and `paper_transactions` rows across monitoring, alert acknowledgement, and report generation cycles, plus zero auto-repair when `current_cash` was deliberately tampered.
3. **Accounting & P&L Invariant**: Verified `current_cash + total_market_value == initial_capital + realized_pnl + unrealized_pnl` within `₹0.05` across BUY + partial SELL PS-03 `MockBroker` fills.
4. **Freshness & Missing-Price Integrity**: Verified `COMPLETE_FRESH`, `PARTIALLY_STALE`, `STALE`, `MARKET_CLOSED` (suppressing false live outages outside NSE hours), and `UNAVAILABLE` with `total_equity=None` (never inventing `0.0` for missing or invalid prices).
5. **Snapshot Immutability & Alert Lifecycle**: Verified dedupe-key idempotency (`PSNAP_*` reused cleanly inside bucket), alert deduplication, escalation (`WARNING` -> `CRITICAL` resets ack), and automatic resolution (`RESOLVED`) when fresh PS-04 marks arrive.
6. **No-Look-Ahead & Determinism**: Verified future-dated snapshots do not leak into earlier `as_of` queries and frozen inputs yield identical deterministic payloads.
7. **Persistence Fault Safety**: Verified failure during PS-05 snapshot persistence leaves PS-03 ledger untouched.

## 3. E2E Read-Only Smoke Test on Live SQLite (`paper_nifty50_default`)
- **Pre-Check**: `PACC_papernif_6575AC` (`paper_nifty50_default`), `cash=1000000.0`, `realized=0.0`, `equity=1000000.0`, `pos_rows=0`, `order_rows=0`, `backtests=10`.
- **Executed CLI Tasks**: `portfolio-status`, `portfolio-reconcile`, two consecutive `portfolio-monitor` runs, `portfolio-history`, `portfolio-report --output-format markdown`.
- **Observed Outcome**:
  - `portfolio-reconcile` returned `CLEAN` (`read_only_confirmed=true`, `accounting_invariant_diff_inr=0.0`).
  - Consecutive `portfolio-monitor` runs persisted exactly **1** deduplicated snapshot (`PSNAP_E9CB83E628D0`), `5` derived `portfolio_metrics` rows, and `0` alerts (`ValuationStatus=EMPTY_PORTFOLIO`, `FeedMode=END_OF_DAY`, `Session=POST_MARKET`).
  - `portfolio-report` atomically exported all 8 artifacts under `data/portfolio_monitoring/PACC_papernif_6575AC/`.
- **Post-Check Proof**: `PACC_papernif_6575AC` (`cash=1000000.0`, `realized=0.0`, `equity=1000000.0`, `pos_rows=0`, `order_rows=0`, `backtests=10`) remained 100% unchanged.

