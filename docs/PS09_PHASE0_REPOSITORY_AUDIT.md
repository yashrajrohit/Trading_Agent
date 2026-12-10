# PS-09 — Phase 0: Baseline Repository Audit

## 1. Existing Architecture Overview
The PS-02 Quantitative Paper Trading Platform (`C:/TRADING AGENT/`) is a layered SQLite + Parquet local Python platform (`Python 3.11.9`, `SQLAlchemy`, `Pydantic v2`, `NumPy 2.4.6`, `pandas 3.0.5`, `SciPy 1.17.1`, `scikit-learn 1.9.0`):
- **Market Data & Indicators**: [`MarketDataService`](file:///C:/TRADING%20AGENT/backend/data_engine/data_service.py) (local `5y` Parquet bars + SQLite metadata + `^NSEI` benchmark) & [`IndicatorService`](file:///C:/TRADING%20AGENT/backend/indicators/indicator_service.py).
- **Opportunity & Signal Generation**: [`ScannerService`](file:///C:/TRADING%20AGENT/backend/stock_scanner/scanner_service.py), [`WatchlistBuilder`](file:///C:/TRADING%20AGENT/backend/watchlist/watchlist_builder.py), [`StrategyService`](file:///C:/TRADING%20AGENT/backend/strategy/strategy_service.py) (5 independent plugins: `trend_following`, `momentum`, `breakout`, `pullback`, `mean_reversion`).
- **Risk, Backtesting & Execution**: [`RiskService`](file:///C:/TRADING%20AGENT/backend/risk/risk_service.py) / [`RiskEngine`](file:///C:/TRADING%20AGENT/backend/risk/risk_engine.py), [`TradingOrchestrator`](file:///C:/TRADING%20AGENT/backend/trading/trading_orchestrator.py), [`BacktestService`](file:///C:/TRADING%20AGENT/backend/backtesting/backtest_service.py) / [`BacktestEngine`](file:///C:/TRADING%20AGENT/backend/backtesting/engine/backtest_engine.py), and [`PaperTradingService`](file:///C:/TRADING%20AGENT/backend/paper_trading/services/paper_trading_service.py) (`MockBroker`).
- **Observability, Research & Event Risk**: [`PortfolioMonitoringService`](file:///C:/TRADING%20AGENT/backend/portfolio_monitoring/services/portfolio_monitoring_service.py) (PS-05), Trade Journal (PS-06), [`StrategyResearchService`](file:///C:/TRADING%20AGENT/backend/strategy_research/services/research_service.py) (PS-07), and [`EventRiskResearchService`](file:///C:/TRADING%20AGENT/backend/event_risk_research/services/event_risk_research_service.py) (PS-08A).

---

## 2. Existing Trade-Plan & Signal Interfaces
- [`StrategyService`](file:///C:/TRADING%20AGENT/backend/strategy/strategy_service.py#L33-L201) communicates via [`WatchlistResult`](file:///C:/TRADING%20AGENT/backend/watchlist/schemas/watchlist_schema.py), [`MarketContext`](file:///C:/TRADING%20AGENT/backend/strategy/schemas/strategy_schema.py), `StrategySignal`, and [`TradePlan`](file:///C:/TRADING%20AGENT/backend/strategy/schemas/trade_plan_schema.py#L22-L71).
- `TradePlan` exposes: `trade_plan_id`, `signal_id`, `watchlist_id`, `symbol`, `sector`, `sector_is_missing`, `strategy_id`, `direction` (`TradeDirection`), `entry_price`, `stop_loss`, `target_price`, `risk_per_share`, `reward_risk_ratio`, `quantity`, `capital_required`, `holding_period_estimate`, `market_regime`, `watchlist_score`, `signal_strength`, `confidence`, `trading_date`, `plan_status` (`PlanStatus`).
- [`ScannerService`](file:///C:/TRADING%20AGENT/backend/stock_scanner/scanner_service.py#L35-L277) outputs `UniverseScanOutput` (`StockScanResult` scores, liquidity, trend/momentum/volatility factor scores) usable when raw watchlist/trade-plan inputs are supplemented or tested.

---

## 3. Existing Risk-Management Interfaces
- [`RiskService`](file:///C:/TRADING%20AGENT/backend/risk/risk_service.py#L25-L114) wraps `RiskEngine` and `DrawdownMonitor` (`evaluate_single_plan`, `evaluate_batch`) against [`RiskConfig`](file:///C:/TRADING%20AGENT/backend/risk/risk_config.py#L15-L112).
- Default `BALANCED` constraints in `RiskConfig`: `starting_paper_capital = 1,000,000.0`, `max_risk_per_trade_pct = 0.5%`, `max_daily_loss_pct = 2.0%`, `max_portfolio_exposure_pct = 80.0%`, `max_single_position_pct = 15.0%`, `max_open_positions = 10`, `min_reward_risk_ratio = 1.5`, `max_stop_distance_pct = 8.0%`, `missing_sector_policy = "ALLOW_WITH_WARNING"`.
- PS-09 must **reuse** `RiskService` for trade-level stop-loss risk checks rather than reimplementing trade-level risk rules.

---

## 4. Existing Portfolio-Monitoring Interfaces (PS-05)
- [`PortfolioMonitoringService`](file:///C:/TRADING%20AGENT/backend/portfolio_monitoring/services/portfolio_monitoring_service.py#L49-L348) (`run_monitoring_cycle`, `PortfolioStateService`, `ValuationService`, `ExposureAnalyzer`, `ConcentrationAnalyzer`) reads PS-03 `PaperAccount` / `PaperPosition` ledgers strictly read-only without mutating accounting authority.
- Current PS-03 paper account: `PACC_papernif_6575AC` (`paper_nifty50_default`, `₹1,000,000.00` cash, `0` open positions, `SIGNAL_ONLY`).

---

## 5. Existing Market-Data Interfaces
- `MarketDataService`: `get_active_symbols()`, `get_constituents(index_name)`, `get_historical_prices(symbol, start_date, end_date)`, `get_multiple_historical_prices(symbols, end_date)`, `get_benchmark_data(start_date, end_date)`, all backed locally by `data/prices/` and `data/benchmarks/` with no forced network calls.

---

## 6. Existing Historical Universe & Calendar Interfaces
- [`HistoricalUniverseProvider`](file:///C:/TRADING%20AGENT/backend/backtesting/data/historical_universe.py#L16-L145) (`POINT_IN_TIME`, `CURRENT_UNIVERSE`, `CUSTOM`, `is_survivorship_bias_free` tracking).
- [`HistoricalCalendar`](file:///C:/TRADING%20AGENT/backend/backtesting/data/historical_calendar.py#L14-L80) (`build_trading_dates` via observed `^NSEI` sessions and NSE holidays via `is_trading_day`).

---

## 7. Existing Strategy Research & Event-Risk Interfaces
- PS-07 [`StrategyResearchService`](file:///C:/TRADING%20AGENT/backend/strategy_research/services/research_service.py#L47-L469): `WalkForwardResearchService.build_folds()`, `StatisticalValidationService.validate_trade_pnls()` (IID & Circular Block Bootstrap, Wilson CIs), `ExperimentService`, and `ResearchDataValidator`.
- PS-08A [`PointInTimeEventFilter`](file:///C:/TRADING%20AGENT/backend/event_risk_research/policies/point_in_time.py#L28-L193) and `EventRiskPolicyRegistry` (`POL_A_CONTROL_NONE`..`POL_F_COMBINED_RISK`) enforcing `available_at_utc <= decision_timestamp_utc`. Note PS-08A empirically observed negative/insufficient benefit for tested policies (`REJECTED_NEGATIVE_IMPACT` / `INSUFFICIENT_EVIDENCE`), so event-risk penalties in PS-09 must be optional, configurable, and never suppress production trading.

---

## 8. Existing Paper-Trading Interfaces (PS-03)
- [`PaperAccountService`](file:///C:/TRADING%20AGENT/backend/paper_trading/services/paper_trading_service.py#L29-L81) and `PaperTradingService` expose account resolution (`paper_nifty50_default`), cash/position inspection (`PaperTradingStorage`), and simulated order submission (explicit opt-in only; NEVER invoked by PS-09 research runs).
- PS-02 cost models directly reusable: [`TransactionCostModel`](file:///C:/TRADING%20AGENT/backend/backtesting/execution/transaction_cost_model.py#L11-L55) (`TransactionCostConfig` — `NSE_CASH_DELIVERY_2025_EST`: STT `0.10%` buy/sell, NSE txn `0.00297%`, SEBI `0.0001%`, stamp duty `0.015%` buy, GST `18%` on services) and [`SlippageModel`](file:///C:/TRADING%20AGENT/backend/backtesting/execution/slippage_model.py#L10-L60).

---

## 9. Sector & Industry Metadata Availability (Empirical Finding)
Direct inspection of `data/market_data.db` revealed:
- `Stock` table (`56` active symbols): **`0/56` have `Stock.sector` populated (`None`)**, whereas **`56/56` have `Stock.industry` populated** across `15` classifications (`Financial Services`: 13, `Automobile and Auto Components`: 7, `Information Technology`: 5, `Healthcare`: 5, `Fast Moving Consumer Goods`: 5, `Oil, Gas & Consumable Fuels`: 4, `Metals & Mining`: 4, etc.).
- `CompanyFundamental` table (`6` cached rows covering 5 symbols: `RELIANCE.NS`, `TCS.NS`, `INFY.NS`, `HDFCBANK.NS`, `ICICIBANK.NS`) contains `sector` and granular sub-`industry`.
- **Implication**: PS-09 must **never fabricate missing `sector` values** (`sector_is_missing = True` flag preserved cleanly); `max_industry_weight` enforces cleanly across `Stock.industry` (`56/56`), while `max_sector_weight` applies when authoritative `sector` (or explicitly configured industry-proxy mode) is available, logging `SECTOR_METADATA_SPARSE` transparently.

---

## 10. Existing Database & Persistence Conventions
- SQLAlchemy ORM declarative models in [`backend/database/models.py`](file:///C:/TRADING%20AGENT/backend/database/models.py), initialized automatically via `init_db()` (`Base.metadata.create_all(bind=engine)`), context-managed transactional `get_db_session()` with SQLite WAL mode and foreign keys ON.
- Repository classes store indexed query columns plus full canonical Pydantic payload JSON (`*_json`) for deterministic reconstruction.

---

## 11. Existing Reporting Conventions
- Global directory settings managed in [`Settings`](file:///C:/TRADING%20AGENT/backend/config/settings.py#L60-L79). PS-09 will register `portfolio_construction_dir: Path = BASE_DIR / "reports" / "portfolio_construction"`.
- Standard triad export: human-readable `.md`, machine-readable `.json`, and tabular `.csv` matrices.

---

## 12. Existing Testing Conventions
- Isolated `pytest` fixtures monkeypatching `get_db_session`, `engine`, and `SessionLocal` onto `tmp_path` SQLite DBs + injected stub `MarketDataService` data so offline suites (`pytest -m "not integration"`) never mutate `data/market_data.db` (`144 passed, 4 deselected` pre-PS-09).

---

## 13. Duplication Risks Identified
- **Risk**: Reimplementing transaction cost formulas, slippage, RiskEngine trade validation, backtest loop, or MockBroker order storage.
- **Mitigation**: Directly wrap `TransactionCostModel`, `SlippageModel`, `RiskService`, `HistoricalCalendar`, `HistoricalUniverseProvider`, `WalkForwardResearchService`, `StatisticalValidationService`, `PointInTimeEventFilter`, and `PaperTradingStorage` (read-only).

---

## 14. Integration Risks & Missing Data Limitations
1. **No Intraday / L1 Depth Data**: Daily EOD OHLCV limits slippage precision and requires approximate participation estimates marked as research estimates.
2. **Pre-2025 Survivorship Bias**: Current `index_membership` lags historical NIFTY 50 churn pre-2025; `PortfolioResearch` must preserve `is_survivorship_bias_free` metadata honestly.
3. **Sparse `Stock.sector`**: `56/56` stocks lack `Stock.sector` (while `Stock.industry` is complete); constraints must handle missing sectors cleanly rather than failing all candidates or silently bypassing limits without warnings.
4. **Negative Baseline Strategy Expectancy**: PS-02 single strategies (`trend_following`, etc.) exhibited negative P&L in recent short windows; PS-09 optimization cannot manufacture alpha out of negative-expectancy signals and must report comparisons vs `Equal Weight` honestly.

---

## 15. Mandatory Reuse Matrix

| PS-09 Requirement | Existing Component Inspected | Reuse Strategy | New Implementation Required |
|---|---|---|---|
| Candidate signals | `WatchlistBuilder`, `StrategyService`, `ScannerService`, `TradePlan` | **Reuse** | `CandidateAdapter` & `CandidateAggregator` |
| Market prices & historical returns | `MarketDataService` | **Reuse** (`get_multiple_historical_prices`, `get_benchmark_data`) | Return/window slicing helpers |
| Trade-level risk | `RiskService`, `RiskConfig` | **Reuse** (`evaluate_single_plan`) | Portfolio-level sizing & constraint coordinator |
| Existing portfolio state | PS-03 `PaperTradingStorage`, PS-05 `PortfolioMonitoringService` | **Read-only adapter** | Minimal read-only snapshot extractor |
| Costs & slippage | `TransactionCostModel`, `SlippageModel`, `TransactionCostConfig` | **Reuse directly** | Rebalance cost aggregator & ADV participation calculator |
| Event risk | PS-08A `PointInTimeEventFilter`, `EventRiskPolicyRegistry` | **Reuse optional point-in-time outputs** | Policy-tagged candidate risk annotation |
| Walk-forward & stats | PS-07 `WalkForwardResearchService`, `StatisticalValidationService`, `HistoricalCalendar`, `HistoricalUniverseProvider` | **Reuse directly** | Portfolio-level walk-forward simulator & optimizer comparison runner |
| Paper order execution | PS-03 `MockBroker` / `PaperTradingService` | **Explicit paper-only opt-in** (disabled in research) | Disabled by default (`allow_paper_execution=False`) |

