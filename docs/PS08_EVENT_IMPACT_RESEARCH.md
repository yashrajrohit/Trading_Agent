# PS-08 Event Impact & Abnormal Return Research

Implemented in [`EventImpactResearchService`](file:///C:/TRADING%20AGENT/backend/news_intelligence/impact_analysis/event_impact_service.py).

## 1. Reuse & Non-Duplication
- Reads stored local daily OHLCV and benchmark (`^NSEI`) strictly via PS-02 [`MarketDataService`](file:///C:/TRADING%20AGENT/backend/data_engine/data_service.py).
- Never fabricates intraday reaction returns from daily bars.

## 2. Session Alignment Boundary (`15:30 IST`)
- Let $t_{\text{avail}}$ be `available_at_utc` converted to `Asia/Kolkata`:
  - If $t_{\text{avail}}.\text{time} \ge 15{:}30\ \text{IST}$, the announcement arrived at/after market close -> anchor closing session is `t <= event_date`, so Window `+1D` measures reaction across the next session close.
  - If $t_{\text{avail}}.\text{time} < 15{:}30\ \text{IST}$, the announcement arrived pre-open or intraday -> anchor close is strictly `< event_date`, preserving day-of reaction without look-ahead leak.

## 3. Metrics & Causality Disclaimer
- Computes `raw_return_pct`, `benchmark_return_pct` (`^NSEI`), `abnormal_return_pct = raw - benchmark`, `volume_change_ratio` (vs trailing 20-day median volume), `post_event_drawdown_pct`, and reaction type (`IMMEDIATE_REACTION`, `DELAYED_REACTION`, `POST_EVENT_DRIFT`, `REVERSAL`, `NO_MEASURABLE_REACTION`).
- Counts `overlapping_events_count` explicitly and appends a mandatory note: post-event abnormal return measures empirical co-movement only, **not** proven causality.

