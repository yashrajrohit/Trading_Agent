# PS-09 Candidate Aggregation & Validation (`backend/portfolio_construction/candidates/`)

## 1. Supported Opportunity Inputs (`CandidateAdapter`)
- `TradePlan` objects produced by `StrategyService`
- `WatchlistResult` / `WatchlistCandidate` objects produced by `WatchlistBuilder`
- `UniverseScanOutput` / `StockScanResult` from `ScannerService`
- Point-in-time universe candidates sliced strictly `<= decision_date`

## 2. Metadata & Sector Honesty
`CandidateAdapter` reads `Stock` and `CompanyFundamental` metadata without inventing values:
- When `Stock.sector` is missing (`0/56` populated in base table), `sector_is_missing = True` and `limitation = "STOCK_SECTOR_MISSING"` are preserved unless `CompanyFundamental.sector` exists.
- `Stock.industry` (`56/56` populated across 15 NIFTY 50 industries) supplies authoritative `industry` concentration inputs.

## 3. Rejection & Multi-Strategy Deduplication Rules
- **Hard Rejection Codes**: `INVALID_SYMBOL`, `RESTRICTED_SYMBOL`, `NON_LONG_DIRECTION`, `MISSING_PRICE`, `STALE_PRICE`, `MISSING_STOP_LOSS`, `INVALID_TRADE_PLAN`, `POOR_DATA_QUALITY`, `MISSING_REQUIRED_METADATA` (strict mode), `RISK_ENGINE_REJECTED`.
- **Duplicate Symbol Consolidation**: Multiple strategies targeting the same stock consolidate into one symbol-level candidate while preserving `consolidated_strategy_ids` and `consolidated_signal_ids` under `DuplicateHandlingRule` (`HIGHEST_CONFIDENCE`, `HIGHEST_SIGNAL_STRENGTH`, `MOST_CONSERVATIVE_STOP`, or `REJECT_ALL_CONFLICTS`).
- **Optional PS-08A Event-Risk Tagging**: When `event_risk.enabled = True`, `PointInTimeEventFilter` evaluates `available_at_utc <= decision_timestamp_utc`. By default `event_risk.enabled = False` given PS-08A's negative/insufficient empirical findings.

