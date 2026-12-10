# PS-07 Architecture Overview

## 1. Module Topology (`backend/strategy_research/`)
```text
backend/strategy_research/
├── __init__.py                         # Public package exports
├── config.py                           # StrategyResearchConfig + nested settings & config hashing
├── enums.py                            # Domain status/classification enums (ExperimentType, PromotionStatus, etc.)
├── schemas.py                          # Pydantic v2 models for versions, experiments, folds, validation, trials
├── utils/
│   └── hashing.py                      # canonical_hash() and deterministic_rng(seed)
├── repositories/
│   └── research_repository.py          # SQLAlchemy persistence across 9 `research_*` tables
├── validation/
│   └── data_integrity.py               # ResearchDataValidator (manifests, coverage, survivorship flags)
├── optimization/
│   └── search_space.py                 # Bounded parameter grids, validation, deterministic random sampling, scoring
├── reporting/
│   └── research_report.py              # JSON / Markdown / CSV research reports under reports/strategy_research/
└── services/
    ├── research_service.py             # Master StrategyResearchService facade
    ├── strategy_registry_service.py    # Versioned PS-02 StrategyRegistry adapter
    ├── experiment_service.py           # Experiment lifecycle, manifests, BacktestConfig isolation (save=False)
    ├── parameter_search_service.py     # Grid/random train+validation search + failed candidate retention
    ├── walk_forward_service.py         # Expanding/rolling chronological fold builder & unseen test executor
    ├── out_of_sample_service.py        # Frozen-parameter OOS evaluation + test contamination guard
    ├── robustness_service.py           # Local param neighbor grid, slippage stress & execution assumption checks
    ├── regime_analysis_service.py      # WatchlistMarketRegimeDetector-aligned regime breakdown
    ├── statistical_validation_service.py # IID & Circular Block Bootstrap, Wilson binomial CI, multiple-testing notice
    ├── promotion_service.py            # Multi-gate Paper Trial eligibility + manual review workflow
    └── paper_trial_service.py          # Isolated PS-03/04/05/06 paper trial launcher & discrepancy tracker
```

## 2. Cross-Component Authority Boundaries
| Concern | Authoritative System | PS-07 Integration Pattern |
|---|---|---|
| Strategy Rules & Risk Gate | PS-02 (`StrategyRegistry`, `StrategyConfig`) | Registered verbatim; immutable `StrategyResearchVersion` snapshots |
| Historical Fill Simulation | PS-02 (`BacktestService` / `BacktestEngine`) | Invoked with `save=False, generate_report=False` |
| Regime Detection | PS-02 (`WatchlistMarketRegimeDetector`) | Reused per trading day over `^NSEI` benchmark OHLCV |
| Paper Account Ledger | PS-03 (`MockBroker`, `PaperTradingStorage`) | Dedicated `AccountType.STRATEGY_ISOLATED` trial accounts |
| Feed Freshness & Gaps | PS-04 (`ForwardDataRecorder`) | Observed read-only for data quality / incident correlation |
| Live Valuation & Drawdown | PS-05 (`PortfolioMonitoringService`) | Observed read-only (`get_portfolio_status`) |
| Trade Lifecycle & Execution | PS-06 (`TradeJournalService`) | Synced per isolated trial `account_id` for expectancy/slippage |

