# PS-08A Known Limitations & Methodological Boundaries

1. **Historical Survivorship Bias (`is_survivorship_bias_free = False`)**:
   - Stored `index_membership` captures current NIFTY 50 composition with limited pre-2025 historical churn records. Historical backfills using `CURRENT_NIFTY50_BACKFILL` carry `CURRENT_UNIVERSE_SURVIVORSHIP_BIAS` and cannot achieve unrestricted `RESEARCH_VALIDATED` status without point-in-time historical constituent reconstitution tables.
2. **Historical Financial Media Absence**:
   - Approved RSS feeds (Economic Times, Livemint, Business Standard, SEBI/RBI XML) and `yfinance.news` provide rolling current/recent items only. Historical research spans evaluate official NSE corporate announcements without fabricated historical media articles.
3. **Daily OHLCV Intraday Resolution (`DAILY_BAR_INTRADAY_UNCERTAINTY`)**:
   - NSE announcements disseminated during market hours (`09:15–15:30 IST`) cannot determine exact minute-by-minute pre- vs post-announcement execution order from daily bars alone.
4. **Overlapping Corporate Events**:
   - Active NIFTY 50 issuers frequently cluster board notices, filings, and earnings calls within `+/-5` trading sessions, reducing `CLEAN_SINGLE_EVENT` isolated counts (`non_overlapping_events_count`) in dense windows.
5. **Research-Only Isolation (No Production Suppression)**:
   - `enable_production_suppression = False` and `real_money_enabled = False` are hardcoded defaults; PS-02 strategies and PS-03 `paper_nifty50_default` remain strictly unaffected.
6. **Empirical Negative Results Preserved**:
   - Filtering candidate signals can trigger downstream slot/capital reallocation in portfolio-constrained backtests, causing second-order performance degradation (`REJECTED_NEGATIVE_IMPACT`) as observed in live verification.

