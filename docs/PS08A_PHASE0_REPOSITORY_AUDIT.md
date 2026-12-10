# PS-08A — Phase 0: Baseline Repository Audit

## 1. Objective & Verification Summary
Inspected existing PS-02 through PS-08 subsystems inside `C:/TRADING AGENT/` to design **PS-08A — Historical Disclosure Research & Event-Risk Validation Engine** as an additive extension (`backend/event_risk_research/`) with zero duplication of existing engines and zero mutation of default PS-02 trading or PS-03 paper-trading state.

---

## 2. Repository Reuse Matrix

| PS-08A Requirement | Existing Implementation Inspected | Exact Reuse / Extension Strategy |
|---|---|---|
| NSE disclosure API & RSS | [`NSEAnnouncementsProvider`](file:///C:/TRADING%20AGENT/backend/news_intelligence/ingestion/nse_provider.py), [`NewsProviderRegistry`](file:///C:/TRADING%20AGENT/backend/news_intelligence/ingestion/provider_registry.py), [`NewsIngestionService`](file:///C:/TRADING%20AGENT/backend/news_intelligence/ingestion/ingestion_service.py) | **Reuse directly** (`nseindia.com/api/corporate-announcements` verified 2021-11-08 to present, <=15 rpm rate limit & circuit breaker) |
| Timestamp normalization & precedence | [`TimestampNormalizer`](file:///C:/TRADING%20AGENT/backend/news_intelligence/normalization/timestamp_normalizer.py) | **Reuse directly** (`EXCHDISSTIME > AN_DT > RSS_PUBDATE_VERIFIED > CONSERVATIVE_INGESTED_AT` + UTC/IST conversion) |
| Entity resolution & ambiguity | [`CompanyEntityRegistry`](file:///C:/TRADING%20AGENT/backend/news_intelligence/entity_resolution/company_registry.py), [`EntityMatcher`](file:///C:/TRADING%20AGENT/backend/news_intelligence/entity_resolution/entity_matcher.py) | **Reuse directly** (reuses `stocks` + `BUNDLED_NIFTY50_CONSTITUENTS` + `AMBIGUOUS_ENTITY`/`UNKNOWN_ENTITY`) |
| Dedup, revisions & classification | [`NewsIntelligenceRepository`](file:///C:/TRADING%20AGENT/backend/news_intelligence/repositories/news_repository.py), [`FinancialEventClassifier`](file:///C:/TRADING%20AGENT/backend/news_intelligence/classification/event_classifier.py), [`DeterministicSentimentAnalyzer`](file:///C:/TRADING%20AGENT/backend/news_intelligence/classification/sentiment_classifier.py), [`EventImportanceService`](file:///C:/TRADING%20AGENT/backend/news_intelligence/scoring/event_importance.py), [`EventNoveltyService`](file:///C:/TRADING%20AGENT/backend/news_intelligence/scoring/novelty_scoring.py) | **Reuse directly** (append-only `news_article_revisions`, deterministic-first NLP, LLM disabled by default) |
| Basic single-event impact | [`EventImpactResearchService`](file:///C:/TRADING%20AGENT/backend/news_intelligence/impact_analysis/event_impact_service.py) | **Reuse / extend** (`1D/2D/3D/5D/10D/20D` windows, market-adjusted CAR, pre-event volatility baseline, MAE/MFE, overlap separation) |
| Historical universe & OHLCV | [`MarketDataService`](file:///C:/TRADING%20AGENT/backend/data_engine/data_service.py), [`HistoricalUniverseProvider`](file:///C:/TRADING%20AGENT/backend/backtesting/data/historical_universe.py), [`HistoricalCalendar`](file:///C:/TRADING%20AGENT/backend/backtesting/data/historical_calendar.py), [`CorporateActionHandler`](file:///C:/TRADING%20AGENT/backend/backtesting/portfolio/corporate_action_handler.py) | **Reuse directly** (`5y` local Parquet bars `2021-11-08..2026-11-06` + `^NSEI` benchmark; preserves pre-2025 survivorship warning) |
| Event-driven backtesting | [`BacktestEngine`](file:///C:/TRADING%20AGENT/backend/backtesting/engine/backtest_engine.py), [`BacktestService`](file:///C:/TRADING%20AGENT/backend/backtesting/backtest_service.py) | **Minimal additive hook**: optional default-`None` `entry_gate` parameter in `BacktestEngine.run()` / `BacktestService.run_backtest()` so baseline & event-aware policies share 100% identical fill/slippage/cost/risk mechanics (`save=False`) |
| Strategy research & stats | [`StrategyResearchService`](file:///C:/TRADING%20AGENT/backend/strategy_research/services/research_service.py), [`ExperimentService`](file:///C:/TRADING%20AGENT/backend/strategy_research/services/experiment_service.py), [`WalkForwardResearchService`](file:///C:/TRADING%20AGENT/backend/strategy_research/services/walk_forward_service.py), [`StatisticalValidationService`](file:///C:/TRADING%20AGENT/backend/strategy_research/services/statistical_validation_service.py) | **Reuse directly** (registry hashes, IID + Circular Block Bootstrap, Wilson CIs, chronological folds) |
| Scheduling | [`MarketDataScheduler`](file:///C:/TRADING%20AGENT/backend/data_engine/data_scheduler.py) (`apscheduler>=3.10.0`, `Asia/Kolkata`, lock-protected cron/interval jobs) | **Follow exact pattern** for lightweight lock-protected `ForwardDisclosureScheduler` |
| Database migrations | [`connection.py`](file:///C:/TRADING%20AGENT/backend/database/connection.py) (`Base.metadata.create_all(bind=engine)` via `init_db()`, SQLite WAL + `PRAGMA foreign_keys=ON`) | **Reuse directly** (no Alembic; declarative SQLAlchemy tables added cleanly via `models.py` / imported on `init_db()`) |

---

## 3. Existing Database Tables Reused vs. New Tables Required

### Existing Tables Reused (`data/market_data.db`)
- Master & Prices: `stocks` (`56` rows), `index_membership` (`234` rows)
- PS-07 Research: `research_strategy_versions`, `research_experiments`, `research_experiment_runs`, `research_walk_forward_folds`
- PS-08 Disclosures & Events: `news_sources`, `news_ingestion_runs`, `news_story_clusters`, `news_articles`, `news_article_revisions`, `financial_events`, `event_entities`, `event_classifications`, `event_sentiments`, `event_importance_scores`, `event_novelty_scores`, `event_impact_studies`, `news_research_datasets`, `news_reviews`

### New Relational Tables Needed (`backend/database/models.py`)
Only capabilities missing from PS-07/PS-08 receive dedicated tables:
1. `disclosure_backfill_jobs` — job metadata, universe mode (`CURRENT_NIFTY50_BACKFILL` vs `POINT_IN_TIME_NIFTY50`), requested/completed spans, aggregate counters, config hash.
2. `disclosure_backfill_checkpoints` — per-symbol/window resume state (`PENDING`, `COMPLETED`, `FAILED`, item counts, error message, `updated_at_utc`) so interrupted jobs skip already-completed windows cleanly.
3. `historical_disclosure_quality_audits` — entity/timestamp/OHLCV/survivorship audit snapshots (`ELIGIBLE` / `ELIGIBLE_WITH_LIMITATIONS` / `INELIGIBLE` + blocking reasons & limitations JSON).
4. `event_study_experiments` — immutable empirical impact study specs & category/importance/polarity/regime statistical summaries (`multiple_testing` adjustments included).
5. `event_risk_policies` — versioned policy definitions (`policy_id`, `policy_version`, `config_hash`, parameters JSON).
6. `event_aware_strategy_experiments` — paired Baseline vs Event-Aware comparisons, counterfactual skipped-trade opportunity cost (`avoided_losses`, `missed_winners`), chronological walk-forward folds, robustness & final status (`RESEARCH_VALIDATED`, `ELIGIBLE_WITH_LIMITATIONS`, `INSUFFICIENT_EVIDENCE`, `REJECTED_NEGATIVE_IMPACT`).
7. `event_decision_audits` — sample-bounded point-in-time strategy decision trail (`symbol`, `decision_timestamp_utc`, `policy_id`, `decision`, `matched_event_ids`, `reason`).
8. `forward_disclosure_collection_runs` — incremental scheduled forward runs with per-source stale/failure/revision/malformed telemetry.

---

## 4. Missing Functionality (To Be Implemented in `backend/event_risk_research/`)
1. **Resumable Chunked NSE Historical Backfill Coordinator**: Chunks multi-year date spans per symbol cleanly (e.g. 90-day windows), enforces conservative rate limits (`<= 12 req/min` default), persists checkpoints, and supports `resume_job(job_id)`.
2. **Historical Disclosure Quality Auditor (`HistoricalDisclosureQualityService`)**: Evaluates entity match rate, timestamp precedence quality, IST market-session alignment (`pre-market` vs `intraday` vs `post-market` vs `holiday/weekend`), OHLCV + benchmark completeness, and historical universe survivorship status.
3. **Extended Event Study Dataset & Category/Statistical Research (`EventImpactAnalysisService`)**: Multi-horizon CAR `[a, b]`, volatility change ratio, MAE/MFE, overlap sensitivity (clean non-overlapping vs overlap-inclusive), sentiment/importance/regime splits, permutation/bootstrap p-values, and Benjamini-Hochberg FDR multiple-testing correction.
4. **Point-in-Time Event-Risk Policy Overlay (`EventRiskPolicyEvaluator` & `EventAwareStrategyResearchService`)**: Evaluates Policies A–G purely at `event.available_at_utc <= decision_timestamp_utc`, reproduces PS-07 baselines identically (`entry_gate=None`), isolates skipped-trade opportunity cost, and integrates chronological Walk-Forward + Holdout validation.
5. **Lock-Protected Forward Collector & Scheduler (`ForwardDisclosureCollector`)**: Incrementally polls NSE API, NSE/SEBI/RBI XML, and approved RSS feeds with stale-source detection & malformed quarantine.

---

## 5. Integration Risks & Limitations Identified
1. **PS-02 Backtest Runtime Across 50 Symbols**: Full 50-stock daily Watchlist + Strategy evaluation in `BacktestEngine` takes ~1.0–1.8s per trading day (~151s per 4-month run). PS-08A experiments must keep date ranges, candidate policy counts, and fold budgets bounded cleanly on local Windows hardware, while unit/integration tests use isolated fast synthetic OHLCV fixtures where appropriate.
2. **NSE Backfill Rate Limit (~5 years × 50 symbols)**: At 15 req/min max (conservative 12 req/min), 50 symbols × ~15 seasonal chunks (~750 requests) requires checkpointed resumption and bounded CLI limits (`--max-windows` / `--symbols`) rather than unbounded blocking scripts.
3. **Survivorship Fallback Pre-2025**: Stored `index_membership` entries begin around `2025-01-01` / `2026-11-07`, so pre-2025 `CURRENT_NIFTY50_BACKFILL` runs MUST flag `CURRENT_UNIVERSE_SURVIVORSHIP_BIAS` (`ELIGIBLE_WITH_LIMITATIONS`).
4. **Daily Bar Intraday Boundary**: Announcements disseminated during trading (`09:15–15:30 IST`) cannot establish exact sub-day fill sequencing from daily OHLCV; event studies must flag `DAILY_BAR_INTRADAY_UNCERTAINTY` explicitly.

