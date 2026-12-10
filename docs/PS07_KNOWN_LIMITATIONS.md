# PS-07 Known Limitations & Research Disclaimers

1. **Historical Survivorship Bias in Stored NIFTY 50 Universe**:
   - The local `index_memberships` table reflects NIFTY 50 memberships starting around `2025-01-01` / `2026-11-07`. Backtesting over `2021–2024` therefore triggers `HistoricalUniverseMode.CURRENT_UNIVERSE_FALLBACK`, and PS-07 accurately records `is_survivorship_bias_free = False` (`ELIGIBLE_WITH_LIMITATIONS`). Any historical performance on pre-2025 windows contains potential upward survivorship bias until full archived index additions/removals are ingested.
2. **Short Available Date Span (~5 Years Total) & Daily Bars**:
   - Stored local history covers `2021-11-08` to `2026-11-06` (~1,237 NSE sessions for daily equities and `^NSEI`). Multi-year multi-fold expanding walk-forward runs can yield sparse per-fold trade counts (`< 30`), triggering `INSUFFICIENT_SAMPLE` warnings rather than confident statistical conclusions.
3. **Bootstrap Assumptions vs. Unknown Non-Stationarity**:
   - Circular Block Bootstrap addresses short-term trade serialization (`block_size = 5`), not multi-year macroeconomic structural breaks or GST/STT tax regime changes.
4. **Multiple-Testing Heuristic Notice Without Full PBO / CS-CV Matrix**:
   - PS-07 explicitly counts search budget $M$ and emits multiple-testing false-discovery warnings, while noting Deflated Sharpe / Probability of Backtest Overfitting requires sufficient independent period returns ($\ge 30$).
5. **Simulated Daily Execution Limits**:
   - Historical fills via PS-02 `BacktestEngine` model next-session open/OHLC bar rules and intraday ambiguity policies, which still omit real-time order-book queue depth, circuit-breaker halts, and sudden bid-ask widening during NSE open/close auctions.
6. **Paper Trading Only**:
   - PS-07 contains **zero live broker execution adapters**. Qualifying candidates promote strictly to `PAPER_TRIAL` monitoring after human review.

