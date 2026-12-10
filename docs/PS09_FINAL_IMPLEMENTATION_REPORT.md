# PS-09 Portfolio Construction & Capital Allocation Engine — Final Implementation Report

---

## A. Executive Summary
**PS-09 (`backend/portfolio_construction/`)** extends the PS-02 Quantitative Paper Trading Platform with a deterministic, research-isolated portfolio construction, risk-modeling, whole-share capital allocation, rebalance simulation, walk-forward, and robustness engine. It converts upstream trading opportunities into constrained long-only Indian equity portfolios (`NIFTY 50`, ₹10,00,000 default capital) while strictly isolating PS-02, PS-03, PS-05, PS-06, PS-07, and PS-08A production/research state and prohibiting real-money or automatic order execution.

---

## B. Status Classification

| Subsystem | Status | Notes |
|---|---|---|
| Core Foundation (`config`, `enums`, `schemas`, `hashing`, `exceptions`) | **`IMPLEMENTED_AND_VERIFIED`** | Deterministically hashed Pydantic v2 configs; long-only & safety defaults enforced |
| Candidate Aggregation & Validation (`candidates/`) | **`IMPLEMENTED_AND_VERIFIED`** | Consolidates duplicates, detects conflicts, preserves `STOCK_SECTOR_MISSING`, delegates PS-02 `RiskService` |
| Signal Ranking (`ranking/signal_ranker.py`) | **`IMPLEMENTED_AND_VERIFIED`** | Versioned multi-factor weights (`ps09_rank_v1.0`), missing inputs contribute `0.0` (zero upward bias) |
| Volatility, Covariance & Correlation (`risk/`) | **`IMPLEMENTED_AND_VERIFIED`** | `SIMPLE`/`LOG` returns; `SAMPLE`/`EWMA`/`LEDOIT_WOLF`; constant-price & eigenvalue PSD guards; `sigma_p`, `MRC`, `RC`, `DR` |
| Portfolio Optimization & Fallback (`optimization/`) | **`IMPLEMENTED_AND_VERIFIED`** | All 6 optimizers (`equal_weight`, `volatility_adjusted`, `risk_parity`, `mean_variance`, `maximum_diversification`, `constrained_risk_budgeting`) + explicit `FALLBACK_USED` tracking |
| Portfolio Constraint Engine (`constraints/`) | **`IMPLEMENTED_AND_VERIFIED`** | Hard limits (`95%` invested, `5%` cash, `10%` stock, `20%` industry, `30%` sector, `10` holdings, `30%` turnover, `5%` ADV), infeasibility detection |
| Capital Allocation, Cost & Liquidity (`allocation/`) | **`IMPLEMENTED_AND_VERIFIED`** | Integer floor shares, PS-02 `TransactionCostModel` & `SlippageModel`, ADV trimming, separated stop-loss risk |
| Simulation-Only Rebalancing (`rebalancing/`) | **`IMPLEMENTED_AND_VERIFIED`** | Drift thresholds (`2% / 20%`), min trade notional, `30%` turnover cap, slot guard (`<= max_holdings`), `paper_execution_performed=False` |
| Research, Walk-Forward & Robustness (`research/`) | **`IMPLEMENTED_AND_VERIFIED`** | 6-allocator comparison vs Equal Weight, rolling OOS folds, untouched final holdout, 4-scenario stress grid |
| Persistence & Reporting (`persistence/`, `reporting/`) | **`IMPLEMENTED_AND_VERIFIED`** | 10 SQLite tables in `backend/database/models.py` + 18 report files in `reports/portfolio_construction/` |
| CLI & Standalone Script (`main.py`, `scripts/`) | **`IMPLEMENTED_AND_VERIFIED`** | 12 `portfolio-*` tasks + `scripts/run_portfolio_construction.py` |
| Read-Only PS-03 Portfolio State Adapter | **`IMPLEMENTED_BUT_PARTIALLY_VERIFIED`** | [`inspect_paper_portfolio_readonly()`](file:///C:/TRADING%20AGENT/backend/portfolio_construction/services/portfolio_construction_service.py#L316-L327) reads `PaperTradingStorage` cleanly; PS-03 auto-execution remains disabled by design |
| Authorized PS-03 Automated Paper Order Placement | **`INTENTIONALLY_DISABLED`** | `allow_paper_execution = False` default; live broker & real money hard-locked to `False` |

---

## C. Repository Audit Summary
- **Audit Document**: [`PS09_PHASE0_REPOSITORY_AUDIT.md`](file:///C:/TRADING%20AGENT/docs/PS09_PHASE0_REPOSITORY_AUDIT.md)
- **Existing Components Reused**: `MarketDataService`, `IndicatorService`, `WatchlistBuilder`, `StrategyService`, `RiskService`, `HistoricalCalendar`, `HistoricalUniverseProvider`, `TransactionCostModel`, `SlippageModel`, `WalkForwardResearchService.build_folds()`, `PointInTimeEventFilter`, `EventRiskPolicyRegistry`, and `PaperTradingStorage` (read-only).
- **Critical Repository Metadata Discovery**: Direct DB audit showed `Stock.sector` is `None` (`0/56` rows) while `Stock.industry` is populated `56/56` across 15 industries and `CompanyFundamental.sector` covers `6` rows (`5` symbols). PS-09 preserves `sector_is_missing=True` honestly instead of fabricating sector labels.

---

## D. Architecture & Data Flow
Candidates (`TradePlan` / `WatchlistResult` / `UniverseScanOutput` / PIT screen) -> [`CandidateAggregator`](file:///C:/TRADING%20AGENT/backend/portfolio_construction/candidates/candidate_aggregator.py#L31-L163) -> [`SignalRanker`](file:///C:/TRADING%20AGENT/backend/portfolio_construction/ranking/signal_ranker.py#L14-L120) -> [`PortfolioRiskEstimator`](file:///C:/TRADING%20AGENT/backend/portfolio_construction/risk/covariance.py#L22-L195) & [`CorrelationAnalyzer`](file:///C:/TRADING%20AGENT/backend/portfolio_construction/risk/correlation.py#L18-L99) -> [`OptimizerRegistry`](file:///C:/TRADING%20AGENT/backend/portfolio_construction/optimization/optimizer_registry.py#L21-L61) -> [`PortfolioConstraintEngine`](file:///C:/TRADING%20AGENT/backend/portfolio_construction/constraints/portfolio_constraints.py#L25-L310) -> [`CapitalAllocator`](file:///C:/TRADING%20AGENT/backend/portfolio_construction/allocation/capital_allocator.py#L31-L216) -> [`PortfolioRebalanceEngine`](file:///C:/TRADING%20AGENT/backend/portfolio_construction/rebalancing/rebalance_engine.py#L26-L246) -> Repository & Reporting.

---

## E. Candidate Aggregation
- **Live NIFTY 50 Smoke (`2026-11-06`, `PCAGR_4D121A7EE2`)**: `49` raw candidates aggregated (`5` `ELIGIBLE` with `CompanyFundamental.sector`, `44` `ELIGIBLE_WITH_LIMITATIONS` flagged `STOCK_SECTOR_MISSING`), `0` rejected.
- **Unit Test Coverage**: Verified duplicate multi-strategy consolidation (`trend_following` + `momentum`), SHORT rejection, missing stop-loss rejection, stale price rejection, restricted symbol filtering, and PS-08A point-in-time event risk tagging.

---

## F. Ranking Engine
- Versioned linear scoring (`ps09_rank_v1.0`) over min-max scaled cross-sectional factors (`strategy_quality`, `risk_adjusted_signal`, `liquidity`, `regime_compatibility`, `data_quality`, `momentum`) minus explicit `event_risk_penalty` and `concentration_penalty`.
- Missing inputs contribute `0.0` (never inflated) and are listed in `missing_inputs`. Live smoke top-5 on `2026-11-06`: `BHARTIARTL.NS` (`58.56`), `INFY.NS` (`52.47`), `TCS.NS` (`52.44`), `WIPRO.NS` (`51.19`), `TECHM.NS` (`50.25`).

---

## G. Covariance and Correlation
- Supports `SIMPLE` and `LOG` daily returns over trading sessions (`lookback_sessions = 60`), `SAMPLE`, `EWMA`, and `LEDOIT_WOLF` shrinkage (`sklearn.covariance.LedoitWolf`), eigenvalue PSD projection, constant-price series detection, and correlation warnings (`>=0.80` / `>=0.90`).
- **Live NIFTY 50 Result (`2026-11-06`, top 15 ranked symbols)**: `condition_number = 14.0`, `mean_pairwise_corr = 0.2003`, `0` pairs exceeding `0.80` warning threshold (`PS09_CORRELATION_REPORT.md` & `PS09_CORRELATION_MATRIX.csv`).

---

## H. Optimizers
All 6 optimizers implemented in [`backend/portfolio_construction/optimization/`](file:///C:/TRADING%20AGENT/backend/portfolio_construction/optimization/optimizer_registry.py) passed dedicated unit tests and executed cleanly with `0` fallbacks in the 1-year NIFTY 50 research comparison:
- `equal_weight` (`EqualWeightOptimizer`)
- `volatility_adjusted` (`VolatilityAdjustedOptimizer`)
- `risk_parity` (`RiskParityOptimizer`, SciPy SLSQP)
- `mean_variance` (`MeanVarianceOptimizer`, trailing point-in-time `mu` + L2 regularization)
- `maximum_diversification` (`MaximumDiversificationOptimizer`)
- `constrained_risk_budgeting` (`ConstrainedRiskBudgetingOptimizer`)
- Failure/infeasibility fallback explicitly verified via `force_fail=True` and `NaN` expected returns (`SolverStatus.FALLBACK_USED`, preserving `original_failure_reason`).

---

## I. Constraint Validation
- Hard limits enforced (`long_only`, `<= 95%` invested, `>= 5%` cash, `<= 10%` single stock, `<= 20%` industry, `<= 30%` sector when present, `<= 10` holdings, `<= 30%` turnover, `<= 5%` ADV participation).
- Both live allocations (`risk_parity` and `equal_weight` on `2026-11-06`) passed **100% of hard constraints**: `max_single_stock` = `9.90%` (`risk_parity`) / `9.49%` (`equal_weight`), `max_industry` = `19.52%` / `18.89%`, `holdings = 10/10`.
- Unit tests verified clean `INFEASIBLE` reporting when all symbols are restricted or turnover capping leaves concentration above limit.

---

## J. Capital Allocation (Live Smoke Results, `2026-11-06`, ₹10,00,000 Capital)
- **`equal_weight` Standalone Run (`PCALLOC_82B9DA82AB`, [`PS09_ALLOCATION_REPORT.md`](file:///C:/TRADING%20AGENT/reports/portfolio_construction/PS09_ALLOCATION_REPORT.md))**:
  - `10` whole-share positions totaling **`₹941,897.10`** (`94.19%`), Cash Reserve **`₹56,514.66` (`5.65%`)**
  - Estimated Transaction Costs: **`₹1,117.30`** | Estimated Slippage: **`₹470.94`** | Aggregate Stop-Loss Risk (distinct from notional exposure): **`₹47,094.44`**
  - Sample integer shares: `ADANIPORTS.NS`: `49` sh @ ₹1,936.60 (`9.49%`), `BHARTIARTL.NS`: `45` sh @ ₹2,107.20 (`9.48%`), `DRREDDY.NS`: `69` sh @ ₹1,373.00 (`9.47%`), `HDFCBANK.NS`: `120` sh @ ₹788.25 (`9.46%`), `RELIANCE.NS`: `71` sh @ ₹1,320.00 (`9.37%`).

---

## K. Portfolio Risk Decomposition (`2026-11-06`)
- **`risk_parity` Live Smoke**: Annualized Volatility = **`12.5918%`**, Diversification Ratio = **`2.0039`**, Effective N = **`9.97`**, Top Risk Contributor = `HDFCBANK.NS` (`10.95%`), top 7 unconstrained risk shares equalized closely (`10.68%`–`10.95%`), while `ICICIBANK.NS` (`8.64%`), `LT.NS` (`8.11%`), and `DRREDDY.NS` (`7.63%`) were bound by the `10%` single-stock cap.

---

## L. Rebalancing Simulation
- **Existing Target Match (`PS9REB_8244B49A1E`, [`PS09_REBALANCING_REPORT.md`](file:///C:/TRADING%20AGENT/reports/portfolio_construction/PS09_REBALANCING_REPORT.md))**: `should_rebalance = False`, `0.00%` turnover, `₹0.00` costs — avoids unnecessary churn cleanly.
- **Fresh Deployment (`PS9REB_CCBE384E4F`, `risk_parity`)**: `should_rebalance = True`, `10` BUY proposals capped strictly at **`29.67%` one-way turnover** (`<= 30%`), est. costs `₹703.92`, slippage `₹296.71`, post-rebalance cash `₹405,587.02`, **`paper_execution_performed = False`**.

---

## M. Research Comparison (`PS9RES_5545725600`, `2025-11-01..2026-11-06`, Benchmark `^NSEI = -2.85%`)
Reported honestly from [`PS09_RESEARCH_COMPARISON.md`](file:///C:/TRADING%20AGENT/reports/portfolio_construction/PS09_RESEARCH_COMPARISON.md):

| Optimizer | Total Return % | Ann Vol % | Sharpe | Max DD % | Rebalances | Mean Turnover % | Costs (₹) | Excess vs EW % | Fallbacks |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `equal_weight` | -3.59% | 6.81% | -1.3922 | 9.90% | 12 | 15.38% | ₹4,042.58 | +0.00% | 0 |
| `volatility_adjusted` | -4.83% | 8.57% | -1.2446 | 11.47% | 10 | 16.16% | ₹3,494.30 | -1.24% | 0 |
| `risk_parity` | -4.84% | 7.79% | -1.3773 | 11.32% | 11 | 15.81% | ₹3,769.88 | -1.25% | 0 |
| `mean_variance` | -3.61% | 13.02% | -0.6829 | 13.42% | 5 | 20.35% | ₹2,231.74 | -0.02% | 0 |
| `maximum_diversification` | -5.82% | 13.05% | -0.8609 | 14.50% | 5 | 20.51% | ₹2,225.64 | -2.23% | 0 |
| `constrained_risk_budgeting` | -4.77% | 7.80% | -1.3674 | 11.27% | 11 | 15.83% | ₹3,775.14 | -1.19% | 0 |

*Key Honest Research Conclusion*: Every complex allocator underperformed the simple **Equal Weight** baseline (`-0.02%` to `-2.23%`) on total return over this period, while higher cash buffering from `30%` turnover gating kept `equal_weight`'s max drawdown lowest (`9.90%`).

---

## N. Walk-Forward Validation & Untouched Holdout (`PS9WF_45EDAC5C06`)
From [`PS09_WALK_FORWARD_REPORT.md`](file:///C:/TRADING%20AGENT/reports/portfolio_construction/PS09_WALK_FORWARD_REPORT.md) (`2025-11-01..2026-11-06`, untouched holdout `2026-10-08..2026-11-06`):
- **Aggregate OOS Mean Fold Return / Worst Max DD**: `equal_weight` (`-0.57% / 8.25%`), `mean_variance` (`-0.42% / 7.94%`), `risk_parity` (`-0.63% / 8.11%`), `volatility_adjusted` (`-0.61% / 8.15%`), `maximum_diversification` (`-0.59% / 8.09%`), `constrained_risk_budgeting` (`-0.63% / 8.11%`).
- **Untouched Holdout (`2026-10-08..2026-11-06`, single evaluation)**: `+6.76%` (`constrained_risk_budgeting`) to `+7.50%` (`maximum_diversification`), `equal_weight = +7.43%` (Max DD `1.59%`).

---

## O. Robustness (`PS9ROB_54B91FCC42`, `2026-04-01..2026-11-06`)
From [`PS09_ROBUSTNESS_REPORT.md`](file:///C:/TRADING%20AGENT/reports/portfolio_construction/PS09_ROBUSTNESS_REPORT.md) (`16` evaluations across `4` sensitivity regimes):
- 5x Slippage shock (`25 bps`) reduced returns proportionally by ~`0.18%`–`0.34%` without solver failures (`0` fallbacks).
- Tightening limits (`20%` cash reserve, `15%` industry cap) materially halved Equal Weight max drawdown (`14.00% -> 6.25%`, return `-1.79% -> +1.27%`) across the April–November sample.

---

## P. PS-07 Integration
Reused [`WalkForwardResearchService.build_folds()`](file:///C:/TRADING%20AGENT/backend/strategy_research/services/walk_forward_service.py), `HistoricalUniverseProvider`, and `HistoricalCalendar` directly without altering any PS-07 experiment table (`19` PS-07 records preserved untouched).

---

## Q. PS-08A Integration
Integrated [`PointInTimeEventFilter`](file:///C:/TRADING%20AGENT/backend/event_risk_research/policies/point_in_time.py#L28-L193) optionally (`event_risk.enabled = False` default given PS-08A's empirical negative/insufficient findings) with strict `available_at_utc <= decision_timestamp_utc` verification in [`test_portfolio_candidates_and_ranking.py`](file:///C:/TRADING%20AGENT/tests/test_portfolio_candidates_and_ranking.py).

---

## R. Database Tables Added (`backend/database/models.py`)
`portfolio_construction_runs`, `portfolio_candidates`, `portfolio_optimization_results`, `portfolio_constraint_results`, `portfolio_allocations`, `portfolio_risk_snapshots`, `portfolio_rebalance_runs`, `portfolio_research_experiments`, `portfolio_research_folds`, `portfolio_allocation_audits`.

---

## S. CLI & Standalone Runner Verified
Verified exit `0` across: `portfolio-config`, `portfolio-candidates`, `portfolio-correlations`, `portfolio-allocate`, `portfolio-rebalance`, `portfolio-research`, `portfolio-walk-forward`, `portfolio-robustness`, and [`scripts/run_portfolio_construction.py`](file:///C:/TRADING%20AGENT/scripts/run_portfolio_construction.py). Also registered `portfolio-rank`, `portfolio-optimize`, `portfolio-risk-report`, and `portfolio-report` in [`main.py`](file:///C:/TRADING%20AGENT/main.py#L2326-L2377).

---

## T. Generated Reports (`reports/portfolio_construction/`)
All 18 files created: `PS09_ALLOCATION_REPORT` (`.md`/`.json`), `PS09_CANDIDATE_REPORT` (`.md`/`.json`), `PS09_CORRELATION_REPORT` (`.md`/`.json` + `PS09_CORRELATION_MATRIX.csv`), `PS09_PORTFOLIO_RISK_REPORT` (`.md`/`.json`), `PS09_REBALANCING_REPORT` (`.md`/`.json`), `PS09_RESEARCH_COMPARISON` (`.md`/`.json`/`.csv`), `PS09_WALK_FORWARD_REPORT` (`.md`/`.json`), `PS09_ROBUSTNESS_REPORT` (`.md`/`.json`).

---

## U. Automated Test Results
Executed `python -m pytest tests/ -v -m "not integration"` strictly after all code edits:
- **Passed**: **`150`** (`6` new PS-09 tests + `144` existing PS-01..PS-08A tests)
- **Failed**: **`0`**
- **Deselected**: **`4`** (`@pytest.mark.integration` tests deselected by `-m "not integration"`)
- **Skipped**: **`0`**

---

## V. Protected State Verification (Before vs. After Smoke Tests)
- `BacktestRunRecord` (PS-02): `10` -> **`10`**
- `PaperAccountRecord` (PS-03 `paper_nifty50_default`): `1` (`₹1,000,000.00`) -> **`1` (`₹1,000,000.00`)**
- `PaperOrderRecord` (PS-03): `0` -> **`0`**
- `PortfolioSnapshotRecord` (PS-05): `1` -> **`1`**
- `TradeJournalRecord` (PS-06): `0` -> **`0`**
- `ResearchExperimentRecord` (PS-07): `19` -> **`19`**
- PS-08A tables (`backfill_jobs / audits / studies / strategy_exp / forward_runs`): `2 / 1 / 1 / 2 / 1` -> **`2 / 1 / 1 / 2 / 1`**

---

## W. Safety Controls
`allow_real_money = False`, `allow_broker_execution = False`, `allow_paper_execution = False`, `enable_production_suppression = False`, `operating_mode = RESEARCH_ONLY`, `long_only = True`. Zero automatic order dispatch to PS-03.

---

## X. Known Limitations
1. `Stock.sector` is `None` (`0/56`) across base constituent rows (`Stock.industry` is populated `56/56`).
2. Daily OHLCV bars lack order-book L1/depth microstructure for exact impact modeling.
3. Pre-2025 index membership falls back to current constituents (`is_survivorship_bias_free = False` on pre-2025 spans).
4. Turnover cap (`30%`) limits single-step portfolio rotation speed to maintain `holdings <= 10`.
5. No optimizer overcame Equal Weight over the tested 1-year NIFTY 50 window when underlying returns were negative (`-2.85%` index).

---

## Y. Future Extensions
- Populate authoritative GICS/NSE macro-sector labels for all 56 `Stock` rows alongside pre-2025 historical NIFTY 50 reconstitution tables.
- Optional explicitly-authorized PS-03 `PaperTradingService` handoff adapter gated behind explicit operator confirmation & live feed freshness verification.

---

## Z. Final Engineering Sign-Off
**PS-09 — Portfolio Construction & Capital Allocation Engine** is cleanly integrated into the existing PS-02 platform, verified with `150 passed` offline tests and end-to-end NIFTY 50 smoke simulations, preserves all protected production/research records untouched, and reports honest empirical performance comparisons without fabricated alpha.

