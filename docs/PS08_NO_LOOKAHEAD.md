# PS-08 Timestamp Precedence & No-Look-Ahead Policy

Implemented in [`TimestampNormalizer`](file:///C:/TRADING%20AGENT/backend/news_intelligence/normalization/timestamp_normalizer.py).

## 1. Separated Timestamp Semantics
Every normalized article stores distinct fields without conflating them:
- `exchdisstime_raw`, `an_dt_raw`, `rss_pubdate_raw`, `original_timezone`
- `published_at_utc` — best explicit publication timestamp (or `None` if absent)
- `ingested_at_utc` — UTC wall-clock moment retrieved by PS-08
- `first_seen_at_utc` — immutable timestamp when PS-08 first observed the record
- `available_at_utc` / `available_at_ist` — conservative decision-time availability boundary
- `updated_at_utc`, `processed_at_utc`, `event_effective_at_utc`

## 2. Conservative Precedence Rule (`available_at_utc`)
1. **`EXCHDISSTIME`**: Official NSE dissemination timestamp (`exchdisstime`, IST -> UTC) if not future-dated -> `TimestampQuality.HIGH`.
2. **`AN_DT`**: Official NSE `an_dt` when `exchdisstime` is absent -> `TimestampQuality.HIGH`.
3. **`RSS_PUBDATE_VERIFIED`**: Valid RFC2822/ISO `pubDate` with explicit timezone and source reliability $\ge 0.70$, only when $\le \text{ingested\_at} + 120\text{s}$.
4. **`CONSERVATIVE_INGESTED_AT`**: Used whenever publication time is missing, unverified/assumed timezone, or **future-dated** (`FUTURE_TIMESTAMP_ANOMALY`). Never backdated!

## 3. Revision & Replay Invariant
When an existing source item arrives modified (`upsert_article_with_revision`), PS-08 creates an append-only row in `news_article_revisions` and **preserves the original `first_seen_at_utc` and `available_at_utc`**, preventing retroactive look-ahead leaks.

