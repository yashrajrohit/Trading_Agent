# PS-08A Database Schema (`backend/database/models.py`)

PS-08A adds **8 relational SQLite/SQLAlchemy tables** in `data/market_data.db` initialized cleanly via `init_db()`, while directly reusing PS-02 (`stocks`, `index_membership`), PS-07 (`research_*`), and PS-08 (`news_*`, `financial_events`, `event_*`) tables.

## Tables Added

1. **`disclosure_backfill_jobs`** (`DisclosureBackfillJobRecord`)
   - `job_id` (unique), `source_id`, `universe_mode` (`CURRENT_NIFTY50_BACKFILL`, `POINT_IN_TIME_NIFTY50`)
   - `start_date`, `end_date`, `status` (`PENDING`, `RUNNING`, `PAUSED`, `COMPLETED`, `PARTIAL`, `FAILED`)
   - `total_symbols`, `completed_symbols`, `total_windows`, `successful_windows`, `failed_windows`
   - `fetched_records`, `persisted_records`, `duplicate_records`, `revised_records`, `events_processed`
   - `config_hash`, `started_at_utc`, `completed_at_utc`, `job_json`

2. **`disclosure_backfill_checkpoints`** (`DisclosureBackfillCheckpointRecord`)
   - `checkpoint_id` (unique), `job_id` (FK `disclosure_backfill_jobs.job_id ON DELETE CASCADE`), `nse_symbol`
   - `window_index`, `window_start`, `window_end`, `status` (`PENDING`, `COMPLETED`, `FAILED`, `SKIPPED`)
   - `fetched_count`, `persisted_count`, `duplicate_count`, `revised_count`, `error_message`, `updated_at_utc`
   - Unique constraint: `uq_bf_job_sym_win (job_id, nse_symbol, window_start, window_end)`

3. **`historical_disclosure_quality_audits`** (`HistoricalDisclosureQualityAuditRecord`)
   - `audit_id` (unique), `universe_mode`, `start_date`, `end_date`, `eligibility_status`, `is_survivorship_bias_free`
   - `total_events_audited`, `eligible_events_count`, `created_at_utc`, `audit_json`

4. **`event_study_experiments`** (`EventStudyExperimentRecord`)
   - `study_id` (unique), `dataset_id`, `dataset_hash`, `benchmark` (`^NSEI`), `eligibility_status`
   - `total_events_analyzed`, `created_at_utc`, `study_json`

5. **`event_risk_policies`** (`EventRiskPolicyRecord`)
   - `policy_id` (unique), `policy_name`, `policy_type`, `policy_version`, `config_hash`, `policy_json`, `created_at_utc`

6. **`event_aware_strategy_experiments`** (`EventAwareStrategyExperimentRecord`)
   - `experiment_id` (unique), `strategy_id`, `strategy_version_id`, `policy_id` (FK `event_risk_policies.policy_id`)
   - `dataset_id`, `dataset_hash`, `experiment_mode` (`SINGLE_COMPARISON`, `WALK_FORWARD`, `HOLDOUT`)
   - `start_date`, `end_date`, `acceptance_status` (`RESEARCH_VALIDATED`, `ELIGIBLE_WITH_LIMITATIONS`, `INSUFFICIENT_EVIDENCE`, `REJECTED_NEGATIVE_IMPACT`)
   - `config_hash`, `created_at_utc`, `result_json`

7. **`event_decision_audits`** (`EventDecisionAuditRecord`)
   - `audit_row_id` (unique), `experiment_id` (FK `event_aware_strategy_experiments.experiment_id ON DELETE CASCADE`)
   - `symbol`, `decision_date`, `decision_timestamp_utc`, `policy_id`, `decision` (`ALLOW`, `ALLOW_WITH_WARNING`, `RESTRICT`)
   - `reason`, `matched_event_ids_json`

8. **`forward_disclosure_collection_runs`** (`ForwardDisclosureCollectionRunRecord`)
   - `collection_id` (unique), `trigger_mode` (`MANUAL`, `SCHEDULED`), `status` (`COMPLETED`, `PARTIAL`, `FAILED`)
   - `total_sources_polled`, `healthy_sources`, `stale_or_failed_sources`, `new_articles`, `revised_articles`, `new_events`
   - `started_at_utc`, `completed_at_utc`, `summary_json`

