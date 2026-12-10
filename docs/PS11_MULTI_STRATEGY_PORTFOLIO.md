# PS-11 Multi-Strategy Portfolio & Conflict Resolution

Implemented in [`MultiStrategyPortfolioEngine`](file:///C:/TRADING AGENT/backend/strategy_intelligence/portfolio/multi_strategy_portfolio.py). Aggregates strategy sleeves into unified stock/family exposures within a shared cash reserve (`min_cash_reserve_pct = 5.0%`), preserves missing `Stock.sector` metadata honestly (`sector_metadata_missing_count`), estimates PS-10 transaction costs & 5% ADV portfolio capacity, and resolves overlapping or opposing (`BUY` vs `SELL`) signals deterministically via `SignalConflictPolicy`:
- `NET_COMPATIBLE_EXPOSURE`
- `PRIORITY_ALLOCATION_WEIGHTED`
- `RISK_WEIGHTED_AGGREGATION`
- `SUBPORTFOLIO_ISOLATION`

