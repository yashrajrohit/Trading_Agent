# PS-08A No-Look-Ahead Verification Architecture

## Fundamental Non-Negotiable Invariant
Every PS-08A strategy policy evaluation and dataset query enforces:
```text
event.available_at_utc <= decision_timestamp_utc
```
And PS-02 `BacktestEngine` evaluates strategies post-close on `cur_date` (`16:00 IST` = `10:30 UTC`), submitting approved entry orders for next-session fill (`nxt_date`). Future disclosures, future edits/revisions, unverified timestamps, and ambiguous entity headlines cannot leak into earlier decisions.

## Verified Leakage Scenarios (`tests/test_event_risk_studies_and_no_lookahead.py`)
1. **Scenario A (14:00 IST vs 16:00 IST Intraday)**: A disclosure arriving at `16:00 IST` (`10:30 UTC`) is invisible to a `14:00 IST` (`08:30 UTC`) check and returns `ALLOW`.
2. **Scenario B (Next-Session Availability)**: The `2026-07-15 16:00 IST` announcement becomes visible on `2026-07-16 16:00 IST` and returns `RESTRICT`.
3. **Scenario C (Revision Preservation)**: Re-ingesting a modified headline 3 days later (`2026-07-18`) appends to `news_article_revisions` while preserving the original earliest `available_at_utc` (`2026-07-15T10:30:00+00:00`).
4. **Scenario D (Common-Word Entity Ambiguity)**: Lowercase headlines such as `"Tech titan quarterly results delayed"` never falsely map to `TITAN.NS`.
5. **Scenario E (Missing Publication Timestamp)**: Items without verifiable exchange/RSS timestamps downgrade to `CONSERVATIVE_INGESTED_AT` (`TimestampQuality.MISSING`) and are excluded by `HIGH/MEDIUM` timestamp quality gates.
6. **Scenario F (No Future Event-Study Leakage)**: Event study horizons strictly anchor `t=0` to the prior close before the first eligible session (`available_at_utc`), verified against a `+8%` single-day abnormal jump.
7. **Scenario G (Historical Survivorship Honesty)**: Pre-2025 `CURRENT_NIFTY50_BACKFILL` audits set `is_survivorship_bias_free = False` and carry `CURRENT_UNIVERSE_SURVIVORSHIP_BIAS`.
8. **Scenario H (Missing Event Data Behavior)**: Configurable per-policy behavior (`ALLOW_WITH_WARNING` default vs explicit `RESTRICT`).

