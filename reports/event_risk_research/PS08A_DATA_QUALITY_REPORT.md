# PS-08A Historical Data Quality & Eligibility Report
- Audit ID: `DQA_97EE2E6A87` | Universe Mode: `CURRENT_NIFTY50_BACKFILL`
- Period: `2026-04-01`..`2026-08-31` | Status: **`ELIGIBLE_WITH_LIMITATIONS`**
- Survivorship-Bias-Free: `False`
- Events Audited: `435` | Eligible: `435`
- Unresolved Entities: `0` | Ambiguous: `0`
- High/Medium Timestamps: `435` | Unverified: `0`
- Missing Stock OHLCV: `0` | Missing Benchmark: `0`
- Session Alignment Counts: `{'POST_MARKET': 231, 'DURING_MARKET': 142, 'NON_TRADING_DAY': 55, 'PRE_MARKET': 7}`

## Blocking Reasons
- None

## Limitations
- CURRENT_UNIVERSE_SURVIVORSHIP_BIAS: Historical index membership falls back to current constituents.
- DAILY_BAR_INTRADAY_UNCERTAINTY: Some announcements occurred during 09:15-15:30 IST; daily OHLCV cannot resolve intraday timing.