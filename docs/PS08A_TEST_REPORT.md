# PS-08A Test & Live Verification Report

## 1. Automated Offline Test Suite (`pytest`)
- **Command**: `python -m pytest tests/ -v -m "not integration"`
- **PS-08A Test Modules**:
  - `tests/test_event_risk_backfill_and_quality.py`:
    - `test_backfill_window_chunking_pause_resume_and_idempotency` — verifies date window partitioning (`90`-day chunks), `stop_after_windows` pause state (`PAUSED`), checkpoint resumption skipping already-completed windows, and idempotent re-run duplicate suppression.
    - `test_session_alignment_and_historical_quality_eligibility` — verifies IST session boundaries (`PRE_MARKET`, `DURING_MARKET`, `POST_MARKET`, `NON_TRADING_DAY`), entity/OHLCV/benchmark checks, and current-universe survivorship limitation tagging.
  - `tests/test_event_risk_studies_and_no_lookahead.py`:
    - `test_event_study_math_overlap_and_bh_correction` — verifies post-market `+8%` single-day abnormal reaction anchor, `1D` volume ratio (`3.0x`), overlap flagging (`OVERLAPPING_EVENTS`), small-sample warnings, and Benjamini-Hochberg adjustment.
    - `test_all_eight_no_lookahead_scenarios_and_strategy_comparison` — verifies Scenarios A–H (`14:00 IST` vs `16:00 IST` cutoff, next-day visibility, revision timestamp preservation, ambiguous `'titan'` word exclusion, missing timestamp filtering, pre-2025 survivorship warning, missing-data policy control, offline network tolerance, counterfactual opportunity cost, and zero mutation of `BacktestRunRecord` / `PaperAccountRecord`).
- **Pre-Live-Smoke Offline Suite Result**: `144 passed, 4 deselected in 98.44s` (0 failed, 0 skipped assertions).

## 2. Live & Historical Smoke Verification (Real NSE / RSS / NIFTY 50 OHLCV)
All 13 live checklist items were executed directly against real NSE India announcements, live XML/RSS/`yfinance` feeds, and local `5y` NIFTY 50 OHLCV Parquet history:
1. **Resumable Chunked NSE Backfill (Pause & Resume)**:
   - Started `BFJOB_20260401_20260831_B86E50E7` across `RELIANCE, TCS, HDFCBANK, INFY, ICICIBANK` (`2026-04-01..2026-08-31`, `10` total checkpoints) with `--max-windows 3` -> transitioned to **`PAUSED`** (`3/10` checkpoints, `126` records).
   - Resumed via `--job-id BFJOB_20260401_20260831_B86E50E7` -> completed all `10/10` checkpoints (`COMPLETED`, `0` failures, `435` fetched, `409` new persisted, `26` duplicates).
2. **Idempotent Re-Run**:
   - Re-ran `RELIANCE` (`2026-07-01..2026-08-31`) in `BFJOB_20260701_20260831_96802525` -> `fetched=26`, `persisted_records=0`, `duplicate_records=26`.
3. **Historical Disclosure Quality Audit (`DQA_97EE2E6A87`)**:
   - Audited `435` announcements (`2026-04-01..2026-08-31`) -> **`ELIGIBLE_WITH_LIMITATIONS`**, `is_survivorship_bias_free=False`, `unresolved_entities_count=0`, `high_ts_quality_count=435`, `missing_ohlcv_count=0`, session alignment: `POST_MARKET=231`, `DURING_MARKET=142`, `NON_TRADING_DAY=55`, `PRE_MARKET=7`.
4. **Extended Event Dataset (`EVDS_20260401_20260831_5245EB30`) & Empirical Event Study (`ESTUDY_2514C1B74D`)**:
   - Built `435`-event multi-horizon study vs `^NSEI`: `ACQUISITION` (`N=34`, `3` symbols) showed `1D Mean AR=-3.241%` (`BH p=0.0057`), `5D Mean AR=-3.1649%` (`BH p=0.0057`), and `10D Mean AR=-11.0975%` (`BH p=0.0057`), whereas `RESULTS_ANNOUNCEMENT` (`N=23`, `1D Mean AR=+0.3995%`, `BH p=0.8022`) and `EARNINGS_CALL` (`N=42`, `1D Mean AR=-0.0354%`, `BH p=1.0`) showed no statistically significant post-disclosure drift.
5. **Event-Aware Strategy Comparison & Walk-Forward Validation (`save=False`)**:
   - `EAEXP_TREND__C06F8343` (`trend_following` + `POL_F_COMBINED_RISK`, `2026-06-15..2026-08-31`): Control (`32` trades, net `-₹10,533.54`, max DD `3.19%`) vs Event-Aware (`36` trades, net `-₹36,606.28`, max DD `4.08%`), `3` entries blocked (`1` avoided loss `+₹5,562.12`, `1` missed winner `₹6,354.20`, net opp benefit `-₹792.08`) -> classified **`REJECTED_NEGATIVE_IMPACT`**.
   - `EAWF_TREND__3C1FCBA7` (`trend_following` + `POL_B_EARNINGS_WINDOW`, Walk-Forward `2026-05-01..2026-08-31`, test `2026-07-30..2026-08-28`): identical `23` trades (`-₹26,788.61`), `0` blocked entries -> **`INSUFFICIENT_EVIDENCE`**.
6. **Live Incremental Forward Collection (`FWDCOL_15DAB778F2`)**:
   - Polled all `11` sources (`nse_corporate_announcements`, 4 NSE XML feeds, SEBI/RBI RSS, ET/Livemint/Business Standard RSS, `yfinance`): `11/11` healthy, `0` stale/failed, `209` new articles, `51` revised articles, `200` processed events (`COMPLETED`).
7. **Protected Production Isolation Check**:
   - `backtest_runs`: `10` BEFORE -> `10` AFTER.
   - `paper_accounts`: `1` (`PACC_papernif_6575AC` / `paper_nifty50_default`, `₹1,000,000.00` cash, `0` orders) BEFORE -> identical AFTER.

