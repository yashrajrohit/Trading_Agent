# PS-09 Architecture Overview

## 1. Functional Role Separation Across Platform Layers
- **PS-02 Risk Management (`backend/risk/`)**: Evaluates trade-level stop-loss, R:R, and drawdown kill-switch compliance.
- **PS-05 Portfolio Monitoring (`backend/portfolio_monitoring/`)**: Observes and reports current PS-03 ledger holdings and exposure read-only.
- **PS-09 Portfolio Construction (`backend/portfolio_construction/`)**: Transforms eligible upstream opportunities into constrained portfolio weights, integer share quantities, cash reserves, risk contributions, and simulation-only rebalance plans.
- **PS-03 MockBroker (`backend/paper_trading/`)**: Isolated paper-trading execution authority (strictly opt-in; never triggered by PS-09 research runs).

## 2. Package Structure (`backend/portfolio_construction/`)
```text
backend/portfolio_construction/
├── __init__.py                         # Public PS-09 API exports
├── config.py                           # PortfolioConstructionConfig & sub-configs (hard safety flags disabled)
├── enums.py                            # OperatingMode, OptimizerType, SolverStatus, RebalanceMode, etc.
├── exceptions.py                       # Domain safety, infeasibility, covariance & look-ahead exceptions
├── hashing.py                          # Deterministic SHA-256 canonical_hash()
├── schemas.py                          # Pydantic v2 models across all stages
├── candidates/
│   ├── candidate_adapter.py            # WatchlistResult, UniverseScanOutput, TradePlan -> PortfolioCandidate
│   ├── candidate_validator.py          # Point-in-time OHLCV, stale/short/SL/risk validation
│   └── candidate_aggregator.py         # Multi-strategy symbol consolidation, conflict & PS-08A event tagging
├── ranking/
│   └── signal_ranker.py                # Explainable multi-factor feature scaling & zero missing inflation
├── risk/
│   ├── covariance.py                   # SIMPLE/LOG returns, SAMPLE/EWMA/LEDOIT_WOLF + PSD projection
│   ├── correlation.py                  # Pairwise warnings (>=0.80 / >=0.90) & cluster detection
│   └── risk_contribution.py            # Portfolio vol sigma_p, MRC_i, RC_i & Diversification Ratio
├── optimization/
│   ├── base.py                         # BasePortfolioOptimizer + shared SciPy SLSQP linear/nonlinear solver
│   ├── equal_weight.py                 # Method A: Equal Weight baseline
│   ├── volatility_adjusted.py          # Method B: Inverse Volatility (1 / sigma_i)
│   ├── risk_parity.py                  # Method C: Risk Parity (SLSQP equal risk shares)
│   ├── mean_variance.py                # Method D: Regularized Mean-Variance
│   ├── maximum_diversification.py      # Method E: Maximum Diversification Ratio
│   ├── risk_budgeting.py               # Method F: Constrained Risk Budgeting
│   └── optimizer_registry.py           # Registry & auditable EqualWeight fallback chain
├── constraints/
│   └── portfolio_constraints.py        # Hard/soft constraints, infeasibility pre-check & weight projection
├── allocation/
│   └── capital_allocator.py            # Integer share sizing, transaction costs, slippage & stop-loss risk
├── rebalancing/
│   └── rebalance_engine.py             # Threshold/scheduled simulation-only turnover-capped rebalancer
├── research/
│   └── portfolio_research_service.py   # Multi-allocator comparison, chronological walk-forward, holdout & robustness
├── persistence/
│   └── repository.py                   # Transactional persistence across 10 `portfolio_*` SQLite tables
├── reporting/
│   └── report_generator.py             # Exports PS09_*.md / .json / .csv reports under reports/portfolio_construction/
└── services/
    └── portfolio_construction_service.py # Unified PS-09 orchestration facade
```

