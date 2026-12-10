# PS-08A Event Study Methodology

## 1. Benchmark-Adjusted Return Convention
- **Benchmark**: `^NSEI` (NIFTY 50 price index, consistent with PS-02 `BacktestEngine`).
- **Return Type**: Simple price returns (`SIMPLE: AR_i,t = R_i,t - R_m,t`) computed over daily OHLCV closes from PS-02 `MarketDataService`.
- **Horizons Evaluated**: `0D` (first eligible reaction close vs prior close), `1D`, `2D`, `3D`, `5D`, `10D`, `20D`.

## 2. IST Market-Session Alignment (`HistoricalDisclosureQualityService`)
Disclosures normalized to `available_at_utc` are converted to `Asia/Kolkata` (`IST`):
- **Pre-Market (`< 09:15 IST`)**: First reaction session is the same NSE trading date.
- **During Market (`09:15–15:30 IST`)**: First reaction session is the same trading date, explicitly flagged with `DAILY_BAR_INTRADAY_UNCERTAINTY` (daily OHLCV cannot resolve intra-bar sequencing).
- **Post-Market (`>= 15:30 IST`) or Non-Trading Day**: First reaction session advances strictly to the next observed NSE trading session in `^NSEI`.

## 3. Extended Event Dataset Metrics (`HistoricalEventDatasetService`)
Each disclosure computes:
- Multi-horizon raw return (`R_i`), benchmark return (`R_m`), and market-adjusted abnormal return (`AR_i = R_i - R_m`).
- **Volume Ratio (`1D`)**: First reaction session volume divided by 20-day pre-event average volume.
- **Volatility Change Ratio**: 5-day post-event stdev vs 20-day pre-event stdev.
- **MAE / MFE (`5D`)**: Maximum Adverse Excursion and Maximum Favorable Excursion over the first 5 post-event trading sessions.
- **Market Regime Tag**: Point-in-time `MarketRegimeDetector.detect_regime()` slice (`BENCHMARK <= event_date`).
- **Overlapping Event Tracking**: Counts same-symbol announcements within `+/- overlap_window_sessions` (`5` sessions default) and preserves separate `CLEAN_SINGLE_EVENT` vs `ALL_OVERLAP_INCLUSIVE` comparisons.

