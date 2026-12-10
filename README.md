# NIFTY 50 Market Data & Technical Indicators Engine

A production-grade, modular, and mathematically verified Quantitative Infrastructure Engine for an AI-powered Agentic Paper-Trading System focused on Indian equities (NSE).

The engine consists of two integrated subsystems:
1. **Market Data Engine**: Single source of truth for stock constituent management, historical OHLCV data, company fundamentals, and financial statements.
2. **Technical Indicators Engine**: Fully vectorized, backtesting-safe indicator calculation, mathematical validation, and atomic Parquet persistence.

The subsystems feed clean quantitative features to our specialized AI trading agents:
- **Market Regime Agent**
- **Technical Analysis Agent**
- **Fundamental Analysis Agent**
- **News Intelligence Agent**
- **Strategy & Trade Planning Agent**
- **Portfolio Monitoring & Reflection Agent**

---

## 1. Technical Indicators Engine Architecture

- **Price-Adjustment Consistency**: Supports a split/dividend-adjusted price basis (`price_basis="adjusted"`), scaling Open, High, and Low by $(AdjClose / Close)$ so all OHLC series, moving averages, True Ranges, and Bollinger Bands remain mathematically consistent without artificial corporate-action jumps.
- **Strict Lookahead Bias Prevention**: Indicators at date $T$ exclusively consume information $\le T$.
  - Rolling windows strictly use past observations (no centered windows).
  - Relative Volume strictly excludes the current session from its historical baseline:
    $$\text{Relative Volume}_t = \frac{\text{Volume}_t}{\text{Volume}_{t-1\dots t-20}}$$
  - MACD Bullish/Bearish Crossovers trigger on the exact single transition candle.
  - Benchmark-relative strength uses strictly matched trading dates via inner join with zero forward-fill.
- **Warm-Up Period & NaN Preservation**: Undefined observations prior to required warm-up periods remain `NaN/null`. Missing values are never converted to zero.
- **Atomic Parquet Persistence**: Time-series indicator bars are stored in `data/indicators/<SYMBOL>.parquet` with atomic `.tmp` swap and snappy compression.
- **Configuration Versioning**: Every calculation embeds an SHA-256 configuration hash. Changing indicator parameters (e.g. RSI from 14 to 21) prevents accidental mixing and triggers safe recalculation.
- **Incremental Synchronization**: When new daily candles arrive, the engine loads only the necessary warm-up buffer (~300 sessions), recalculates recent bars, and merges deduplicating by date.

---

## 2. Implemented Indicators & Formulas

| Category | Indicator | Parameters | Formula / Smoothing |
| :--- | :--- | :--- | :--- |
| **Trend** | SMA 20, 50, 200 | $n \in \{20, 50, 200\}$ | $\text{SMA}_n = \frac{1}{n} \sum_{i=0}^{n-1} \text{Close}_{t-i}$ |
| **Trend** | EMA 20, 50 | $n \in \{20, 50\}$ | $\alpha = \frac{2}{n+1}$, $\text{EMA}_t = \alpha \text{Close}_t + (1-\alpha) \text{EMA}_{t-1}$ |
| **Trend** | Regime Classifier | Multi-tier | `STRONG_BULLISH`, `BULLISH`, `NEUTRAL`, `BEARISH`, `STRONG_BEARISH` |
| **Momentum** | RSI 14 | 14 periods | Wilder's Smoothing: $\text{AvgGain}_t = \frac{\text{AvgGain}_{t-1} \cdot 13 + \text{Gain}_t}{14}$, $\text{RS} = \frac{\text{AvgGain}}{\text{AvgLoss}}$ |
| **Momentum** | MACD (12, 26, 9) | Fast 12, Slow 26, Signal 9 | $\text{MACD} = \text{EMA}_{12} - \text{EMA}_{26}$, $\text{Signal} = \text{EMA}_9(\text{MACD})$, $\text{Hist} = \text{MACD} - \text{Signal}$ |
| **Momentum** | Crossovers | Single-bar transition | `macd_bullish_crossover`, `macd_bearish_crossover` |
| **Momentum** | ROC 10, 20 | $n \in \{10, 20\}$ | $\text{ROC}_n = \frac{\text{Close}_t - \text{Close}_{t-n}}{\text{Close}_{t-n}} \times 100$ |
| **Volatility** | ATR 14 | 14 periods | Wilder's Smoothing of $\text{TR} = \max(H-L, \|H-C_{t-1}\|, \|L-C_{t-1}\|)$ |
| **Volatility** | Bollinger Bands | 20 SMA, $\pm 2\sigma$ | $\text{Upper} = \mu + 2\sigma$, $\text{Lower} = \mu - 2\sigma$, $\text{BW} = \frac{\text{Upper}-\text{Lower}}{\mu} \times 100$, $\%B = \frac{C-\text{Lower}}{\text{Upper}-\text{Lower}}$ |
| **Volatility** | Historical Vol. | 20 sessions | Annualized daily log returns: $\text{std}(\ln(C_t/C_{t-1})) \times \sqrt{252} \times 100$ |
| **Volume** | Volume SMA 20 | 20 periods | $\text{SMA}_{20}(\text{Volume})$ |
| **Volume** | Relative Volume | 20 periods (shifted) | $\frac{\text{Volume}_t}{\text{SMA}_{20}(\text{Volume}_{t-1})}$ |
| **Volume** | Volume Classification| Thresholds: 1.5x / 0.7x | `HIGH_VOLUME`, `NORMAL_VOLUME`, `LOW_VOLUME`, `INSUFFICIENT_DATA` |
| **Volume** | Volume-Price Confirm | 4 combinations | `price_up_volume_up`, `price_down_volume_up`, etc. |
| **Performance**| Session Returns | 1d, 1w, 1m, 3m, 6m, 1y | Trading sessions: 1, 5, 21, 63, 126, 252 sessions |
| **Performance**| Relative Strength | 20d, 60d, 120d vs ^NSEI | $\text{StockReturn}_n - \text{BenchmarkReturn}_n$ (Strict Date Aligned) |

---

## 3. Project Directory Structure

```
c:\TRADING AGENT\
│
├── backend/
│   ├── config/
│   │   ├── settings.py                       # Pydantic global configuration
│   │   └── stock_universe.py                 # Universe definitions, snapshots, symbol mapping
│   │
│   ├── data_engine/
│   │   ├── universe_manager.py               # Official NSE constituent sync
│   │   ├── price_collector.py                # Multi-ticker daily OHLCV downloader
│   │   ├── fundamental_collector.py          # Corporate fundamentals & valuation multiples
│   │   ├── financial_statement_collector.py  # Annual & quarterly financial statements
│   │   ├── data_validator.py                 # Market data quality engine
│   │   ├── data_normalizer.py                # MultiIndex & JSON normalizer
│   │   ├── data_storage.py                   # Atomic Parquet & SQLite persistence engine
│   │   ├── data_scheduler.py                 # APScheduler (Asia/Kolkata timezone)
│   │   ├── data_freshness.py                 # Exchange calendar & freshness manager
│   │   └── data_service.py                   # Central MarketDataService public interface
│   │
│   ├── indicators/
│   │   ├── indicator_config.py               # Central indicator configuration & hash versioning
│   │   ├── indicator_registry.py             # Minimum observation catalog & indicator metadata
│   │   ├── trend.py                          # SMA, EMA, and trend classification rules
│   │   ├── momentum.py                       # Wilder RSI 14, MACD (12,26,9), and ROC
│   │   ├── volatility.py                     # Wilder ATR 14, Bollinger Bands, and Hist Vol
│   │   ├── volume.py                         # Relative Volume (baseline shifted) & confirmations
│   │   ├── performance.py                    # Session returns & Benchmark relative performance
│   │   ├── indicator_validator.py            # Mathematical bounds & identity validator
│   │   ├── indicator_storage.py              # Atomic Parquet indicator storage
│   │   ├── indicator_calculator.py           # Orchestration & incremental calculation engine
│   │   └── indicator_service.py              # Public query & execution interface
│   │
│   ├── database/
│   │   ├── connection.py                     # SQLite engine with WAL mode and PRAGMA foreign keys
│   │   ├── models.py                         # 8 SQLAlchemy models
│   │   └── repositories.py                   # Transactional DAO repositories
│   │
│   ├── schemas/
│   │   ├── price_schema.py                   # Price Pydantic schemas
│   │   ├── fundamental_schema.py             # Fundamental metrics schemas
│   │   ├── company_schema.py                 # Stock & membership schemas
│   │   └── indicator_schema.py               # Standardized technical indicator schemas
│   │
│   ├── utils/
│   │   ├── logger.py                         # Structured rotating file & console logger
│   │   ├── retry.py                          # Exponential backoff retry with jitter
│   │   └── helpers.py                        # IST calendar, trading days, atomic file writes
│   │
│   ├── data/
│   │   ├── prices/                           # <SYMBOL>.parquet historical daily prices
│   │   ├── benchmarks/                       # INDEX_NSEI.parquet historical benchmark prices
│   │   └── indicators/                       # <SYMBOL>.parquet calculated technical indicators
│   │
├── scripts/
│   ├── initialize_database.py                # Database initialization & constituent seeding
│   ├── fetch_all_data.py                     # Batch market data ingestion
│   ├── update_prices.py                      # Incremental price updater
│   ├── update_fundamentals.py                # Corporate fundamentals updater
│   └── calculate_indicators.py               # Batch indicator calculation script
│
├── tests/
│   ├── test_universe.py                      # Universe loading tests
│   ├── test_price_collector.py               # Price collection & MultiIndex tests
│   ├── test_fundamental_collector.py         # Fundamentals & None preservation tests
│   ├── test_data_validator.py                # OHLC sanity tests
│   ├── test_storage.py                       # SQLite & Parquet atomic tests
│   ├── test_data_service.py                  # Local-first data service tests
│   ├── test_trend.py                         # SMA, EMA & trend classification tests
│   ├── test_momentum.py                      # RSI Wilder smoothing, MACD crossover & ROC tests
│   ├── test_volatility.py                    # ATR Wilder smoothing & Bollinger Band tests
│   ├── test_volume.py                        # Relative volume current-session exclusion tests
│   ├── test_performance.py                   # Session returns & benchmark alignment tests
│   ├── test_indicator_validator.py           # Mathematical bounds & identity validation tests
│   ├── test_indicator_storage.py             # Parquet storage & config hash mismatch tests
│   ├── test_indicator_service.py             # Incremental vs Full calculation equivalence tests
│   └── test_live_integration.py              # Live network integration tests
│
├── requirements.txt
├── .env.example
├── .gitignore
├── pytest.ini
├── README.md
└── main.py                                   # Unified Command-Line Interface
```

---

## 4. Operational CLI Usage

### Technical Indicator Commands
```bash
# Calculate indicators across all active universe constituents (incremental by default)
python main.py --task calculate-indicators --universe NIFTY_50

# Calculate indicators for a single stock
python main.py --task calculate-indicators --symbol RELIANCE.NS

# Incrementally update recent indicators
python main.py --task update-indicators --universe NIFTY_50

# Force full recalculation across all historical observations
python main.py --task recalculate-indicators --universe NIFTY_50

# Audit technical indicator quality across the universe
python main.py --task validate-indicators

# Inspect the latest standardized indicator profile for a symbol
python main.py --task show-indicators --symbol RELIANCE.NS

# Inspect technical indicator engine status, config hash, and calculation counts
python main.py --task indicator-status
```

### Market Data Engine Commands
```bash
# Check market data status and freshness
python main.py --task status

# Run data quality validation on market prices and fundamentals
python main.py --task validate

# Incrementally update daily prices
python main.py --task update-prices --universe NIFTY_50

# Ingest all market data
python main.py --task fetch-all --universe NIFTY_50

# Run APScheduler background daemon
python main.py --task schedule
```

---

## 5. Developer Guide: Integrating with Future AI Agents

Downstream components (Stock Scanner, Technical Analysis Agent, Strategy Engine, Risk Engine) query indicators strictly through [`IndicatorService`](file:///c:/TRADING%20AGENT/backend/indicators/indicator_service.py):

```python
from datetime import date
from backend.indicators.indicator_service import IndicatorService

# 1. Initialize IndicatorService (queries local Parquet by default)
service = IndicatorService()

# 2. Query standardized latest indicator profile (Pydantic schema)
latest = service.get_latest_indicators("RELIANCE.NS")
if latest:
    print(f"Symbol: {latest.symbol} | Date: {latest.date}")
    print(f"Trend Regime: {latest.trend.trend_classification}")
    print(f"RSI (14): {latest.momentum.rsi_14:.2f} ({latest.momentum.rsi_classification})")
    print(f"MACD Histogram: {latest.momentum.macd_histogram:.2f}")
    print(f"ATR (14): {latest.volatility.atr_14:.2f}")
    print(f"Relative Volume: {latest.volume.relative_volume:.2f}x ({latest.volume.volume_classification})")
    print(f"Relative Strength 20d: {latest.performance.relative_strength_20d:+.2f}% pts vs ^NSEI")

# 3. Query historical time-series DataFrame
df_indicators = service.get_historical_indicators(
    symbol="TCS.NS",
    start_date=date(2023, 1, 1),
    end_date=date(2024, 1, 1),
)
# Columns: [date, symbol, close, volume, sma_20, sma_50, sma_200, ema_20, ema_50,
#           rsi_14, macd, macd_signal, macd_histogram, atr_14, bollinger_upper,
#           bollinger_middle, bollinger_lower, relative_volume, return_1m, ...]

# 4. Check for active crossovers on the latest completed candle
crossovers = service.get_latest_crossover_events("INFY.NS")
# {'macd_bullish_crossover': False, 'macd_bearish_crossover': False}

# 5. Query batch snapshots for Stock Scanner
scanner_data = service.get_multiple_latest_indicators(["RELIANCE.NS", "TCS.NS", "INFY.NS"])
```

---

## 6. Mathematical Verification & Test Suite

### Running Automated Tests
```bash
# Run complete unit test suite (120 unit tests, 100% offline)
pytest tests/ -v -m "not integration"

# Run live integration tests
pytest tests/test_live_integration.py -v
```

### Key Quantitative Verifications Tested:
- **Wilder Smoothing**: RSI 14 and ATR 14 matched reference values.
- **Current-Session Exclusion**: Relative volume baseline strictly excludes bar $T$.
- **Lookahead Bias Prevention**: Moving averages, historical resistance, and point-in-time historical watchlists strictly enforce `<= cutoff_date` boundaries.
- **Incremental vs Full Equivalence**: Verified that incremental calculations over a warm-up buffer match full historical recalculations within $\le 10^{-4}$ numerical tolerance.
- **Strict Benchmark Alignment**: Verified that relative strength uses exact matching trading dates with zero forward-fill.
- **Mathematical Identities**: Verified that Bollinger Middle equals SMA 20, and MACD Histogram equals $(\text{MACD} - \text{Signal})$.

---

## 7. Pre-Market Watchlist Builder (`backend/watchlist`)

The **Pre-Market Watchlist Builder** sits downstream of the Stock Scanner and transforms scanner rankings + finalized historical market data into an actionable, explainable daily candidate watchlist without executing trades.

### Pipeline Stages:
1. **Data Quality Validation** (`data_quality_validator.py`): Validates OHLCV completeness, zero/negative price/volume, High/Low envelope, duplicates, jumps, stale sessions relative to IST cutoff, and indicator warm-up via `INDICATOR_METADATA`. Classifies as `VALID`, `PARTIALLY_VALID`, or `INVALID` with machine-readable `RejectionReason`s.
2. **Market Regime Detection** (`market_regime.py`): Rule-based classifier (`BULLISH`, `BEARISH`, `SIDEWAYS`, `HIGH_VOLATILITY`, `MIXED`, `UNKNOWN`) using Nifty 50 index moving averages, RSI 14, ATR%, HV20, and constituent breadth.
3. **6-Stage Screening** (`candidate_screener.py`): Basic Eligibility, Trend, Momentum, Volatility, Liquidity (traded value in ₹ Cr), and Benchmark-aligned Relative Strength (5d/20d/60d).
4. **Setup Detection & Level Estimation** (`setup_detector.py`, `level_estimator.py`): Detects `BREAKOUT`, `TREND_CONTINUATION`, `PULLBACK`, `MEAN_REVERSION`, or `NO_SETUP`, strictly separating observed facts from conditional triggers and hypothetical long-only entry/stop/target levels.
5. **6-Dimension Scoring & Constrained Selection** (`candidate_scorer.py`, `watchlist_selector.py`): Normalized 0–100 scoring across Trend Strength (25), Momentum (20), Relative Strength (20), Liquidity (15), Volatility Suitability (10), and Setup Quality (10), with deterministic multi-tier tie-breaking, sector caps, and setup concentration limits.
6. **Persistence & Reporting** (`watchlist_storage.py`, `report_generator.py`): Transactional SQLite (`watchlist_runs`, `watchlist_candidates`, `watchlist_rejected`) + atomic JSON, Parquet, and Markdown artifacts in `data/watchlists/`.

### Watchlist CLI Commands:
```bash
# Generate today's or a specific trading date's pre-market watchlist
python main.py --task generate-watchlist --universe NIFTY_50 --date 2026-11-10 --profile balanced --top 10

# Inspect latest or date-specific stored watchlist
python main.py --task show-watchlist --date 2026-11-10

# List historical watchlist generation runs
python main.py --task watchlist-history

# Export latest or historical watchlist as Markdown or JSON
python main.py --task export-watchlist --output-format markdown
python main.py --task export-watchlist --output-format json --date 2026-11-10

# Standalone runner
python scripts/run_watchlist_builder.py --date 2026-11-10 --profile trend_momentum
```

### Strategy / Agent Integration Contract:
```python
from backend.watchlist import WatchlistBuilder, WatchlistConfig

builder = WatchlistBuilder()
watchlist = builder.get_latest_watchlist(universe="NIFTY_50")
candidate = builder.get_candidate_for_strategy("ICICIBANK.NS")
```

---

## 8. Strategy & Trade Planning Engine + Risk Management Engine (`backend/strategy`, `backend/risk`, `backend/trading`)

### Core Architectural Principles:
1. **Independent Strategy Plugins**: `trend_following`, `momentum`, `breakout`, `pullback`, and `mean_reversion` inherit from [`BaseStrategy`](file:///c:/TRADING%20AGENT/backend/strategy/strategies/base_strategy.py) and register in [`StrategyRegistry`](file:///c:/TRADING%20AGENT/backend/strategy/registry/strategy_registry.py).
2. **Risk Engine as Final Authority**: [`RiskEngine`](file:///c:/TRADING%20AGENT/backend/risk/risk_engine.py) & [`RiskService`](file:///c:/TRADING%20AGENT/backend/risk/risk_service.py) validate every `TradePlan` independently; neither `TradingOrchestrator` nor future AI agents can bypass risk approval.
3. **Backtesting & MockBroker Ready**: Pure programmatic Pydantic contracts (`StrategySignal`, `TradePlan`, `RiskDecision`, `PortfolioState`) work identically for historical point-in-time evaluation and live paper trading.

### Risk Sizing & R:R Formulas:
- $\text{RiskPerShare} = \text{EntryPrice} - \text{StopLoss}$
- $\text{RRR} = \frac{\text{TargetPrice} - \text{EntryPrice}}{\text{RiskPerShare}}$
- $\text{QuantityByRisk} = \left\lfloor \frac{\text{AccountEquity} \times \text{MaxRiskPerTradePct}/100}{\text{RiskPerShare}} \right\rfloor$
- $\text{FinalQuantity} = \min(\text{QuantityByRisk}, \text{QuantityByCapital}, \text{QuantityBySinglePosCap}, \text{QuantityByPortfolioHeadroom}, \text{QuantityBySectorHeadroom})$

### Execution & Daily-Bar Limitations:
- Entries assume `NEXT_SESSION_OPEN_OR_TRIGGER` based on finalized daily OHLCV up to `cutoff_date`; stop-loss and target levels are theoretical references subject to overnight gaps, slippage, and liquidity.
- Configurable Indian NSE cash-equity cost assumptions (`ExecutionCostConfig`: STT, exchange fees, SEBI fee, stamp duty, GST, assumed slippage bps) are estimates, not guaranteed broker schedules.
- Authoritative `Stock.sector` metadata is checked explicitly; missing sectors are flagged (`sector_is_missing=True`) rather than silently reusing NSE industry fallbacks as real sectors.

### Strategy & Risk CLI Commands:
```bash
# Run Watchlist -> Strategy -> TradePlan -> Risk Engine pipeline
python main.py --task generate-trade-plans --universe NIFTY_50 --date 2026-11-10 --risk-profile BALANCED

# Preview strategy signals across watchlist candidates
python main.py --task evaluate-strategies --date 2026-11-10

# Evaluate a persisted TradePlan against paper portfolio state
python main.py --task evaluate-risk --trade-plan-id PLAN_20261110_ICICIBANK_BREAKOUT --risk-profile CONSERVATIVE

# Inspect plans, risk reports, and history
python main.py --task show-trade-plans --date 2026-11-10
python main.py --task show-risk-decisions --date 2026-11-10 --output-format json
python main.py --task strategy-history
python main.py --task risk-report
python main.py --task reset-kill-switch

# Standalone runner
python scripts/run_strategy_and_risk.py --date 2026-11-10 --risk-profile BALANCED
```

---

## 9. Event-Driven Backtesting Engine (`backend/backtesting`)

The **Event-Driven Backtesting Engine** replays historical NSE trading sessions chronologically (`SimulationClock` + deterministic `EventQueue`) to validate PS-02 strategies, Risk Engine rules, slippage sensitivity, and transaction costs without look-ahead bias.

### Key Components:
1. **Point-In-Time Data & Universe** (`historical_calendar.py`, `historical_universe.py`, `historical_data_loader.py`): Enforces strict `<= cur_date` slicing via `CachedMarketDataProxy` / `CachedIndicatorProxy` and calls genuine `WatchlistBuilder` and `StrategyService`. Explicitly flags survivorship bias (`CURRENT_UNIVERSE_FALLBACK`) whenever historical pre-2026 index constituent rebalancing records are unavailable.
2. **Realistic Daily-Bar Execution** (`execution_simulator.py`, `slippage_model.py`, `transaction_cost_model.py`, `execution_interface.py`): Implements `BaseExecutionSimulator` (MockBroker-compatible) supporting `MARKET`, `LIMIT`, `STOP_MARKET`, and `STOP_LIMIT` orders, next-session (`D+1`) entry execution, overnight gap-through stops, volume-participation partial fills (`5%` default cap), deterministic adverse slippage (`5 bps` default), and itemized NSE cash-equity delivery costs (Brokerage, STT 0.1%, NSE 0.00297%, SEBI 0.0001%, Stamp Duty 0.015% buy-only, GST 18%).
3. **Position, Portfolio & Risk Isolation** (`position_manager.py`, `portfolio_manager.py`, `corporate_action_handler.py`, `historical_risk_adapter.py`): Resolves same-candle stop-vs-target ambiguity conservatively by default (`CONSERVATIVE_STOP_FIRST`), blocks same-day target exits on intraday `BUY LIMIT` dip fills, maintains cash reservation & mark-to-market equity ledgers, and isolates historical `DrawdownMonitor` (`persist_kill_switch=False`) from `GLOBAL_PAPER` state.
4. **Analytics, Persistence & Reporting** (`performance_analyzer.py`, `benchmark_analyzer.py`, `strategy_analyzer.py`, `backtest_storage.py`, `backtest_report_generator.py`): Computes CAGR, Max Drawdown, Sharpe, Sortino, Calmar, Profit Factor, Expectancy, R-multiples, strategy/regime/symbol/exit-reason breakdowns, bootstrap CI, benchmark comparison vs `^NSEI`, SQLite tables (`backtest_runs`, `backtest_orders`, `backtest_fills`, `backtest_trades`, `backtest_snapshots`), and JSON/Parquet/Markdown artifacts in `data/backtests/`.

### Backtesting CLI Commands:
```bash
# Run combined portfolio backtest
python main.py --task run-backtest --universe NIFTY_50 --start-date 2024-01-01 --end-date 2026-10-31 --risk-profile BALANCED

# Isolate a single strategy or compare all 5 + combined
python main.py --task run-backtest --strategy trend_following --start-date 2026-01-01 --end-date 2026-10-31
python main.py --task compare-strategies --universe NIFTY_50 --start-date 2026-01-01 --end-date 2026-10-31

# Slippage/cost sensitivity & inspection commands
python main.py --task backtest-cost-sensitivity --start-date 2026-01-01 --end-date 2026-10-31
python main.py --task show-backtest --universe NIFTY_50
python main.py --task backtest-metrics --universe NIFTY_50
python main.py --task backtest-trades --universe NIFTY_50 --top 20
python main.py --task backtest-history --universe NIFTY_50
python main.py --task export-backtest --output-format json

# Standalone runner (including risk profile comparison)
python scripts/run_backtest.py --compare-risk-profiles --start-date 2026-01-01 --end-date 2026-10-31
```

---

## 10. MockBroker & Paper Trading Engine (`backend/paper_trading`)

PS-03 transforms PS-02 into an isolated, auditable forward paper-trading platform with zero real-broker connections or live-money credentials.

### Key Architectural & Safety Rules:
1. **`SIGNAL_ONLY` Default**: Sessions default strictly to `SIGNAL_ONLY` (collects strategy signals & Risk Engine decisions without placing simulated orders). `MANUAL` routes manual operator orders through `RiskService`. `AUTOMATED_PAPER` requires explicit user confirmation (`--confirm`), `ACTIVE` account/session status, active risk status, and clean reconciliation.
2. **Strict Multi-Account & Risk Isolation**: Separate accounts (₹1,000,000 default starting capital; `DEFAULT`, `STRATEGY_ISOLATED`, `EXPERIMENTAL`) are keyed explicitly by `account_id`, isolated from Backtesting, `GLOBAL_PAPER`, and one another. Independent per-account kill switches (`ACTIVE`, `WARNING`, `HALTED`) never auto-reactivate on application restart without explicit recovery.
3. **MockBroker, Execution & OMS** (`mock_broker.py`, `order_manager.py`, `paper_execution_engine.py`): Supports `MARKET`, `LIMIT`, `STOP_MARKET`, and `STOP_LIMIT` (`DAY` / `GTC`), strict state transitions, NSE `0.05` tick/precision validation, gap-through handling, `5%` volume-participation partial fills (no fabricated liquidity if volume is unavailable), deterministic seeded latency, reused PS-02 `SlippageModel` (`5 bps` default) & `TransactionCostModel`, and atomic SQLite fill/position/ledger persistence with rollback protection.
4. **Market Feed, Stale Guard & Reconciliation** (`market_feed_adapter.py`, `market_session_manager.py`, `account_reconciliation.py`): NSE session calendar (`Asia/Kolkata`), honest quote staleness detection (never treats historical daily closes as fresh live execution quotes), full restart recovery, and ledger-backed reconciliation preventing risk-increasing orders on critical mismatch.

### Paper Trading CLI Commands:
```bash
# 1. Create an isolated paper trading account (₹10,00,000 initial capital)
python main.py --task create-paper-account --name paper_nifty50_default --capital 1000000 --risk-profile BALANCED
python main.py --task paper-accounts
python main.py --task show-paper-account --account-id paper_nifty50_default

# 2. Run controlled paper trading (SIGNAL_ONLY default; AUTOMATED_PAPER requires --confirm)
python main.py --task start-paper-trading --account-id paper_nifty50_default --mode SIGNAL_ONLY --date 2026-11-10
python main.py --task run-paper-cycle --account-id paper_nifty50_default --mode SIGNAL_ONLY --date 2026-11-10
python main.py --task pause-paper-trading --account-id paper_nifty50_default
python main.py --task resume-paper-trading --account-id paper_nifty50_default
python main.py --task stop-paper-trading --account-id paper_nifty50_default

# 3. Manual orders, monitoring, reconciliation, and reports
python main.py --task paper-submit-order --account-id paper_nifty50_default --symbol RELIANCE.NS --side BUY --order-type LIMIT --limit-price 1300.0 --quantity 5
python main.py --task paper-orders --account-id paper_nifty50_default
python main.py --task paper-positions --account-id paper_nifty50_default
python main.py --task paper-status --account-id paper_nifty50_default
python main.py --task paper-reconcile --account-id paper_nifty50_default
python main.py --task paper-kill-switch --account-id paper_nifty50_default
python main.py --task paper-daily-report --account-id paper_nifty50_default
python main.py --task export-paper-report --account-id paper_nifty50_default --output-format csv

# Standalone runner
python scripts/run_paper_trading.py --account-name paper_nifty50_default --mode SIGNAL_ONLY --date 2026-11-10
```

---

## 11. Market Feed & Forward Validation Engine (`backend/market_feed`)

PS-04 adds provider-independent market feed polling, strict timezone & data-quality validation, stale-data protection, deduplicated forward recording, and point-in-time forward signal validation integrated with PS-03 (`SIGNAL_ONLY` default).

### Provider & Operational Audit Notes:
- **`yfinance_delayed` (`YFinanceProviderAdapter`)**: Uses `yfinance` batch endpoints (`1m`, `5m`, `1d`) labeled honestly as `DELAYED` / `END_OF_DAY` (`supports_realtime_quote=False`, `supports_websocket=False`, `supports_bid_ask=False`, `supports_market_depth=False`). Intended strictly for research & non-commercial paper simulation, not exchange-licensed redistribution.
- **`local_eod_store` (`LocalMarketDataProvider`)**: Reads stored PS-02 OHLCV bars (`END_OF_DAY` only) and enforces strict staleness checks without ever substituting stale daily bars as live intraday quotes.
- **No Paid Provider Committed Yet**: Extensible via `BaseMarketFeedProvider` + env-var credentials (`.env.example` placeholders only) when an exchange-authorized L1 NSE feed is chosen later.

### Market Feed CLI Commands:
```bash
# Inspect config, provider capability matrix, and current feed/gap health
python main.py --task feed-config
python main.py --task feed-capabilities
python main.py --task feed-status
python main.py --task feed-gap-report
python main.py --task feed-quality-report
python main.py --task forward-validation-report

# Poll and validate market data (explicitly tagged by verified DataMode)
python main.py --task fetch-live-quotes --universe NIFTY_50 --provider local_eod_store --top 10
python main.py --task fetch-live-quotes --universe NIFTY_50 --provider yfinance_delayed --interval 1m

# Standalone PS-04 -> PS-03 SIGNAL_ONLY forward cycle runner
python scripts/run_market_feed.py --provider local_eod_store --account-id paper_nifty50_default
```

---

## 12. Portfolio Monitoring Engine (`backend/portfolio_monitoring`)

PS-05 provides read-only operational portfolio monitoring, PS-04 mark valuation & freshness classification, P&L & accounting-invariant verification, multi-dimension exposure/concentration analysis, drawdown & PS-02 risk-limit utilization tracking, immutable snapshotting, deduplicated alerting, and read-only reconciliation reporting.

### Strict Non-Mutation Guarantees:
- **PS-03 Accounting Authority**: Reads paper accounts, orders, fills, positions, and cash transactions read-only; never modifies PS-03 ledgers.
- **PS-04 Market-Data Authority**: Consumes PS-04 observations and flags `COMPLETE_FRESH`, `DELAYED`, `PARTIALLY_STALE`, `STALE`, `MARKET_CLOSED`, or `UNAVAILABLE` (without fabricating zero prices when marks are missing/invalid).
- **Read-Only Reconciliation**: Runs PS-03 `AccountReconciler` in memory and persists discrepancy evidence as alerts without auto-repairing account balances.

### Portfolio Monitoring CLI Commands:
```bash
python main.py --task portfolio-status --account paper_nifty50_default
python main.py --task portfolio-positions --account paper_nifty50_default
python main.py --task portfolio-exposure --account paper_nifty50_default
python main.py --task portfolio-risk --account paper_nifty50_default --risk-profile BALANCED
python main.py --task portfolio-drawdown --account paper_nifty50_default
python main.py --task portfolio-snapshot --account paper_nifty50_default
python main.py --task portfolio-history --account paper_nifty50_default --top 20
python main.py --task portfolio-alerts --account paper_nifty50_default
python main.py --task portfolio-reconcile --account paper_nifty50_default
python main.py --task portfolio-report --account paper_nifty50_default --output-format markdown   # alias: --task portfolio-monitoring-report
python main.py --task portfolio-monitor --account paper_nifty50_default

# Standalone monitor + export runner
python scripts/run_portfolio_monitor.py --account paper_nifty50_default --export
```

---

## 13. Trade Journal & Execution Analytics Engine (`backend/trade_journal`)

PS-06 constructs a strictly read-only, account-isolated historical ledger of trade episodes from PS-02 signals/plans/risk decisions, PS-03 orders/fills/positions, and PS-04 pre-execution market observations.

### Key Methodology & Non-Mutation Guarantees:
- **Deterministic Episode Discovery**: Groups chronological fills along position holding boundaries (`0 -> >0 -> 0 -> >0`) without merging unrelated subsequent trades on the same symbol or failed unfilled orders.
- **Honest Lineage**: Preserves original `StrategySignal`, `TradePlan`, and `RiskDecision` snapshots when present and keeps missing attribution explicitly `MISSING` / `UNKNOWN`.
- **Non-Look-Ahead Execution Slippage**: Validates reference prices strictly with `event_timestamp <= execution_timestamp` and non-stale data quality, never double-counting PS-03 transaction costs.
- **Read-Only Reconciliation**: Verifies order, fill, quantity, open position, and realized P&L conservation (`PS-03 realized == Journal net_realized - unclosed entry costs + dividends`) without modifying source ledgers.

### Trade Journal CLI Commands:
```bash
python main.py --task trade-journal-sync --account paper_nifty50_default
python main.py --task trade-journal-status --account paper_nifty50_default
python main.py --task trade-journal-list --account paper_nifty50_default
python main.py --task trade-journal-open --account paper_nifty50_default
python main.py --task trade-journal-closed --account paper_nifty50_default
python main.py --task trade-journal-performance --account paper_nifty50_default
python main.py --task trade-journal-execution --account paper_nifty50_default
python main.py --task trade-journal-strategy --account paper_nifty50_default
python main.py --task trade-journal-quality --account paper_nifty50_default
python main.py --task trade-journal-reconcile --account paper_nifty50_default
python main.py --task trade-journal-report --account paper_nifty50_default --output-format markdown

# Standalone journal sync + export runner
python scripts/run_trade_journal.py --account paper_nifty50_default --export
```

---

## 14. Strategy Research, Robustness & Walk-Forward Engine (PS-07)

PS-07 provides a deterministic quantitative research, robustness testing, chronological walk-forward validation, statistical bootstrap testing, and isolated forward paper-trial lifecycle integrated directly on top of PS-02 through PS-06.

### Key Modules (`backend/strategy_research/`):
- **Versioned Strategy Registry & Experiment Tracking**: [`StrategyResearchRegistryService`](backend/strategy_research/services/strategy_registry_service.py), [`ExperimentService`](backend/strategy_research/services/experiment_service.py), [`ResearchRepository`](backend/strategy_research/repositories/research_repository.py) across 9 `research_*` SQLite tables.
- **Data Integrity & Survivorship Manifest**: [`ResearchDataValidator`](backend/strategy_research/validation/data_integrity.py) flags `is_survivorship_bias_free` accurately when historical NIFTY 50 memberships fall back to current composition.
- **Leak-Free Walk-Forward & Hold-Out OOS**: [`ParameterSearchService`](backend/strategy_research/services/parameter_search_service.py), [`WalkForwardResearchService`](backend/strategy_research/services/walk_forward_service.py), and [`OutOfSampleService`](backend/strategy_research/services/out_of_sample_service.py) invoke `BacktestService.run_backtest(..., save=False)` so PS-02 `backtest_runs` stay untouched, retain rejected candidates, and detect repeated OOS reuse (`is_contaminated`).
- **Robustness, Regime & Statistical Validation**: [`StrategyRobustnessService`](backend/strategy_research/services/robustness_service.py), [`MarketRegimeResearchService`](backend/strategy_research/services/regime_analysis_service.py), and [`StatisticalValidationService`](backend/strategy_research/services/statistical_validation_service.py) (seeded IID + Circular Block Bootstrap, Wilson binomial CIs, multiple-testing disclosure).
- **Promotion Gate & Isolated Paper Trials**: [`StrategyPromotionService`](backend/strategy_research/services/promotion_service.py) and [`PaperTrialService`](backend/strategy_research/services/paper_trial_service.py) enforce manual sign-off and provision dedicated `AccountType.STRATEGY_ISOLATED` (`SIGNAL_ONLY` default) accounts monitored via PS-03/04/05/06.

### Strategy Research CLI Commands:
```bash
python main.py --task research-strategy-registry
python main.py --task research-register-strategy --strategy trend_following
python main.py --task research-baseline --strategy trend_following --start-date 2024-01-01 --end-date 2026-10-31
python main.py --task research-parameter-search --experiment <EXP_ID> --method random --budget 6 --seed 42
python main.py --task research-walk-forward --experiment <EXP_ID> --budget 4
python main.py --task research-out-of-sample --experiment <EXP_ID>
python main.py --task research-robustness --experiment <EXP_ID>
python main.py --task research-cost-sensitivity --experiment <EXP_ID>
python main.py --task research-regime-analysis --experiment <EXP_ID>
python main.py --task research-compare-strategies --start-date 2024-01-01 --end-date 2026-10-31
python main.py --task research-statistical-validation --experiment <EXP_ID> --seed 42
python main.py --task research-promotion-review --experiment <EXP_ID>
python main.py --task research-paper-trial-status --trial-id <TRIAL_ID>
python main.py --task research-report --experiment <EXP_ID> --output-format markdown

# Standalone research pipeline runner
python scripts/run_strategy_research.py --strategy trend_following --start-date 2025-01-01 --end-date 2026-10-31
```

---

## 15. News, Events & Sentiment Intelligence Engine (PS-08)

PS-08 collects official NSE corporate announcements (`nseindia.com/api/corporate-announcements`), NSE/SEBI/RBI XML feeds, headline/excerpt-only verified Indian market RSS feeds (`Economic Times`, `Livemint`, `Business Standard` — Moneycontrol excluded after staleness verification), and supplemental rolling `yfinance.news` records into a point-in-time structured financial event store.

### Key Modules (`backend/news_intelligence/`):
- **Verified Providers & Ingestion**: [`NSEAnnouncementsProvider`](backend/news_intelligence/ingestion/nse_provider.py), [`ConfigurableRSSProvider`](backend/news_intelligence/ingestion/rss_provider.py), [`YFinanceNewsProvider`](backend/news_intelligence/ingestion/yfinance_news_provider.py), and fault-isolated [`NewsIngestionService`](backend/news_intelligence/ingestion/ingestion_service.py) across 14 SQLAlchemy tables.
- **Temporal Integrity & Revisions**: [`TimestampNormalizer`](backend/news_intelligence/normalization/timestamp_normalizer.py) enforces `EXCHDISSTIME > AN_DT > RSS_PUBDATE_VERIFIED > CONSERVATIVE_INGESTED_AT`, flags future-dated anomalies, and appends corrections to `news_article_revisions` without rewriting historical `available_at_utc`.
- **Entity Resolution, Clustering & Deterministic NLP**: [`CompanyEntityRegistry`](backend/news_intelligence/entity_resolution/company_registry.py) + [`EntityMatcher`](backend/news_intelligence/entity_resolution/entity_matcher.py) (reusing PS-02 `Stock` + NIFTY 50 snapshot with common-word ambiguity guards), [`StoryClusterer`](backend/news_intelligence/deduplication/story_clustering.py), [`FinancialEventClassifier`](backend/news_intelligence/classification/event_classifier.py), [`DeterministicSentimentAnalyzer`](backend/news_intelligence/classification/sentiment_classifier.py), [`EventImportanceService`](backend/news_intelligence/scoring/event_importance.py), [`EventNoveltyService`](backend/news_intelligence/scoring/novelty_scoring.py), and prompt-injection-guarded optional [`UntrustedLLMProcessor`](backend/news_intelligence/processing/llm_processor.py) (`llm_enabled=False` default).
- **Event Studies, PS-07 Datasets & Safe Strategy Adapter**: [`EventImpactResearchService`](backend/news_intelligence/impact_analysis/event_impact_service.py) (benchmark-adjusted via PS-02 OHLCV + `^NSEI`), [`ResearchEventDatasetService`](backend/news_intelligence/services/research_dataset_service.py), and [`NewsIntegrationService`](backend/news_intelligence/services/integration_service.py) (`ps02_enabled=False`, `ps03_enabled=False`, `real_money_enabled=False`).

### News Intelligence CLI Commands:
```bash
python main.py --task news-source-registry
python main.py --task news-ingest
python main.py --task news-ingest-nse --historical --symbol RELIANCE --start-date 2026-07-01 --end-date 2026-08-31
python main.py --task news-ingest-rss
python main.py --task news-ingest-symbol --symbol RELIANCE
python main.py --task news-process-pending
python main.py --task news-events --as-of 2026-08-31T23:59:59+00:00
python main.py --task news-company-intelligence --symbol RELIANCE.NS
python main.py --task news-market-intelligence
python main.py --task news-event-impact --event-id <EVENT_ID>
python main.py --task news-research-dataset --start-date 2026-07-01 --end-date 2026-08-31
python main.py --task news-source-health
python main.py --task news-report

# Standalone PS-08 pipeline runner
python scripts/run_news_intelligence.py --symbol RELIANCE --historical --start-date 2026-07-01 --end-date 2026-08-31 --export
```

---

## 16. Historical Disclosure Research & Event-Risk Validation Engine (PS-08A)

PS-08A extends PS-08 and PS-07 into three distinct, auditable research workflows (`backend/event_risk_research/`) across **8 dedicated SQLite tables**: historical NSE disclosure backfill, empirical benchmark-adjusted event studies, and point-in-time event-aware strategy validation (`save=False`).

### Key Modules (`backend/event_risk_research/`):
- **Resumable Chunked NSE Backfill**: [`HistoricalDisclosureBackfillCoordinator`](backend/event_risk_research/backfill/coordinator.py) and [`generate_date_windows`](backend/event_risk_research/backfill/date_windows.py) fetch `NSEAnnouncementsProvider` announcements in `90`-day windows (`<= 12 rpm`), support pause/resume checkpoints, and guarantee idempotency across `disclosure_backfill_jobs` and `disclosure_backfill_checkpoints`.
- **Quality & IST Session Auditor**: [`HistoricalDisclosureQualityService`](backend/event_risk_research/quality/historical_quality.py) classifies `PRE_MARKET`, `DURING_MARKET` (`DAILY_BAR_INTRADAY_UNCERTAINTY`), `POST_MARKET`, and `NON_TRADING_DAY` reaction sessions and flags historical survivorship status honestly.
- **Event Studies & Multiple-Testing Control**: [`HistoricalEventDatasetService`](backend/event_risk_research/datasets/event_dataset_builder.py) and [`EventImpactAnalysisService`](backend/event_risk_research/event_studies/analysis_service.py) measure `0D/1D/2D/3D/5D/10D/20D` simple & `^NSEI` market-adjusted returns, MAE/MFE, volume/volatility ratios, clean vs overlapping cohorts, seeded bootstrap CIs, sign-flip permutation p-values, and Benjamini-Hochberg FDR adjustments.
- **Point-in-Time Event-Risk Policies & Strategy Validation**: [`EventRiskPolicyRegistry`](backend/event_risk_research/policies/policy_registry.py) (`POL_A_CONTROL_NONE` .. `POL_F_COMBINED_RISK`), [`PointInTimeEventFilter`](backend/event_risk_research/policies/point_in_time.py) (`available_at_utc <= decision_timestamp_utc`), and [`EventAwareStrategyResearchService`](backend/event_risk_research/strategy_research/event_aware_runner.py) evaluate optional `entry_gate` overlays in `BacktestService.run_backtest(..., save=False)`, quantify skipped-trade counterfactual opportunity cost, and preserve untouched PS-02 `backtest_runs` and PS-03 `paper_nifty50_default`.
- **Incremental Forward Collection**: [`ForwardDisclosureCollector`](backend/event_risk_research/forward_collection/collector.py) (`threading.Lock` + APScheduler `Asia/Kolkata` cron/interval + stale-source health alerts).

### Event-Risk Research CLI Commands:
```bash
python main.py --task news-backfill-nse --symbol RELIANCE,TCS,HDFCBANK --start-date 2026-04-01 --end-date 2026-08-31 --max-windows 3
python main.py --task news-backfill-nse --job-id <JOB_ID>
python main.py --task news-backfill-status --job-id <JOB_ID>
python main.py --task news-historical-quality-audit --start-date 2026-04-01 --end-date 2026-08-31
python main.py --task news-event-dataset-build --start-date 2026-04-01 --end-date 2026-08-31
python main.py --task news-event-study --start-date 2026-04-01 --end-date 2026-08-31
python main.py --task news-event-policy-list
python main.py --task news-event-aware-experiment --strategy trend_following --policy POL_F_COMBINED_RISK --start-date 2026-06-15 --end-date 2026-08-31
python main.py --task news-event-aware-walk-forward --strategy trend_following --policy POL_B_EARNINGS_WINDOW --start-date 2026-05-01 --end-date 2026-08-31
python main.py --task news-event-aware-report --experiment <EXP_ID>
python main.py --task news-forward-collect
python main.py --task news-forward-health

# Standalone PS-08A pipeline runner
python scripts/run_event_risk_research.py --symbol RELIANCE --start-date 2026-07-01 --end-date 2026-08-31 --strategy trend_following --policy POL_B_EARNINGS_WINDOW
```

---

## 17. Portfolio Construction & Capital Allocation Engine (PS-09)

PS-09 extends the PS-02 platform (`backend/portfolio_construction/`) across **10 SQLite tables** to transform eligible trading opportunities into risk-aware, whole-share Indian cash-equity portfolios (`RESEARCH_ONLY` default, zero real-money execution, zero automatic paper-order placement).

### Key Modules (`backend/portfolio_construction/`):
- **Candidate Aggregation & Ranking**: [`CandidateAdapter`](backend/portfolio_construction/candidates/candidate_adapter.py), [`CandidateValidator`](backend/portfolio_construction/candidates/candidate_validator.py), [`CandidateAggregator`](backend/portfolio_construction/candidates/candidate_aggregator.py), and [`SignalRanker`](backend/portfolio_construction/ranking/signal_ranker.py) preserve missing `Stock.sector` metadata honestly (`STOCK_SECTOR_MISSING`), consolidate multi-strategy signals, and support optional PS-08A point-in-time event risk checks.
- **Covariance, Correlation & Risk Contributions**: [`PortfolioRiskEstimator`](backend/portfolio_construction/risk/covariance.py) (`SIMPLE`/`LOG` returns, `SAMPLE`/`EWMA`/`LEDOIT_WOLF` + eigenvalue PSD floor), [`CorrelationAnalyzer`](backend/portfolio_construction/risk/correlation.py), and [`compute_risk_contributions`](backend/portfolio_construction/risk/risk_contribution.py).
- **Optimizers & Constraints**: [`OptimizerRegistry`](backend/portfolio_construction/optimization/optimizer_registry.py) (`equal_weight`, `volatility_adjusted`, `risk_parity`, `mean_variance`, `maximum_diversification`, `constrained_risk_budgeting` with auditable fallback), [`PortfolioConstraintEngine`](backend/portfolio_construction/constraints/portfolio_constraints.py), [`CapitalAllocator`](backend/portfolio_construction/allocation/capital_allocator.py) (whole shares, PS-02 `TransactionCostModel`/`SlippageModel`, `RiskService` stop-loss check, cash floor), and [`PortfolioRebalanceEngine`](backend/portfolio_construction/rebalancing/rebalance_engine.py).
- **Research, Walk-Forward & Robustness**: [`PortfolioResearchService`](backend/portfolio_construction/research/portfolio_research_service.py) compares all six allocators identically against Equal Weight, validates chronological folds with an untouched final holdout, and evaluates covariance, slippage & cap sensitivity.

### Portfolio Construction CLI Commands:
```bash
python main.py --task portfolio-config
python main.py --task portfolio-candidates --as-of-date 2026-11-06
python main.py --task portfolio-rank --as-of-date 2026-11-06
python main.py --task portfolio-correlations --as-of-date 2026-11-06
python main.py --task portfolio-optimize --optimizer risk_parity --as-of-date 2026-11-06
python main.py --task portfolio-allocate --optimizer risk_parity --as-of-date 2026-11-06
python main.py --task portfolio-risk-report --optimizer risk_parity --as-of-date 2026-11-06
python main.py --task portfolio-rebalance --optimizer risk_parity --as-of-date 2026-11-06
python main.py --task portfolio-research --start-date 2025-11-01 --end-date 2026-11-06
python main.py --task portfolio-walk-forward --start-date 2025-11-01 --end-date 2026-11-06 --holdout-months 1
python main.py --task portfolio-robustness --start-date 2026-04-01 --end-date 2026-11-06
python main.py --task portfolio-construction-report

# Standalone research-only runner
python scripts/run_portfolio_construction.py --as-of-date 2026-11-06 --optimizer equal_weight
```

---

## 18. Execution Quality & Market Microstructure Research Engine (PS-10)

PS-10 extends the PS-02 platform (`backend/execution_research/`) across **10 SQLite tables** to perform execution quality auditing, Transaction Cost Analysis (TCA), Implementation Shortfall, point-in-time EOD liquidity & capacity research, counterfactual market impact modeling, isolated execution simulation, and strategy-level execution policy validation (`POL_A` through `POL_G`) in strict `RESEARCH_ONLY` mode (`enable_intraday_microstructure = False`, `enable_true_vwap_twap = False` until real intraday/order-book feeds exist).

### Key Modules (`backend/execution_research/`):
- **Read-Only Execution Adapters & Intraday Gate**: [`ExecutionDataNormalizer`](backend/execution_research/adapters/execution_data_normalizer.py) wraps PS-03 (`PaperTradingStorage` / `MockBroker`), PS-06 (`TradeJournalService` / `ExecutionAnalyticsService`), and persisted PS-02 `BacktestOrderRecord` / `BacktestFillRecord` rows without altering them; [`DisabledIntradayMicrostructureProvider`](backend/execution_research/adapters/intraday_interface.py) explicitly preserves `UNAVAILABLE` provenance for missing L1/L2 order-book, tick, and true VWAP/TWAP feeds.
- **TCA, Shortfall, Slippage & Fill Quality**: [`TransactionCostAnalyzer`](backend/execution_research/cost_analysis/tca_service.py), [`SlippageAnalyzer`](backend/execution_research/slippage/slippage_analyzer.py), and [`FillQualityAnalyzer`](backend/execution_research/execution_quality/fill_quality.py) reuse PS-02's statutory `NSE_CASH_DELIVERY_2025_EST` cost schedule with sign-consistent BUY/SELL Implementation Shortfall and zero double-counting.
- **Point-in-Time Liquidity, Market Impact & Counterfactual Simulator**: [`LiquidityAnalyzer`](backend/execution_research/liquidity/liquidity_analyzer.py) enforces `date <= as_of_date`; [`MarketImpactEstimator`](backend/execution_research/market_impact/impact_models.py) flags `calibration_eligible = False` when observed paper fills `< 30`; [`ResearchExecutionSimulator`](backend/execution_research/simulation/execution_simulator.py) runs deterministic seeded EOD simulations (`HOLD_ZERO_FILL` on zero/missing volume).
- **Execution Policies, Strategy Research & PS-09 Capacity**: [`ExecutionPolicyRegistry`](backend/execution_research/policies/policy_registry.py) (`POL_A_PS03_BASELINE` .. `POL_G_COMBINED_EXECUTION`), [`StrategyExecutionResearchService`](backend/execution_research/research/strategy_execution_service.py) (reusing PS-02 `BacktestService` with `save=False` and PS-07 chronological walk-forward folds + untouched holdout), and [`PortfolioCapacityAnalyzer`](backend/execution_research/portfolio_capacity/portfolio_capacity_analyzer.py) (`RESEARCH_ONLY`, read-only over PS-09 `PortfolioAllocationRunRecord`).

### Execution Research CLI Commands:
```bash
python main.py --task execution-policy-list
python main.py --task execution-quality --account paper_nifty50_default
python main.py --task execution-fill-analysis --account paper_nifty50_default
python main.py --task execution-cost-analysis --as-of-date 2026-11-06
python main.py --task execution-slippage-analysis
python main.py --task execution-liquidity-analysis --as-of-date 2026-11-06
python main.py --task execution-market-impact --symbol RELIANCE.NS --as-of-date 2026-11-06
python main.py --task execution-simulate --symbol RELIANCE.NS --quantity 5000 --as-of-date 2026-11-06 --exec-policy POL_C_PARTICIPATION_CAPPED
python main.py --task execution-policy-compare --strategy trend_following --start-date 2026-07-01 --end-date 2026-08-31
python main.py --task execution-strategy-research --strategy trend_following --start-date 2026-07-01 --end-date 2026-08-31 --exec-policy POL_A_PS03_BASELINE,POL_B_CONSERVATIVE_SLIPPAGE,POL_C_PARTICIPATION_CAPPED,POL_D_LIQUIDITY_AWARE
python main.py --task execution-walk-forward --strategy trend_following --start-date 2024-01-01 --end-date 2026-08-31 --exec-policy POL_A_PS03_BASELINE,POL_B_CONSERVATIVE_SLIPPAGE
python main.py --task execution-robustness --strategy trend_following --start-date 2026-07-01 --end-date 2026-08-31
python main.py --task execution-capacity
python main.py --task execution-report

# Standalone PS-10 research pipeline runner
python scripts/run_execution_research.py --as-of-date 2026-11-06 --symbol RELIANCE.NS --skip-strategy-sweep
```

---

## 19. Quantitative Strategy Intelligence & Adaptive Allocation Engine (PS-11)

PS-11 extends PS-02 through PS-10 (`backend/strategy_intelligence/`) across **12 SQLite tables** to research multi-strategy universe eligibility, cost-adjusted performance intelligence, synchronized strategy correlations, point-in-time regime effects, static and conservative adaptive capital allocation (`ALLOC_A_EQUAL_WEIGHT` .. `ALLOC_I_COMBINED_ADAPTIVE`), shared-capital conflict resolution, and chronological walk-forward/holdout validation strictly in `RESEARCH_ONLY` mode (`allow_real_money = False`, `allow_broker_execution = False`, `allow_paper_execution = False`, `enable_production_suppression = False`).

### Key Modules (`backend/strategy_intelligence/`):
- **Read-Only Platform Adapters**: [`PlatformDataAdapter`](backend/strategy_intelligence/adapters/platform_adapters.py) reuses PS-02 (`StrategyRegistry`, `BacktestService` with `save=False`, `MarketRegimeDetector`), PS-07 (`StrategyResearchRegistryService`, `ResearchRepository`, `WalkForwardResearchService`), PS-09 (`PortfolioRiskEstimator`, `CorrelationAnalyzer`, `OptimizerRegistry`), PS-10 (`TransactionCostModel`, `LiquidityAnalyzer`), PS-08A (`PointInTimeEventFilter`), and PS-05 (`PortfolioMonitoringService`) without altering upstream tables.
- **Universe, Eligibility, Performance, Correlation & Ranking**: [`StrategyUniverseEligibilityEngine`](backend/strategy_intelligence/intelligence/universe_eligibility.py) enforces point-in-time availability and blocks negative-expectancy promotion; [`StrategyPerformanceAnalyzer`](backend/strategy_intelligence/performance/performance_analyzer.py) evaluates `20/60/120/252` trading-session rolling metrics & cost drag; [`StrategyCorrelationEngine`](backend/strategy_intelligence/intelligence/ranking_correlation.py) excludes inactive zero-variance streams and flags stress correlation spikes; [`StrategyRankingEngine`](backend/strategy_intelligence/intelligence/ranking_correlation.py) scores without upward missing-data imputation.
- **Allocation, Adaptive Replay, Multi-Strategy Portfolio & Validation**: [`StrategyAllocationEngine`](backend/strategy_intelligence/allocation/allocation_engine.py) implements 9 allocators (`ALLOC_A`..`ALLOC_I`) with conservative shrinkage, EMA smoothing & turnover limits; [`MultiStrategyPortfolioEngine`](backend/strategy_intelligence/portfolio/multi_strategy_portfolio.py) enforces shared capital ceilings and deterministic signal conflict resolution (`SignalConflictPolicy`); [`StrategyCapitalBudgetingEngine`](backend/strategy_intelligence/allocation/capital_budgeting.py) integrates PS-10 capacity; [`StrategyIntelligenceValidationRunner`](backend/strategy_intelligence/research/validation_runner.py) validates chronological walk-forward folds, untouched holdout, bootstrap CIs, cost erosion, robustness scenarios & PS-08A event risk.

### Strategy Intelligence CLI Commands:
```bash
python main.py --task strategy-universe --as-of-date 2026-10-30
python main.py --task strategy-eligibility --as-of-date 2026-10-30
python main.py --task strategy-ranking --as-of-date 2026-10-30
python main.py --task strategy-performance --start-date 2026-01-01 --end-date 2026-10-30
python main.py --task strategy-correlation --as-of-date 2026-10-30
python main.py --task strategy-regime-analysis --as-of-date 2026-10-30
python main.py --task strategy-allocation --start-date 2026-01-01 --end-date 2026-10-30
python main.py --task strategy-adaptive-allocation --start-date 2026-01-01 --end-date 2026-10-30
python main.py --task strategy-multi-portfolio --as-of-date 2026-10-30
python main.py --task strategy-walk-forward --start-date 2026-01-01 --end-date 2026-10-30
python main.py --task strategy-robustness --start-date 2026-01-01 --end-date 2026-10-30
python main.py --task strategy-capital-budget --as-of-date 2026-10-30
python main.py --task strategy-cost-aware-allocation --start-date 2026-01-01 --end-date 2026-10-30
python main.py --task strategy-intelligence --start-date 2026-01-01 --end-date 2026-10-30
python main.py --task strategy-intelligence-report

# Standalone PS-11 research-only runner
python scripts/run_strategy_intelligence.py --start-date 2026-01-01 --end-date 2026-10-30 --as-of-date 2026-10-30
```

---

## 20. Quant Research Dashboard & System Observability (PS-12)

PS-12 (`QuantBench NSE Research Terminal`) provides the unified, strictly read-only web UI and diagnostic API across **PS-02 through PS-11** (`RESEARCH_ONLY`, zero order execution, zero promotion mutations, zero balance edits).

### Key Modules (`backend/dashboard/` & `frontend/`):
- **Read-Only Platform Adapter & Report Jail**: [`PlatformReadOnlyReader`](backend/dashboard/adapters/platform_reader.py) reads SQLite/JSON/Artifact state across PS-02..PS-11 without altering upstream records, and enforces canonical path containment inside `reports/`.
- **System Observability & Log Redaction**: [`SystemObservabilityService`](backend/dashboard/observability/observability_service.py) monitors SQLite WAL health, EOD/feed/news freshness SLAs, 14 subsystems, background jobs, and trailing redacted entries of `logs/market_data_engine.log`.
- **FastAPI Backend & React/TypeScript SPA**: [`create_dashboard_app`](backend/dashboard/api/app.py) serves `GET`-only `/api/dashboard/*` endpoints alongside the compiled React + Vite + Recharts UI (`frontend/dist/`) strictly bound to `127.0.0.1`.

### Launching the PS-12 Dashboard Locally:
```powershell
# Unified launch (builds frontend/dist if missing & serves FastAPI + SPA on http://127.0.0.1:8000)
.\scripts\start_dashboard.ps1

# Or separate development servers:
.\scripts\start_dashboard_backend.ps1   # FastAPI on http://127.0.0.1:8000
.\scripts\start_dashboard_frontend.ps1  # Vite HMR dev server on http://127.0.0.1:5173
```

---

## 21. Gemini-Powered Autonomous Quant Research & Paper Trading Agent

Completes the end-to-end PS-02 autonomous research & paper-trading workflow cleanly on top of PS-02 through PS-12 (`backend/agent_controller/`), while preserving strict paper-only and research-only boundaries.

### Key Capabilities:
- **Resilient Gemini Client + Transparent Fallback** ([`GeminiClient`](backend/agent_controller/gemini_client.py)): Supports `google-genai` SDK or built-in `httpx` REST transport, secret redaction (`AIza...`), retries, and automatic `DETERMINISTIC_FALLBACK` when `GEMINI_API_KEY` is unconfigured or unreachable.
- **Constrained Typed Tool Registry** ([`ConstrainedToolRegistry`](backend/agent_controller/tool_registry.py)): 12 validated tools across Market Data, Scanner, Point-in-Time PS-08 News, PS-07/PS-11 Eligibility, Cost-Matched Buy-and-Hold Backtesting, Deterministic Risk Sizing, MockBroker Execution + Protective Stops (`ProtectiveStopCoordinator`), Automated PS-06 Plain-Language Trade Journal, and Persistent Memory (`agent_sessions`, `agent_tool_calls`, `agent_timeline_events`).
- **Non-Bypassable Safety Guard** ([`AgentSafetyGuard`](backend/agent_controller/safety.py)): Enforces `allow_real_money=False`, `allow_external_broker=False`, protects baseline `paper_nifty50_default`, requires `stop_loss < entry_price` + automatic `SELL STOP_MARKET`, and enforces human kill-switch persistence across restarts.
- **UI Workspace & Single-Command Demo**: Open **Autonomous Agent** in the PS-12 dashboard or run:
```powershell
python scripts/paper_hackathon_demo.py --mode deterministic_demo
python main.py --task paper-hackathon-demo
```
See [`docs/QUANTBENCH_GEMINI_SETUP.md`](docs/QUANTBENCH_GEMINI_SETUP.md) and [`docs/QUANTBENCH_HACKATHON_DEMO_GUIDE.md`](docs/QUANTBENCH_HACKATHON_DEMO_GUIDE.md) for full details.

