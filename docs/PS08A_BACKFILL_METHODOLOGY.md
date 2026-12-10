# PS-08A Historical Backfill Methodology

## 1. Primary Historical Disclosure Source
- **Official Source**: `NSEAnnouncementsProvider` querying NSE India's official `corporate-announcements` API using `from_date` / `to_date` parameters and symbol resolution.
- **Financial Media Policy**: RSS feeds (`Economic Times`, `Livemint`, `Business Standard`, SEBI/RBI XML) and `yfinance.news` are rolling forward feeds only and are **never fabricated** as historical archives.

## 2. Deterministic Date-Window Chunking & Rate Limiting
- Implemented in `backend/event_risk_research/backfill/date_windows.py` (`generate_date_windows`) and `coordinator.py` (`HistoricalDisclosureBackfillCoordinator`).
- Multi-month/multi-year requests are partitioned into contiguous, non-overlapping inclusive windows (`window_days = 90` default).
- Conservative throttling: `conservative_rpm = 12` (strictly below NSE's 15 req/min limit) with `min_delay_seconds >= 0.5` and retry/circuit-breaker protection inherited from `BaseNewsProvider`.

## 3. Checkpointed Resumability & Idempotency
- On job creation, `HistoricalDisclosureBackfillCoordinator` generates `(nse_symbol, window_start, window_end)` checkpoints in `disclosure_backfill_checkpoints`.
- `stop_after_windows` (CLI `--max-windows`) stops cleanly after completing `N` pending checkpoints and marks the job `PAUSED`.
- `resume_nse_backfill(job_id)` skips all `COMPLETED` checkpoints and continues from the next `PENDING`/`FAILED` window.
- Deduplication relies on PS-08 `NewsIntelligenceRepository.upsert_article_with_revision`: identical `provider_article_id`/URL/content hash increments `duplicate_records` without creating duplicate rows (`persisted_records=0` on re-run), while modified content appends an immutable `news_article_revisions` record without altering the original `available_at_utc`.

## 4. Historical Universe & Survivorship Accounting
- `UniverseBackfillMode.CURRENT_NIFTY50_BACKFILL` vs. `UniverseBackfillMode.POINT_IN_TIME_NIFTY50` are evaluated against PS-02 `HistoricalUniverseProvider`.
- When backfill falls back to current constituents (e.g., pre-2025 spans where point-in-time constituent churn records are absent), `limitations` explicitly records non-survivorship-free status.

