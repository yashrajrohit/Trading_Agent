# PS-06 — SQLite Database Schema Specification

All 4 PS-06 tables reside in [models.py](file:///c:/TRADING%20AGENT/backend/database/models.py) with `ForeignKey("paper_accounts.account_id", ondelete="CASCADE")` enforcing strict account isolation without duplicating authoritative PS-03 ledger tables.

## 1. `trade_journal_entries` (`TradeJournalRecord`)
Master projection per discovered trade episode:
- Identity & Status: `trade_id` (unique, indexed), `account_id` (FK, indexed), `symbol`, `direction`, `trade_status`, `is_executed`, `has_open_position`, `reconciliation_status`
- Lineage: `strategy_id`, `strategy_name`, `strategy_version`, `signal_id`, `trade_plan_id`, `risk_approval_id`, `position_id`, `market_regime`, `sector`, `attribution_status`, `data_quality_status`
- Plan Snapshot: `planned_entry`, `planned_stop`, `planned_target`, `planned_quantity`, `planned_max_risk`, `planned_reward`, `planned_rr_ratio`
- Execution & Quantities: `actual_average_entry`, `actual_average_exit`, `total_entered_quantity`, `closed_quantity`, `remaining_quantity`, `orders_count`, `fills_count`, `entry_timestamp`, `exit_timestamp`, `holding_duration_seconds`
- P&L & Risk: `gross_realized_pnl`, `net_realized_pnl`, `unrealized_pnl`, `entry_costs`, `exit_costs`, `total_costs`, `total_slippage_cost`, `avg_entry_slippage_bps`, `avg_exit_slippage_bps`, `realized_r_multiple`, `quality_classification`
- Composite Indexes: `idx_tj_acc_sym_status (account_id, symbol, trade_status)`, `idx_tj_acc_strat_entry (account_id, strategy_id, entry_timestamp)`

## 2. `trade_lifecycle_events` (`TradeLifecycleEventRecord`)
Append-only source-traceable event stream:
- Columns: `event_id` (unique), `dedupe_key` (unique — guarantees idempotent sync), `trade_id`, `account_id` (FK), `event_type`, `event_timestamp`, `recorded_timestamp`, `source_system`, `source_record_id`, `symbol`, `quantity`, `price`, `status`, `metadata_json`
- Composite Index: `idx_tj_evt_acc_trade_ts (account_id, trade_id, event_timestamp)`

## 3. `trade_annotations` (`TradeAnnotationRecord`)
Append-only revisioned manual journal notes:
- Columns: `annotation_id` (unique), `trade_id`, `account_id` (FK), `revision`, `trade_thesis`, `entry_rationale`, `exit_rationale`, `lessons_learned`, `review_notes`, `tags_json`, `author`, `created_at`
- Composite Index: `idx_tj_ann_acc_trade_rev (account_id, trade_id, revision)`

## 4. `trade_analytics_snapshots` (`TradeAnalyticsRecord`)
Audit snapshots of completed-trade & sync analytics runs (`analytics_id`, `account_id`, `scope`, `config_hash`, `computed_at`, `analytics_json`).

