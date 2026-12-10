# PS-08A Architecture Overview

## 1. Separation of Concerns (PS-08 vs. PS-08A)
PS-08 (`backend/news_intelligence/`) handles **source collection, normalization, entity resolution, deduplication/revision tracking, and deterministic NLP/sentiment scoring**. PS-08A (`backend/event_risk_research/`) extends PS-08 and PS-07 (`backend/strategy_research/`) into three distinct, auditable research disciplines without duplicating any existing engines:

1. **Historical Backfill (`backfill/`)**: Retrieves what was officially disclosed (`NSEAnnouncementsProvider`) in resumable symbol x date-window checkpoints.
2. **Historical Event Study (`event_studies/`, `datasets/`, `quality/`)**: Measures what happened after disclosures across `0D/1D/2D/3D/5D/10D/20D` horizons using market-adjusted abnormal returns, overlap separation, bootstrap CIs, permutation tests, and Benjamini-Hochberg FDR adjustment.
3. **Event-Aware Strategy Validation (`policies/`, `strategy_research/`)**: Evaluates whether deterministic point-in-time event filters (`available_at <= decision_timestamp`) improve existing PS-02 strategies relative to the untouched Control baseline (`entry_gate=None`, `save=False`).

## 2. Package Structure (`backend/event_risk_research/`)
```text
backend/event_risk_research/
├── __init__.py                        # Public PS-08A API exports
├── config.py                          # BackfillSettings, EventStudySettings, EventRiskPolicyConfig, EventRiskResearchConfig
├── enums.py                           # UniverseBackfillMode, MarketSessionAlignment, EventRiskPolicyType, FilterDecisionType, StrategyAcceptanceStatus
├── exceptions.py                      # PS-08A domain exceptions
├── schemas.py                         # Pydantic v2 models for backfill jobs, checkpoints, quality audits, event studies, policies & experiments
├── backfill/
│   ├── date_windows.py                # Deterministic chronological window chunker (e.g. 90-day spans)
│   └── coordinator.py                 # HistoricalDisclosureBackfillCoordinator (rate limit <=12 rpm, pause/resume, idempotency)
├── quality/
│   └── historical_quality.py          # HistoricalDisclosureQualityService (entity, timestamp, IST session alignment, OHLCV & survivorship)
├── datasets/
│   └── event_dataset_builder.py       # HistoricalEventDatasetService (horizon CAR, MAE/MFE, volatility ratio, overlap & MarketRegimeDetector tag)
├── event_studies/
│   └── analysis_service.py            # EventImpactAnalysisService (category/polarity/importance/regime splits, bootstrap, permutation, BH-FDR)
├── policies/
│   ├── policy_registry.py             # Versioned built-in Policies A–F (`POL_A_CONTROL_NONE` .. `POL_F_COMBINED_RISK`)
│   └── point_in_time.py               # PointInTimeEventFilter enforcing strict `available_at_utc <= decision_timestamp_utc`
├── strategy_research/
│   └── event_aware_runner.py          # EventAwareStrategyResearchService (baseline parity, counterfactual opportunity cost, walk-forward)
├── forward_collection/
│   └── collector.py                   # ForwardDisclosureCollector (threading.Lock + APScheduler cron/interval + stale-source alerts)
├── persistence/
│   └── repository.py                  # EventRiskRepository across 8 PS-08A SQLAlchemy tables
├── reporting/
│   └── report_generator.py            # Exports PS08A_* reports (.md, .json, .csv) under reports/event_risk_research/
└── services/
    └── event_risk_research_service.py # Unified EventRiskResearchService facade
```

## 3. Minimal Additive Integration Hook
- `backend/backtesting/engine/backtest_engine.py` (`BacktestEngine.run`) and `backend/backtesting/backtest_service.py` (`BacktestService.run_backtest`) accept `entry_gate: Optional[Callable[[Any, str], bool]] = None`.
- When `entry_gate=None` (default), PS-02 and PS-07 execute identically down to every fill, cost, risk check, and equity snapshot.
- PS-08A experiments strictly enforce `save=False` so `backtest_runs` (`10` protected records) and PS-03 `paper_nifty50_default` (`₹1,000,000.00`, `SIGNAL_ONLY`) remain untouched.

