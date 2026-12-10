# PS-09 Known Limitations

1. **Missing `Stock.sector` Metadata (`56/56` rows `None`)**: `Stock.sector` is empty across stored NIFTY 50 symbols while `Stock.industry` (`56/56`) and `CompanyFundamental.sector` (`6/6` rows) are available. `max_industry_weight_pct` covers all 56 stocks cleanly, whereas `max_sector_weight_pct` leaves unmapped positions tagged `MISSING_SECTOR` (`STOCK_SECTOR_MISSING` limitation).
2. **No Intraday / L1 Order-Book Depth**: Daily OHLCV limits market-impact estimation to configurable fixed/participation slippage approximations.
3. **Pre-2025 Survivorship Bias**: Current constituent fallbacks pre-2025 carry `CURRENT_UNIVERSE_SURVIVORSHIP_BIAS` (`is_survivorship_bias_free = False`), whereas recent 2025–2026 spans have active PIT membership records.
4. **Turnover Cap vs Multi-Asset Rotation**: Under `max_turnover_pct = 30%`, full 10-stock portfolio rotation requires multiple incremental rebalance steps; PS-09 caps new-entry slots to maintain `holdings <= max_holdings = 10` rather than breaching concentration rules.
5. **Underlying Signal Dependency**: Portfolio optimization alters risk allocation across given candidates and cannot manufacture positive return when underlying strategy expectancy is negative.

