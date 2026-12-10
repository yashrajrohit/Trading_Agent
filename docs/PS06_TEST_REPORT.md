# PS-06 — Automated Test & E2E Smoke Verification Report

## 1. Automated Test Suite Results
- **Command**: `pytest tests/ -v -m "not integration"`
- **Scope**: 132 offline unit, integration, edge-case, financial-invariant, and regression tests (4 integration-marked tests deselected per `-m "not integration"`).
- **PS-06 New Tests (5 test suites across 3 files)**:
  1. [test_trade_journal_discovery_and_execution.py](file:///c:/TRADING%20AGENT/tests/test_trade_journal_discovery_and_execution.py):
     - `test_discovery_episodes_multi_entry_partial_exit_reentry_and_terminal_orders`
     - `test_execution_slippage_non_lookahead_and_stale_reference_rejection`
  2. [test_trade_journal_pnl_analytics_and_invariants.py](file:///c:/TRADING%20AGENT/tests/test_trade_journal_pnl_analytics_and_invariants.py):
     - `test_pnl_r_multiple_strategy_isolation_annotations_and_readonly_recon`
  3. [test_trade_journal_edge_cases.py](file:///c:/TRADING%20AGENT/tests/test_trade_journal_edge_cases.py):
     - `test_interleaved_scaling_partial_fills_and_restart_recovery`
     - `test_orphan_sell_requires_review_and_stale_reference_handling`

## 2. Invariants Verified
- **Trade Episode Identity & Non-Merging**: Multi-entry + partial exit + final close (`CLOSED`) followed by fresh re-entry on `RELIANCE.NS` produces two separate episode `trade_id`s; cancelled unfilled `TCS.NS` order stays distinct (`CANCELLED`).
- **Interleaved Scaling & Partial Fills Parity**: Multi-fill entry (`50+30`), partial exit (`30`), interleaved add-on (`20`), and multi-fill close (`50+20`) reconciles `net_realized_pnl` against PS-03 `PaperAccount.realized_pnl` (`CLEAN`, diff `<= ₹0.10`).
- **Read-Only Ledger Proof & Tamper Detection**: Zero changes across `paper_accounts`, `paper_orders`, `paper_fills`, `paper_positions`, and `paper_transactions` during sync, annotation, reconciliation, and reporting; deliberate `realized_pnl` tamper raises `MISMATCH` (`read_only_confirmed=True`) without auto-repair.
- **No-Look-Ahead Slippage & Missing Metadata**: Future PS-04 quotes ignored (`Q_PRE` matched instead of `Q_FUTURE`); stale marks yield `reference_valid=False`, `slippage_bps=None`; missing strategy remains `None` / `PARTIAL` or `MISSING`; zero-loss profit factor stays `None` (`UNDEFINED_ZERO_LOSSES`).
- **Account Isolation & Append-Only Annotations**: Cross-account queries and cross-account annotations rejected cleanly.

## 3. Section 29 E2E Smoke Test (`paper_nifty50_default` / `PACC_papernif_6575AC`)
- **Pre-Check & Post-Check Parity**: `cash=1000000.0`, `realized=0.0`, `equity=1000000.0`, `orders=0`, `fills=0`, `pos=0`, `signals=10`, `backtests=10` (zero mutations to PS-03 or PS-02).
- **Repeated Sync Idempotency**: Both `trade-journal-sync` calls reported `trades_discovered=0`, `executed_trades_count=0`, `completed_trades_count=0`, `signal_only_candidates_count=10`, `reconciliation_status=CLEAN`, and `events_ingested_new=0`.
- **Report Exports**: Exported all 9 report files under `reports/trade_journal/PACC_papernif_6575AC/`.

