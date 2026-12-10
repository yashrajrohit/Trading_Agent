# PS-11 Phase 0 — Complete Repository Audit

**Project Root:** `C:/TRADING AGENT/`  
**Audit Timestamp:** `2026-11-12T01:04:00+05:30`  
**Target Subsystem:** `PS-11 — Quantitative Strategy Intelligence & Adaptive Allocation Engine`

---

## 1. Existing Strategy Infrastructure (`PS-02` & `PS-07`)
- **Plugin Registry (`PS-02`)**: [`StrategyRegistry`](file:///C:/TRADING AGENT/backend/strategy/registry/strategy_registry.py#L15-L70) (`create_default_registry()`) registers 5 strategy plugins in `backend/strategy/strategies/`:
  1. `trend_following` (`v1.0.0`)
  2. `momentum` (`v1.0.0`)
  3. `breakout` (`v1.0.0`)
  4. `pullback` (`v1.0.0`)
  5. `mean_reversion` (`v1.0.0`)
- **Regime Matrix Configuration**: [`StrategyConfig`](file:///C:/TRADING AGENT/backend/strategy/strategy_config.py#L37-L95) defines preferred/restricted strategies across `BULLISH`, `BEARISH`, `SIDEWAYS`, `MIXED`, and `HIGH_VOLATILITY` regimes (`mean_reversion` is restricted in every regime except `SIDEWAYS`).
- **Research Registry (`PS-07`)**: [`StrategyResearchRegistryService`](file:///C:/TRADING AGENT/backend/strategy_research/services/strategy_registry_service.py#L20-L120) tracks immutable `StrategyResearchVersionRecord` entries (`5` stored rows: `SVER_TREND_FO_76BACD05A9`, `SVER_MOMENTUM_B45ADD7A05`, `SVER_BREAKOUT_C92B66CB19`, `SVER_PULLBACK_5EF2E50648`, `SVER_MEAN_REV_55F50C79C4`).

---

## 2. Available Historical Strategy Data in `data/market_data.db`
Live database inspection established:
- **Benchmark & OHLCV Universe**: `^NSEI` covers `1,236` trading sessions (`2021-11-08` to `2026-11-06`). Current NIFTY 50 has `49` active liquid constituents plus `TMPV.NS` flagged `INSUFFICIENT_DATA` / inactive (explicitly non-survivorship-free without point-in-time constituent history).
- **PS-02 Persisted Single-Strategy Backtests (`2026-01-01`..`2026-10-31`, `203` daily snapshots each)**:
  - `trend_following` (`BT_20260101_20261031_40c9bb0a`): `-2.26%`, Sharpe `-1.663`, `56` trades
  - `momentum` (`BT_20260101_20261031_3cf679a1`): `-6.32%`, Sharpe `-1.598`, `88` trades
  - `breakout` (`BT_20260101_20261031_cf483f13`): `-10.46%`, Sharpe `-2.775`, `81` trades
  - `pullback` (`BT_20260101_20261031_99ee2c7f`): `-2.34%`, Sharpe `-1.098`, `96` trades
  - `mean_reversion` (`BT_20260101_20261031_4b7dccf9`): `0.0%`, Sharpe `None`, `0` trades (inactive / zero triggers due to regime restriction matrix)
- **PS-07 Research Coverage Gap**: `19` experiments exist in `research_experiments`, heavily concentrated on `trend_following` (`15`), with `2` short experiments on `breakout` and `mean_reversion` (`2026-07-01..2026-08-05`) and `0` persisted PS-07 experiments on `momentum` and `pullback`. Two `StrategyPromotionRecord` rows exist (`PROM_BEEAD53484` `INSUFFICIENT_EVIDENCE`, `PROM_4D43044583` `RESEARCH_ONLY`; both `manual_review_approved = False`).

**Audit Implication**: PS-11 must NOT assume all 5 strategies already possess complete historical PS-07 validation records. Missing statistical, robustness, or walk-forward evidence must remain explicitly flagged (`INSUFFICIENT_EVIDENCE` / `ELIGIBLE_WITH_LIMITATIONS` / `RESEARCH_ONLY`), never silently imputed as zero or promoted.

---

## 3. Portfolio Construction (`PS-09`)
- Facade [`PortfolioConstructionService`](file:///C:/TRADING AGENT/backend/portfolio_construction/services/portfolio_construction_service.py#L50-L100) provides:
  - [`PortfolioRiskEstimator`](file:///C:/TRADING AGENT/backend/portfolio_construction/risk/covariance.py#L20-L170) (`SAMPLE`, `EWMA`, `LEDOIT_WOLF`, PSD projection)
  - [`CorrelationAnalyzer`](file:///C:/TRADING AGENT/backend/portfolio_construction/risk/correlation.py#L17-L65) & [`compute_risk_contributions`](file:///C:/TRADING AGENT/backend/portfolio_construction/risk/risk_contribution.py)
  - [`OptimizerRegistry`](file:///C:/TRADING AGENT/backend/portfolio_construction/optimization/optimizer_registry.py#L25-L77) (`equal_weight`, `volatility_adjusted`, `risk_parity`, `mean_variance`, `maximum_diversification`, `constrained_risk_budgeting` with explicit `FALLBACK_USED` provenance)
- PS-09 has `2` persisted runs in `portfolio_construction_runs`. PS-11 will reuse PS-09's covariance PSD projection, correlation clusters, risk contributions, and `OptimizerRegistry` at the strategy-weight layer (as `PortfolioCandidate` adapters) without rewriting optimization math.

---

## 4. Execution Research (`PS-10`)
- [`ExecutionResearchService`](file:///C:/TRADING AGENT/backend/execution_research/services/execution_research_service.py) provides `TransactionCostAnalyzer`, `SlippageAnalyzer`, `LiquidityAnalyzer`, `StrategyExecutionResearchService`, and `PortfolioExecutionCapacityAnalyzer` (`3` experiments persisted).
- Key PS-10 findings preserved in PS-11: NSE cash-equity delivery baseline cost averages `~16.13 bps` one-way (`~32+ bps` round-trip before market impact); strategies can turn from positive gross to `UNPROFITABLE_AFTER_COSTS` under realistic costs/slippage (`POL_B_CONSERVATIVE_SLIPPAGE`); `enable_intraday_microstructure` remains `False`.

---

## 5. Monitoring (`PS-05`), Regime (`MarketRegimeDetector`) & Events (`PS-08A`)
- **Monitoring (`PS-05`)**: [`PortfolioMonitoringService`](file:///C:/TRADING AGENT/backend/portfolio_monitoring/services/portfolio_monitoring_service.py#L49-L80) provides read-only `PortfolioSnapshotRecord` (`1` row), drawdown, exposure, concentration, and risk utilization (`backend/portfolio_monitoring/`).
- **Regime Detection (`PS-02` / `PS-07`)**: [`MarketRegimeDetector`](file:///C:/TRADING AGENT/backend/watchlist/market_regime.py#L24-L100) classifies `BULLISH`, `BEARISH`, `SIDEWAYS`, `MIXED`, `HIGH_VOLATILITY`, `UNKNOWN` strictly point-in-time from `^NSEI` and constituent breadth; [`MarketRegimeResearchService`](file:///C:/TRADING AGENT/backend/strategy_research/services/regime_analysis_service.py#L22-L100) aggregates per-regime trade breakdowns.
- **Event Risk (`PS-08A`)**: [`PointInTimeEventFilter`](file:///C:/TRADING AGENT/backend/event_risk_research/policies/point_in_time.py#L28-L95) strictly enforces `available_at_utc <= decision_timestamp_utc` over `2` persisted experiments.

---

## 6. Required Reuse Matrix & Integration Risks

| Requirement | Existing Subsystem | PS-11 Action |
|---|---|---|
| Strategy registry & configs | `PS-02 StrategyRegistry`, `PS-07 StrategyResearchRegistryService` | **Reuse read-only** |
| Historical research evidence | `PS-07 ResearchRepository`, `StatisticalValidationService`, `StrategyPromotionService` | **Reuse read-only + flag missing** |
| Strategy return / backtest generation | `PS-02 BacktestService(save=False)` & stored `BacktestSnapshotRecord`/`BacktestTradeRecord` | **Reuse read-only (zero duplicate engine)** |
| Walk-forward date splits | `PS-07 WalkForwardResearchService.build_folds` | **Reuse** |
| Covariance, correlation & optimizers | `PS-09 PortfolioRiskEstimator`, `CorrelationAnalyzer`, `OptimizerRegistry` | **Reuse directly on strategy series** |
| Execution costs & capacity | `PS-10 ExecutionResearchService`, `TransactionCostAnalyzer`, `LiquidityAnalyzer`, `StrategyExecutionResearchService` | **Reuse** |
| Regime detection | `PS-02 MarketRegimeDetector` & `PS-02 BacktestResult.regime_breakdowns` | **Reuse point-in-time** |
| Event-risk filtering | `PS-08A PointInTimeEventFilter` | **Reuse (`available_at_utc <= decision_timestamp_utc`)** |
| Portfolio monitoring | `PS-05 PortfolioMonitoringService` / `PortfolioSnapshotRecord` | **Read-only inspection only** |

### Identified Risks
1. **Zero-trade / Inactive strategies (`mean_reversion`)**: Treating flat `0.0` daily returns as zero-volatility risk-free diversification distorts inverse-volatility or correlation matrices. PS-11 explicitly excludes zero-variance/zero-trade strategies from risk-parity/correlation optimization (`INSUFFICIENT_EVIDENCE` / `INACTIVE`) rather than attributing diversification credit.
2. **Short/Missing PS-07 experiments**: `momentum` and `pullback` lack stored PS-07 statistical/robustness records in SQLite (`0` experiments). PS-11 must synthesize point-in-time performance from synchronized backtests (`save=False`) or stored `BacktestSnapshotRecord` runs while transparently penalizing unvalidated PS-07 status.
3. **Survivorship**: Current DB stores current NIFTY 50 constituents (`TMPV.NS` inactive); PS-11 must propagate `is_survivorship_bias_free = False` into every experiment and report.
4. **Upstream DB Isolation**: Running PS-11 experiments must pass `save=False` to `BacktestService`, never call PS-03 `MockBroker.submit_order`, never overwrite PS-09 `portfolio_construction_runs`, and write only to dedicated `strategy_intelligence_*` tables.

