# PS-08A Incremental Forward Disclosure Collection (`backend/event_risk_research/forward_collection/collector.py`)

## 1. Objective
Continuously keep the PS-08 financial event store current going forward across NSE official disclosures, NSE/SEBI/RBI XML feeds, approved Indian financial RSS feeds (headline/excerpt/metadata only), and supplemental `yfinance.news` without duplicating ingestion adapters or enabling stale sources.

## 2. Concurrency & Scheduling Architecture
- **Re-entrancy Protection**: `ForwardDisclosureCollector` guards `collect_once()` with a non-blocking `threading.Lock` (`_lock.acquire(blocking=False)`), raising a clean error if a prior run is still executing.
- **APScheduler Integration (`start_background_schedule`)**: Follows `MarketDataScheduler` conventions in `Asia/Kolkata`:
  - Daily post-market cron job (`mon-fri` at `16:45 IST` default via `daily_cron_hour_ist` / `daily_cron_minute_ist`).
  - Periodic polling job every `poll_interval_minutes = 60` (bounded `>= 15` minutes).
  - Never auto-started on CLI import; must be explicitly invoked when running daemonized collection.

## 3. Source Health, Stale Detection & Resilience
Each run writes an immutable `ForwardDisclosureCollectionRunRecord` logging:
- `total_sources_polled`, `healthy_sources`, `stale_or_failed_sources`
- `new_articles`, `revised_articles`, `new_events`
- Per-source JSON telemetry including fetch/persist/duplicate/revision counts and stale check (`stale_hours_threshold = 48h`).
- Run outcome classifies cleanly as `COMPLETED` (all healthy), `PARTIAL` (some sources failed/stale, healthy sources still ingested), or `FAILED` (all sources failed, e.g., offline network).

