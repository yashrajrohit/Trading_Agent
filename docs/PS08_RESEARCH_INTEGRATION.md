# PS-08 Cross-Component Integration (PS-07, PS-02, PS-03, PS-04, PS-06)

## 1. PS-07 Historical Event Dataset Integration
Implemented in [`ResearchEventDatasetService`](file:///C:/TRADING%20AGENT/backend/news_intelligence/services/research_dataset_service.py):
- Filters structured events strictly with `available_at_utc <= as_of_timestamp_utc`.
- Integrates PS-02 [`HistoricalUniverseProvider`](file:///C:/TRADING%20AGENT/backend/backtesting/data/historical_universe.py) to propagate exact `is_survivorship_bias_free` status (`ELIGIBLE` vs `ELIGIBLE_WITH_LIMITATIONS`).
- Explicitly returns **`DatasetEligibilityStatus.INELIGIBLE`** with `HISTORICAL_MEDIA_UNAVAILABLE` if historical media news (`require_media_news_history=True`) is requested for unarchived dates.
- Computes deterministic SHA-256 dataset hashes (`dataset_hash`) and persists manifests in `news_research_datasets`.

## 2. PS-02 Strategy & PS-03 Paper Safety Adapter
Implemented in [`NewsIntegrationService`](file:///C:/TRADING%20AGENT/backend/news_intelligence/services/integration_service.py):
- **Read-Only Strategy Context**: `get_strategy_event_context(symbol, decision_timestamp_utc)` supplies point-in-time event risk flags (`negative_high_importance_flag`, `earnings_window_flag`, `max_importance_score`) strictly with `ps02_enabled=False` and `ps03_enabled=False` by default.
- Never bypasses PS-02 `RiskService`, never creates paper orders directly, and never mutates existing `paper_accounts` or `backtest_runs`.
- Provides `build_trade_event_attribution` for PS-06 lineage and `measure_ingestion_latency_telemetry` for PS-04 delay observability.

