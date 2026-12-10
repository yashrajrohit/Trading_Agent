# PS-05 — SQLite Database Schema Specification

All PS-05 tables are defined in `backend/database/models.py` using SQLAlchemy ORM and reference `paper_accounts.account_id` via `ForeignKey(..., ondelete="CASCADE")` to preserve strict per-account isolation. PS-03 order/fill/position ledgers are **not** duplicated here.

## 1. `portfolio_snapshots` (`PortfolioSnapshotRecord`)
Immutable point-in-time valuation, P&L, drawdown, and reconciliation snapshots.
- Key Columns:
  - `id` (Integer PK), `snapshot_id` (String(64), Unique, Indexed)
  - `dedupe_key` (String(128), Unique, Nullable, Indexed) — idempotency key for scheduled/monitoring-cycle cadence buckets (`MANUAL` leaves `NULL`)
  - `account_id` (String(64), FK -> `paper_accounts.account_id`, Indexed)
  - `snapshot_timestamp` (String(64), Indexed), `snapshot_type` (String(32): `MONITORING_CYCLE` | `MANUAL` | `SCHEDULED`)
  - Capital & P&L: `initial_capital`, `cash_balance`, `available_cash`, `reserved_cash`, `invested_cost_basis`, `market_value` (Nullable if unpriced), `total_equity` (Nullable if unpriced), `realized_pnl`, `unrealized_pnl` (Nullable), `total_pnl` (Nullable), `net_return_pct` (Nullable)
  - Quality & Reconciliation: `open_positions_count`, `valuation_status`, `stale_positions_count`, `missing_positions_count`, `feed_data_mode`, `reconciliation_status`
  - Drawdown & Audit: `running_peak_equity`, `drawdown_inr`, `drawdown_pct`, `config_hash`, `snapshot_json` (full immutable metadata JSON), `created_at`
- Composite Index: `idx_pm_snap_acc_ts (account_id, snapshot_timestamp)`

## 2. `portfolio_alerts` (`PortfolioAlertRecord`)
Stateful deduplicated alert lifecycle table (`ACTIVE`, `ACKNOWLEDGED`, `RESOLVED`).
- Key Columns:
  - `id` (Integer PK), `alert_id` (String(64), Unique, Indexed)
  - `account_id` (String(64), FK -> `paper_accounts.account_id`, Indexed)
  - `category` (`PNL`, `EXPOSURE`, `DRAWDOWN`, `RISK`, `DATA`, `RECONCILIATION`, `SYSTEM`), `alert_type`, `severity` (`INFO`, `WARNING`, `CRITICAL`), `status`
  - `deduplication_key` (String(128), Indexed), `symbol` (Nullable)
  - `metric_name`, `metric_value`, `threshold_value`, `message`, `details_json`
  - Lifecycle: `first_triggered_at`, `last_seen_at`, `cooldown_until`, `acknowledged_at`, `acknowledged_by`, `resolved_at`, `occurrence_count`
- Composite Index: `idx_pm_alert_acc_status_key (account_id, status, deduplication_key)`

## 3. `portfolio_metrics` (`PortfolioMetricRecord`)
Derived time-series metric observations recorded cleanly upon snapshot creation.
- Key Columns: `id` (PK), `metric_id` (Unique), `account_id` (FK -> `paper_accounts.account_id`), `snapshot_id` (Indexed), `metric_date`, `metric_timestamp`, `metric_category`, `metric_name`, `metric_value` (Nullable), `metric_unit`, `metadata_json`.
- Composite Index: `idx_pm_metric_acc_name_ts (account_id, metric_name, metric_timestamp)`

