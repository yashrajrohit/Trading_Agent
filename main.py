"""
Main Command Line Interface for Market Data Engine & Technical Indicators Engine.
Provides commands for operational maintenance, data collection, indicator calculations,
validation, and status reporting.

Usage Examples:
    # Market Data
    python main.py --task status
    python main.py --task validate [--symbol RELIANCE.NS]
    python main.py --task fetch-all --universe NIFTY_50
    python main.py --task update-prices --universe NIFTY_50
    python main.py --task update-fundamentals --universe NIFTY_50
    python main.py --task init-db --universe NIFTY_50
    python main.py --task schedule

    # Technical Indicators
    python main.py --task calculate-indicators --universe NIFTY_50
    python main.py --task calculate-indicators --symbol RELIANCE.NS
    python main.py --task update-indicators --universe NIFTY_50
    python main.py --task recalculate-indicators --universe NIFTY_50
    python main.py --task validate-indicators [--symbol RELIANCE.NS]
    python main.py --task show-indicators --symbol RELIANCE.NS
    python main.py --task indicator-status
"""

import sys
import json
import argparse
from pathlib import Path
from typing import Optional

# Ensure root is in python path
BASE_DIR = Path(__file__).resolve().parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from backend.database.connection import init_db
from backend.data_engine.data_service import MarketDataService
from backend.data_engine.data_scheduler import MarketDataScheduler
from backend.indicators.indicator_service import IndicatorService
from backend.stock_scanner.scanner_service import ScannerService
from backend.stock_scanner.scanner_config import ScannerConfig
from backend.stock_scanner.scanner_validator import ScannerValidator
from backend.watchlist.watchlist_builder import WatchlistBuilder
from backend.watchlist.watchlist_config import WatchlistConfig
from backend.watchlist.report_generator import WatchlistReportGenerator
from backend.strategy.strategy_config import StrategyConfig
from backend.strategy.strategy_service import StrategyService
from backend.risk.risk_config import RiskConfig
from backend.risk.risk_service import RiskService
from backend.trading.trading_orchestrator import TradingOrchestrator
from backend.trading.trading_report_generator import TradingReportGenerator
from backend.backtesting.backtest_config import BacktestConfig
from backend.backtesting.backtest_service import BacktestService
from backend.backtesting.reporting.backtest_report_generator import BacktestReportGenerator
from backend.portfolio_construction import (
    CovarianceMethod,
    OptimizerType,
    PortfolioConstructionConfig,
    PortfolioConstructionService,
    RebalanceMode,
)
from backend.execution_research import (
    ExecutionOrderStyle,
    ExecutionResearchConfig,
    ExecutionResearchService,
)
from backend.strategy_intelligence import (
    AllocationMethodType,
    SignalConflictPolicy,
    StrategyIntelligenceConfig,
    StrategyIntelligenceService,
)
from backend.paper_trading.config.paper_config import PaperExecutionMode
from backend.paper_trading.schemas.account_schema import AccountType
from backend.paper_trading.schemas.order_schema import (
    PaperOrderSide,
    PaperOrderType,
    PaperTimeInForce,
)
from backend.paper_trading.services.paper_trading_service import PaperTradingService
from backend.market_feed import (
    FeedAnalytics,
    FeedReportGenerator,
    MarketFeedConfig,
    MarketFeedService,
)
from backend.portfolio_monitoring import (
    PortfolioMonitoringConfig,
    PortfolioMonitoringService,
    SnapshotType,
)
from backend.trade_journal import (
    TradeAnnotationCreate,
    TradeFilter,
    TradeJournalConfig,
    TradeJournalService,
    TradeLifecycleStatus,
)
from backend.strategy_research import (
    ExperimentType,
    StrategyResearchConfig,
    StrategyResearchService,
)
from backend.news_intelligence import (
    NewsIntelligenceConfig,
    NewsIntelligenceService,
)
from backend.event_risk_research import (
    EventRiskResearchConfig,
    EventRiskResearchService,
    UniverseBackfillMode,
)
from backend.utils.logger import get_logger

logger = get_logger("main_cli")


def handle_status(service: MarketDataService) -> None:
    """Print system status, universe info, and data freshness."""
    status = service.get_collection_status()
    print("\n" + "=" * 60)
    print("           MARKET DATA ENGINE: STATUS REPORT")
    print("=" * 60)
    print(f"Active Universe     : {status['active_universe']}")
    print(f"Total Constituents  : {status['total_constituents']}")
    print(f"Price Datasets      : Fresh: {status['price_data']['fresh']} | Behind: {status['price_data']['stale_or_behind']} | Missing: {status['price_data']['missing']}")
    print(f"Benchmark Symbol    : {status['benchmark']['symbol']}")
    print(f"Benchmark Status    : {status['benchmark']['freshness']['status']} (Latest date: {status['benchmark']['freshness']['latest_stored_date']})")
    print("\nRecent Collection Runs:")
    if status["recent_runs"]:
        for r in status["recent_runs"]:
            print(f"  [{r['started_at'][:19]}] Run {r['run_id']} | Task: {r['task_name']} | Status: {r['status']} | Records: {r['records_count']} ({r['duration_seconds']:.1f}s)")
    else:
        print("  No runs logged yet.")
    print("=" * 60 + "\n")


def handle_validate(service: MarketDataService, symbol: str = None) -> None:
    """Run data quality validation across active symbols or single symbol."""
    symbols = [symbol] if symbol else service.get_active_symbols()
    print("\n" + "=" * 60)
    print(f"      RUNNING DATA QUALITY VALIDATION ({len(symbols)} symbols)")
    print("=" * 60)

    summary = {"VALID": 0, "PARTIAL": 0, "STALE": 0, "INVALID": 0, "FAILED": 0}

    for s in symbols:
        report = service.get_data_quality_report(s)
        summary[report.overall_status] = summary.get(report.overall_status, 0) + 1
        if report.overall_status != "VALID" or symbol:
            print(f"Symbol: {s:<15} Overall: {report.overall_status:<8} Prices: {report.price_status:<7} Fundamentals: {report.fundamental_status}")
            if report.missing_fields:
                print(f"  Missing fields: {report.missing_fields}")
            if report.issues:
                for issue in report.issues[:3]:
                    print(f"  Issue: {issue}")

    print("-" * 60)
    print(f"Validation Summary: {summary}")
    print("=" * 60 + "\n")


def handle_indicator_status(ind_service: IndicatorService) -> None:
    """Print Technical Indicators Engine status and configuration metadata."""
    status = ind_service.get_calculation_status()
    print("\n" + "=" * 60)
    print("        TECHNICAL INDICATORS ENGINE: STATUS REPORT")
    print("=" * 60)
    print(f"Engine Version          : {status['engine_version']}")
    print(f"Config Version / Hash   : {status['configuration_version']} ({status['config_hash']})")
    print(f"Price Adjustment Basis  : {status['price_basis']}")
    print(f"Total Universe Symbols  : {status['total_universe_symbols']}")
    print(f"Calculated Symbols      : {status['calculated_symbols']}")
    print(f"Missing Symbols         : {status['missing_symbols']}")
    print(f"Latest Calculated Date  : {status['latest_calculated_date'] or 'None'}")
    print("=" * 60 + "\n")


def handle_show_indicators(ind_service: IndicatorService, symbol: str) -> None:
    """Display latest standardized indicator profile for a symbol."""
    if not symbol:
        print("Error: --symbol is required for show-indicators task.")
        return

    summary = ind_service.get_latest_indicators(symbol)
    if not summary:
        print(f"No calculated indicators found for symbol '{symbol}'. Run calculate-indicators first.")
        return

    print("\n" + "=" * 65)
    print(f"  LATEST TECHNICAL INDICATORS: {symbol} (Date: {summary.date})")
    print("=" * 65)
    print(f"  Data Quality       : {summary.data_quality}")
    print(f"  Price Basis        : {summary.metadata.price_basis}")
    print(f"  Config Version     : {summary.metadata.configuration_version} ({summary.metadata.configuration_hash})")
    print("-" * 65)
    print("  [TREND]")
    print(f"    SMA 20           : {summary.trend.sma_20:.2f}" if summary.trend.sma_20 else "    SMA 20           : None")
    print(f"    SMA 50           : {summary.trend.sma_50:.2f}" if summary.trend.sma_50 else "    SMA 50           : None")
    print(f"    SMA 200          : {summary.trend.sma_200:.2f}" if summary.trend.sma_200 else "    SMA 200          : None")
    print(f"    EMA 20           : {summary.trend.ema_20:.2f}" if summary.trend.ema_20 else "    EMA 20           : None")
    print(f"    EMA 50           : {summary.trend.ema_50:.2f}" if summary.trend.ema_50 else "    EMA 50           : None")
    print(f"    Trend Regime     : {summary.trend.trend_classification}")
    print("-" * 65)
    print("  [MOMENTUM]")
    print(f"    RSI (14)         : {summary.momentum.rsi_14:.2f} ({summary.momentum.rsi_classification})" if summary.momentum.rsi_14 else "    RSI (14)         : None")
    print(f"    MACD Line        : {summary.momentum.macd:.2f}" if summary.momentum.macd else "    MACD Line        : None")
    print(f"    Signal Line      : {summary.momentum.macd_signal:.2f}" if summary.momentum.macd_signal else "    Signal Line      : None")
    print(f"    Histogram        : {summary.momentum.macd_histogram:.2f}" if summary.momentum.macd_histogram else "    Histogram        : None")
    print(f"    Bullish Crossover: {summary.momentum.macd_bullish_crossover}")
    print(f"    Bearish Crossover: {summary.momentum.macd_bearish_crossover}")
    print(f"    ROC (10)         : {summary.momentum.roc_10:.2f}%" if summary.momentum.roc_10 is not None else "    ROC (10)         : None")
    print(f"    ROC (20)         : {summary.momentum.roc_20:.2f}%" if summary.momentum.roc_20 is not None else "    ROC (20)         : None")
    print("-" * 65)
    print("  [VOLATILITY]")
    print(f"    ATR (14)         : {summary.volatility.atr_14:.2f}" if summary.volatility.atr_14 else "    ATR (14)         : None")
    print(f"    Bollinger Upper  : {summary.volatility.bollinger_upper:.2f}" if summary.volatility.bollinger_upper else "    Bollinger Upper  : None")
    print(f"    Bollinger Middle : {summary.volatility.bollinger_middle:.2f}" if summary.volatility.bollinger_middle else "    Bollinger Middle : None")
    print(f"    Bollinger Lower  : {summary.volatility.bollinger_lower:.2f}" if summary.volatility.bollinger_lower else "    Bollinger Lower  : None")
    print(f"    Bandwidth (%)    : {summary.volatility.bollinger_bandwidth:.2f}%" if summary.volatility.bollinger_bandwidth else "    Bandwidth (%)    : None")
    print(f"    Bollinger %B     : {summary.volatility.bollinger_percent_b:.2f}" if summary.volatility.bollinger_percent_b else "    Bollinger %B     : None")
    print(f"    Hist. Vol (Ann.) : {summary.volatility.historical_volatility:.2f}%" if summary.volatility.historical_volatility else "    Hist. Vol (Ann.) : None")
    print("-" * 65)
    print("  [VOLUME]")
    print(f"    Volume SMA (20)  : {summary.volume.volume_sma_20:,.0f}" if summary.volume.volume_sma_20 else "    Volume SMA (20)  : None")
    print(f"    Relative Volume  : {summary.volume.relative_volume:.2f}x ({summary.volume.volume_classification})" if summary.volume.relative_volume else "    Relative Volume  : None")
    print(f"    Price Up/Vol Up  : {summary.volume.price_up_volume_up}")
    print(f"    Price Down/Vol Up: {summary.volume.price_down_volume_up}")
    print("-" * 65)
    print("  [PERFORMANCE]")
    print(f"    Return 1-Day     : {summary.performance.return_1d:+.2f}%" if summary.performance.return_1d is not None else "    Return 1-Day     : None")
    print(f"    Return 1-Week    : {summary.performance.return_1w:+.2f}%" if summary.performance.return_1w is not None else "    Return 1-Week    : None")
    print(f"    Return 1-Month   : {summary.performance.return_1m:+.2f}%" if summary.performance.return_1m is not None else "    Return 1-Month   : None")
    print(f"    Return 3-Month   : {summary.performance.return_3m:+.2f}%" if summary.performance.return_3m is not None else "    Return 3-Month   : None")
    print(f"    Return 1-Year    : {summary.performance.return_1y:+.2f}%" if summary.performance.return_1y is not None else "    Return 1-Year    : None")
    print(f"    Rel. Strength 20d: {summary.performance.relative_strength_20d:+.2f}% pts vs ^NSEI" if summary.performance.relative_strength_20d is not None else "    Rel. Strength 20d: None")
    print(f"    Rel. Strength 60d: {summary.performance.relative_strength_60d:+.2f}% pts vs ^NSEI" if summary.performance.relative_strength_60d is not None else "    Rel. Strength 60d: None")
    print("=" * 65 + "\n")


def handle_validate_indicators(ind_service: IndicatorService, symbol: str = None) -> None:
    """Audit indicator calculations for mathematical sanity and boundaries."""
    symbols = [symbol] if symbol else ind_service.market_service.get_active_symbols()
    print("\n" + "=" * 65)
    print(f"      AUDITING TECHNICAL INDICATOR QUALITY ({len(symbols)} symbols)")
    print("=" * 65)

    summary = {"VALID": 0, "PARTIAL": 0, "INVALID": 0, "FAILED": 0}

    for s in symbols:
        report = ind_service.get_indicator_quality_report(s)
        summary[report.indicator_status] = summary.get(report.indicator_status, 0) + 1
        if report.indicator_status != "VALID" or symbol:
            print(f"Symbol: {s:<15} Status: {report.indicator_status:<8} Bars: {report.total_calculated_bars:<5} Last Date: {report.last_calculated_date or 'N/A'}")
            if report.issues:
                for issue in report.issues[:2]:
                    print(f"  Issue: {issue}")

    print("-" * 65)
    print(f"Indicator Audit Summary: {summary}")
    print("=" * 65 + "\n")


def handle_scan_stocks(scanner_service: ScannerService, universe: str, shortlist_size: int = 10) -> None:
    """Execute a scan over the universe and print formatted executive rankings."""
    print("\n" + "=" * 90)
    print(f"       EXECUTING STOCK SCANNER & QUANTITATIVE RANKING: {universe}")
    print("=" * 90)

    cfg = ScannerConfig(universe=universe, shortlist_size=shortlist_size)
    scan_output = scanner_service.run_scan(universe=universe, config=cfg, save=True)
    summary = scan_output.summary

    print(f"Scan ID            : {summary.scan_id}")
    print(f"Scan Date          : {summary.scan_date}")
    print(f"Universe           : {summary.universe}")
    print(f"Execution Duration : {summary.execution_time_sec:.2f} seconds")
    print(f"Total Constituents : {summary.total_constituents}")
    print(f"Scored Stocks      : {summary.scored_count}")
    print(f"Excluded Stocks    : {summary.excluded_count}")
    print(f"Average Score      : {summary.average_overall_score:.2f} / 100")
    print(f"Median Score       : {summary.median_overall_score:.2f} / 100")
    print(f"Top Candidate      : {summary.highest_scoring_stock}")
    print("-" * 90)

    print("\n" + "=" * 90)
    print(f"                    TOP {len(scan_output.shortlist)} QUANTITATIVELY RANKED STOCKS")
    print("=" * 90)
    header = f"{'Rank':<5} {'Symbol':<14} {'Score':<8} {'Cov %':<7} {'Mom (30)':<9} {'Fund (25)':<10} {'Trnd (20)':<10} {'Vol (15)':<9} {'Volt (10)':<10} {'Verdict':<20}"
    print(header)
    print("-" * 90)

    for item in scan_output.shortlist:
        cs = item.component_scores
        mom_s = f"{cs['momentum'].normalized_score:.1f}" if "momentum" in cs else "N/A"
        fund_s = f"{cs['fundamental'].normalized_score:.1f}" if "fundamental" in cs else "N/A"
        trnd_s = f"{cs['trend'].normalized_score:.1f}" if "trend" in cs else "N/A"
        vol_s = f"{cs['volume_liquidity'].normalized_score:.1f}" if "volume_liquidity" in cs else "N/A"
        volt_s = f"{cs['volatility'].normalized_score:.1f}" if "volatility" in cs else "N/A"

        row = (
            f"{item.rank:<5} "
            f"{item.symbol:<14} "
            f"{item.overall_score:<8.1f} "
            f"{item.overall_coverage:<7.1f} "
            f"{mom_s:<9} "
            f"{fund_s:<10} "
            f"{trnd_s:<10} "
            f"{vol_s:<9} "
            f"{volt_s:<10} "
            f"{item.explanation.verdict.value:<20}"
        )
        print(row)

    print("=" * 90 + "\n")


def handle_show_top_stocks(scanner_service: ScannerService, universe: str, n: int = 10) -> None:
    """Display the top N ranked stocks from the latest stored scan."""
    top_stocks = scanner_service.get_top_stocks(n=n, universe=universe)
    if not top_stocks:
        print(f"\nNo scan results found for universe '{universe}'. Run 'scan-stocks' first.\n")
        return

    print("\n" + "=" * 90)
    print(f"             LATEST TOP {len(top_stocks)} RANKED STOCKS ({universe})")
    print("=" * 90)
    header = f"{'Rank':<5} {'Symbol':<14} {'Score':<8} {'Cov %':<7} {'Mom (30)':<9} {'Fund (25)':<10} {'Trnd (20)':<10} {'Vol (15)':<9} {'Volt (10)':<10} {'Verdict':<20}"
    print(header)
    print("-" * 90)

    for item in top_stocks:
        cs = item.component_scores
        mom_s = f"{cs['momentum'].normalized_score:.1f}" if "momentum" in cs else "N/A"
        fund_s = f"{cs['fundamental'].normalized_score:.1f}" if "fundamental" in cs else "N/A"
        trnd_s = f"{cs['trend'].normalized_score:.1f}" if "trend" in cs else "N/A"
        vol_s = f"{cs['volume_liquidity'].normalized_score:.1f}" if "volume_liquidity" in cs else "N/A"
        volt_s = f"{cs['volatility'].normalized_score:.1f}" if "volatility" in cs else "N/A"

        row = (
            f"{item.rank:<5} "
            f"{item.symbol:<14} "
            f"{item.overall_score:<8.1f} "
            f"{item.overall_coverage:<7.1f} "
            f"{mom_s:<9} "
            f"{fund_s:<10} "
            f"{trnd_s:<10} "
            f"{vol_s:<9} "
            f"{volt_s:<10} "
            f"{item.explanation.verdict.value:<20}"
        )
        print(row)
    print("=" * 90 + "\n")


def handle_show_stock_score(scanner_service: ScannerService, symbol: str, universe: str) -> None:
    """Print complete multi-factor quantitative breakdown and qualitative rationale for a symbol."""
    if not symbol:
        print("\nPlease provide --symbol <TICKER.NS>\n")
        return

    res = scanner_service.get_stock_score(symbol, universe=universe)
    if not res:
        print(f"\nSymbol '{symbol}' not found in latest scan for '{universe}'. Run 'scan-stocks' first.\n")
        return

    print("\n" + "=" * 70)
    print(f"       QUANTITATIVE SCAN BREAKDOWN: {res.symbol} (#{res.rank})")
    print("=" * 70)
    print(f"Company Name        : {res.company_name}")
    print(f"Sector / Industry   : {res.sector or 'N/A'} / {res.industry or 'N/A'}")
    print(f"Overall Score       : {res.overall_score:.2f} / 100")
    print(f"Overall Coverage    : {res.overall_coverage:.1f}%")
    print(f"Verdict             : {res.explanation.verdict.value}")
    print(f"Latest Close Price  : ₹{res.latest_close:.2f}" if res.latest_close else "Latest Close Price  : N/A")
    print(f"Avg Turnover (20d)  : ₹{res.average_daily_turnover_cr:.2f} Cr/day" if res.average_daily_turnover_cr else "Avg Turnover (20d)  : N/A")
    print("-" * 70)
    print("COMPONENT SCORE BREAKDOWN:")
    for comp_name, cs in res.component_scores.items():
        print(f"  [{comp_name.upper():<16}] Raw: {cs.raw_score:>5.1f}/{cs.max_possible_score:<5.1f} | Normalized: {cs.normalized_score:>5.1f}/100 | Weight: {cs.weight:.2f} | Cov: {cs.coverage:.0f}%")
        if cs.sub_metrics:
            metrics_str = ", ".join([f"{k}: {v}" for k, v in list(cs.sub_metrics.items())[:4]])
            print(f"    Sub-metrics: {metrics_str}")

    print("-" * 70)
    print("QUALITATIVE RATIONALE & EXPLANATION:")
    print(f"  Summary: {res.explanation.summary}")
    print(f"  Sector Model: {res.explanation.sector_context}")
    if res.explanation.positive_drivers:
        print("  Positive Drivers:")
        for p in res.explanation.positive_drivers:
            print(f"    (+) {p}")
    if res.explanation.negative_risks:
        print("  Cautionary Risks:")
        for n in res.explanation.negative_risks:
            print(f"    (-) {n}")
    print("=" * 70 + "\n")


def handle_show_excluded_stocks(scanner_service: ScannerService, universe: str) -> None:
    """Print constituents excluded from latest scan with specific failure reasons."""
    excluded = scanner_service.get_excluded_stocks(universe=universe)
    print("\n" + "=" * 75)
    print(f"         EXCLUDED CONSTITUENTS: {universe} ({len(excluded)} stocks)")
    print("=" * 75)
    if not excluded:
        print("All constituents were eligible and successfully scored!")
    else:
        for ex in excluded:
            print(f"Symbol: {ex.symbol:<15} Reason: {ex.exclusion_reason}")
            if ex.missing_fields:
                print(f"  Missing Fields: {ex.missing_fields}")
            if ex.data_quality_issues:
                print(f"  Data Quality Flags: {ex.data_quality_issues}")
    print("=" * 75 + "\n")


def handle_scanner_history(scanner_service: ScannerService, universe: str) -> None:
    """Print past scan runs and metadata."""
    history = scanner_service.storage.list_historical_scans(universe=universe)
    print("\n" + "=" * 80)
    print(f"                 HISTORICAL SCAN RUNS ({universe})")
    print("=" * 80)
    if not history:
        print("No historical scans logged.")
    else:
        header = f"{'Scan ID':<26} {'Date':<12} {'Universe':<10} {'Scored':<8} {'Excl':<6} {'Duration':<10} {'Status':<10}"
        print(header)
        print("-" * 80)
        for h in history:
            print(f"{h['scan_id']:<26} {h['scan_date']:<12} {h['universe']:<10} {h['eligible_count']:<8} {h['excluded_count']:<6} {h['execution_time_sec']:<10.2f} {h['status']:<10}")
    print("=" * 80 + "\n")


def handle_validate_scanner(scanner_service: ScannerService, universe: str) -> None:
    """Validate mathematical and schema invariants of latest scan."""
    latest = scanner_service.get_latest_scan(universe=universe)
    if not latest:
        print(f"\nNo scan found for universe '{universe}'. Run 'scan-stocks' first.\n")
        return

    print("\n" + "=" * 70)
    print(f"        AUDITING SCANNER INTEGRITY FOR SCAN: {latest.scan_id}")
    print("=" * 70)
    report = ScannerValidator.validate_scan_output(latest)
    print(f"Status           : {'VALID (PASS)' if report.is_valid else 'INVALID (FAIL)'}")
    print(f"Checks Passed    : {report.checks_passed}")
    print(f"Total Ranked     : {len(latest.rankings)}")
    print(f"Total Shortlist  : {len(latest.shortlist)}")
    print(f"Total Excluded   : {len(latest.excluded_stocks)}")

    if report.warnings:
        print("\nWarnings:")
        for w in report.warnings:
            print(f"  (!) {w}")
    if report.errors:
        print("\nErrors:")
        for e in report.errors:
            print(f"  (X) {e}")
    print("=" * 70 + "\n")


def _print_watchlist_summary(res) -> None:
    """Helper to print concise pre-market watchlist output to console."""
    print("\n" + "=" * 95)
    print(f"      PRE-MARKET WATCHLIST BUILDER: {res.trading_date} ({res.universe}) | ID: {res.watchlist_id}")
    print("=" * 95)
    print(f"Market Regime   : {res.market_regime.value} (Strength: {res.market_regime_evidence.evidence_strength:.2f})")
    print(f"Regime Notes    : {res.market_regime_evidence.explanation}")
    print(f"Data Snapshot   : {res.data_snapshot_timestamp or 'N/A'} | Stale Flag: {res.is_data_stale} | Config Hash: {res.configuration_hash}")
    print(f"Funnel Counts   : Candidates={res.candidate_count} | Eligible={res.eligible_count} | Selected={res.selected_count} | Rejected={res.rejected_count}")
    print("-" * 95)
    if not res.candidates:
        print("No candidates qualified for the watchlist under current rules.")
    else:
        header = f"{'Rank':<5} {'Symbol':<14} {'Score':<7} {'Setup':<20} {'Trend':<6} {'Mom':<6} {'RS20%':<8} {'ATR%':<7} {'Entry':<9} {'Stop':<9} {'Target':<9} {'R:R':<6}"
        print(header)
        print("-" * 95)
        for c in res.candidates:
            rs20 = c.relative_strength_metrics.get("rs_20d")
            rs_s = f"{rs20:+.1f}" if rs20 is not None else "N/A"
            atrp = c.volatility_metrics.get("atr_pct")
            atr_s = f"{atrp:.2f}" if atrp is not None else "N/A"
            e_s = f"{c.hypothetical_entry:.1f}" if c.hypothetical_entry is not None else "N/A"
            st_s = f"{c.hypothetical_stop:.1f}" if c.hypothetical_stop is not None else "N/A"
            tg_s = f"{c.hypothetical_target:.1f}" if c.hypothetical_target is not None else "N/A"
            rr_s = f"{c.risk_reward_ratio:.2f}" if c.risk_reward_ratio is not None else "N/A"
            print(
                f"{c.rank:<5} {c.symbol:<14} {c.score:<7.1f} {c.setup.setup_type.value:<20} "
                f"{c.score_breakdown.trend_score:<6.0f} {c.score_breakdown.momentum_score:<6.0f} "
                f"{rs_s:<8} {atr_s:<7} {e_s:<9} {st_s:<9} {tg_s:<9} {rr_s:<6}"
            )
    print("=" * 95 + "\n")


def handle_generate_watchlist(
    wl_builder: WatchlistBuilder,
    universe: str,
    trading_date: str = None,
    profile: str = "balanced",
    max_size: int = 10,
) -> None:
    cfg = WatchlistConfig.from_profile(profile, universe=universe, max_watchlist_size=max_size)
    res = wl_builder.generate_watchlist(trading_date=trading_date, config=cfg, save=True, generate_report=True)
    _print_watchlist_summary(res)


def handle_show_watchlist(
    wl_builder: WatchlistBuilder,
    universe: str,
    trading_date: str = None,
    watchlist_id: str = None,
) -> None:
    if watchlist_id:
        res = wl_builder.get_watchlist_by_id(watchlist_id)
    elif trading_date:
        res = wl_builder.get_watchlist_by_date(trading_date, universe=universe)
    else:
        res = wl_builder.get_latest_watchlist(universe=universe)

    if not res:
        print("\nNo matching watchlist found. Run '--task generate-watchlist' first.\n")
        return
    _print_watchlist_summary(res)


def handle_watchlist_history(wl_builder: WatchlistBuilder, universe: str) -> None:
    hist = wl_builder.list_historical_watchlists(universe=universe)
    print("\n" + "=" * 90)
    print(f"                  HISTORICAL WATCHLIST RUNS ({universe})")
    print("=" * 90)
    if not hist:
        print("No historical watchlists stored.")
    else:
        print(f"{'Watchlist ID':<28} {'Date':<12} {'Regime':<16} {'Profile':<15} {'Sel':<5} {'Rej':<5} {'Status':<12}")
        print("-" * 90)
        for h in hist:
            print(
                f"{h['watchlist_id']:<28} {h['trading_date']:<12} {h['market_regime']:<16} "
                f"{h['scoring_profile']:<15} {h['selected_count']:<5} {h['rejected_count']:<5} {h['status']:<12}"
            )
    print("=" * 90 + "\n")


def handle_export_watchlist(
    wl_builder: WatchlistBuilder,
    universe: str,
    output_format: str = "markdown",
    trading_date: str = None,
    watchlist_id: str = None,
) -> None:
    if watchlist_id:
        res = wl_builder.get_watchlist_by_id(watchlist_id)
    elif trading_date:
        res = wl_builder.get_watchlist_by_date(trading_date, universe=universe)
    else:
        res = wl_builder.get_latest_watchlist(universe=universe)

    if not res:
        print("\nNo watchlist available to export.\n")
        return

    if output_format == "json":
        print(WatchlistReportGenerator.to_json(res))
    else:
        print(WatchlistReportGenerator.to_markdown(res))


def _print_trading_summary(res) -> None:
    """Print unified Strategy + Risk summary table to terminal."""
    print("\n" + "=" * 105)
    print(f"    PS-02 STRATEGY & RISK ENGINE: {res.trading_date} ({res.universe}) | Run ID: {res.run_id}")
    print("=" * 105)
    print(f"Watchlist ID   : {res.watchlist_id} | Regime: {res.market_regime.value} | Risk Profile: {res.risk_profile}")
    print(f"Funnel         : Evaluated={res.candidates_evaluated} | Qualified={res.strategy_qualified_count} | Plans={res.valid_plans_count} | Approved={res.approved_count + res.approved_with_restrictions_count} | Rejected={res.rejected_count}")
    print(f"Portfolio      : Equity ₹{res.initial_portfolio.account_equity:,.0f} | Approved Cap ₹{res.initial_portfolio.available_capital - res.projected_portfolio.available_capital:,.0f} | Projected Exp {res.projected_portfolio.current_exposure_pct:.1f}% | KillSwitch: {res.projected_portfolio.risk_state.value}")
    print("-" * 105)
    if not res.final_proposals:
        print("No valid trade plans generated from strategy evaluation.")
    else:
        print(f"{'Symbol':<14} {'Strategy':<16} {'Entry':<9} {'Stop':<9} {'Target':<9} {'R:R':<6} {'Qty':<6} {'Capital':<11} {'RiskAmt':<9} {'Decision':<24}")
        print("-" * 105)
        for p in res.final_proposals:
            tp = p.trade_plan
            rd = p.risk_decision
            print(
                f"{tp.symbol:<14} {tp.strategy_id:<16} {tp.entry_price:<9.2f} {tp.stop_loss:<9.2f} "
                f"{tp.target_price:<9.2f} {tp.reward_risk_ratio:<6.2f} {rd.approved_quantity:<6} "
                f"₹{rd.approved_capital:<10,.0f} ₹{rd.risk_amount:<8,.0f} {rd.decision.value:<24}"
            )
    print("=" * 105 + "\n")


def handle_generate_trade_plans(
    orchestrator: TradingOrchestrator,
    universe: str,
    trading_date: str = None,
    watchlist_id: str = None,
    risk_profile: str = "BALANCED",
) -> None:
    r_cfg = RiskConfig.from_profile(risk_profile)
    res = orchestrator.run_pipeline(
        watchlist_id=watchlist_id,
        trading_date=trading_date,
        universe=universe,
        risk_config=r_cfg,
        save=True,
        generate_report=True,
    )
    _print_trading_summary(res)


def handle_evaluate_strategies(
    orchestrator: TradingOrchestrator,
    universe: str,
    trading_date: str = None,
    watchlist_id: str = None,
) -> None:
    wl = (
        orchestrator.watchlist_builder.get_watchlist_by_id(watchlist_id)
        if watchlist_id
        else (
            orchestrator.watchlist_builder.get_watchlist_by_date(trading_date, universe=universe)
            if trading_date
            else orchestrator.watchlist_builder.get_latest_watchlist(universe=universe)
        )
    )
    if not wl:
        print("\nNo matching watchlist found. Generate watchlist first.\n")
        return

    batch = orchestrator.strategy_service.evaluate_watchlist(wl)
    print("\n" + "=" * 95)
    print(f"    STRATEGY EVALUATION PREVIEW: {batch.trading_date} ({batch.universe}) | Regime: {batch.market_regime.value}")
    print("=" * 95)
    print(f"{'Symbol':<14} {'WL#':<5} {'Applicable':<32} {'Selected':<16} {'Signal':<12} {'Strength':<9}")
    print("-" * 95)
    for cr in batch.candidate_results:
        app_s = ", ".join(cr.applicable_strategies)[:30] if cr.applicable_strategies else "None"
        sel_s = cr.selected_strategy_id or "NO_TRADE"
        print(f"{cr.symbol:<14} {cr.watchlist_rank:<5} {app_s:<32} {sel_s:<16} {cr.signal.signal_type.value:<12} {cr.signal.signal_strength:<9.1f}")
    print("=" * 95 + "\n")


def handle_evaluate_risk(
    orchestrator: TradingOrchestrator,
    trade_plan_id: str,
    risk_profile: str = "BALANCED",
) -> None:
    if not trade_plan_id:
        print("\nPlease specify --trade-plan-id <PLAN_ID>\n")
        return
    plan = orchestrator.storage.load_trade_plan(trade_plan_id)
    if not plan:
        print(f"\nTradePlan '{trade_plan_id}' not found in database.\n")
        return
    r_svc = RiskService(config=RiskConfig.from_profile(risk_profile))
    dec = r_svc.evaluate_single_plan(plan)
    print("\n" + "=" * 75)
    print(f"    RISK ENGINE DECISION: {dec.symbol} ({dec.trade_plan_id})")
    print("=" * 75)
    print(f"Decision          : {dec.decision.value}")
    print(f"Approved Quantity : {dec.approved_quantity} shares (Capital ₹{dec.approved_capital:,.2f})")
    print(f"Risk Amount / %   : ₹{dec.risk_amount:,.2f} ({dec.risk_percentage:.2f}% of equity)")
    print(f"Risk Checks       : {dec.risk_checks}")
    if dec.rejection_reasons:
        print(f"Rejection Reasons : {dec.rejection_reasons}")
    if dec.warnings:
        print(f"Warnings          : {dec.warnings}")
    print(f"Explanation       : {dec.explanation}")
    print("=" * 75 + "\n")


def handle_show_trade_plans(orchestrator: TradingOrchestrator, universe: str, trading_date: str = None) -> None:
    res = (
        orchestrator.storage.load_by_date(trading_date, universe=universe)
        if trading_date
        else orchestrator.storage.load_latest(universe=universe)
    )
    if not res:
        print("\nNo strategy/trade-plan runs found. Run '--task generate-trade-plans' first.\n")
        return
    _print_trading_summary(res)


def handle_show_risk_decisions(orchestrator: TradingOrchestrator, universe: str, trading_date: str = None, output_format: str = "markdown") -> None:
    res = (
        orchestrator.storage.load_by_date(trading_date, universe=universe)
        if trading_date
        else orchestrator.storage.load_latest(universe=universe)
    )
    if not res:
        print("\nNo risk decision runs found.\n")
        return
    if output_format == "json":
        print(TradingReportGenerator.to_json(res))
    else:
        print(TradingReportGenerator.to_markdown(res))


def handle_strategy_history(orchestrator: TradingOrchestrator, universe: str) -> None:
    runs = orchestrator.storage.list_runs(universe=universe)
    print("\n" + "=" * 95)
    print(f"                   STRATEGY & RISK EVALUATION HISTORY ({universe})")
    print("=" * 95)
    if not runs:
        print("No strategy runs persisted yet.")
    else:
        print(f"{'Run ID':<26} {'Date':<12} {'Regime':<15} {'Profile':<12} {'Eval':<5} {'Plans':<6} {'Appr':<5} {'Rej':<5} {'Status'}")
        print("-" * 95)
        for r in runs:
            print(
                f"{r['run_id']:<26} {r['trading_date']:<12} {r['market_regime']:<15} {r['risk_profile']:<12} "
                f"{r['candidates_evaluated']:<5} {r['valid_plans_count']:<6} {r['approved_count']:<5} {r['rejected_count']:<5} {r['status']}"
            )
    print("=" * 95 + "\n")


def handle_risk_report(orchestrator: TradingOrchestrator, universe: str, risk_profile: str = "BALANCED") -> None:
    r_svc = RiskService(config=RiskConfig.from_profile(risk_profile))
    latest = orchestrator.storage.load_latest(universe=universe)
    t_date = latest.trading_date if latest else "2026-11-10"
    ks_status, ks_reason = r_svc.drawdown_monitor.get_kill_switch_status(t_date)
    print("\n" + "=" * 80)
    print("                     PS-02 PAPER PORTFOLIO RISK REPORT")
    print("=" * 80)
    print(f"Active Profile   : {r_svc.config.risk_profile} (Hash: {r_svc.config.compute_hash()})")
    print(f"Starting Capital : ₹{r_svc.config.starting_paper_capital:,.2f}")
    print(f"Risk/Trade Limit : {r_svc.config.max_risk_per_trade_pct}% | Daily Loss Limit: {r_svc.config.max_daily_loss_pct}%")
    print(f"Portfolio Limits : Max Exposure {r_svc.config.max_portfolio_exposure_pct}% | Max Pos {r_svc.config.max_open_positions} | Max Sector {r_svc.config.max_sector_exposure_pct}%")
    print(f"Kill Switch      : {ks_status.value}" + (f" ({ks_reason})" if ks_reason else ""))
    if latest:
        p = latest.projected_portfolio
        print("-" * 80)
        print(f"Latest Run ID    : {latest.run_id} ({latest.trading_date})")
        print(f"Approved Capital : ₹{latest.initial_portfolio.available_capital - p.available_capital:,.2f} | Projected Exposure: {p.current_exposure_pct:.2f}% ({len(p.open_positions)} pos)")
    print("=" * 80 + "\n")


def handle_run_backtest(
    bt_service: BacktestService,
    universe: str,
    start_date: str,
    end_date: str,
    initial_capital: float,
    risk_profile: str,
    strategy_id: Optional[str] = None,
) -> None:
    if strategy_id:
        res = bt_service.run_individual_strategy_backtest(
            strategy_id=strategy_id,
            universe=universe,
            start_date=start_date,
            end_date=end_date,
            initial_capital=initial_capital,
            risk_profile=risk_profile,
            save=True,
            generate_report=True,
        )
    else:
        cfg = BacktestConfig(
            backtest_name=f"{universe}_portfolio_{risk_profile}",
            universe=universe,
            start_date=start_date,
            end_date=end_date,
            initial_capital=initial_capital,
            risk_profile=risk_profile,
            risk_config=bt_service._risk_config_for_profile(risk_profile),
            strategy_config=StrategyConfig(risk_profile=risk_profile),
            watchlist_config=WatchlistConfig(universe=universe),
        )
        res = bt_service.run_backtest(cfg, save=True, generate_report=True)
    print(BacktestReportGenerator.to_markdown(res, max_trades_rows=20))


def handle_compare_strategies(
    bt_service: BacktestService,
    universe: str,
    start_date: str,
    end_date: str,
    initial_capital: float,
    risk_profile: str,
) -> None:
    results = bt_service.compare_strategies(
        universe=universe,
        start_date=start_date,
        end_date=end_date,
        initial_capital=initial_capital,
        risk_profile=risk_profile,
        save=True,
    )
    print(BacktestReportGenerator.comparison_to_markdown(results))


def handle_show_backtest(
    bt_service: BacktestService,
    universe: str,
    backtest_id: Optional[str] = None,
) -> None:
    res = (
        bt_service.storage.load_by_id(backtest_id)
        if backtest_id
        else bt_service.storage.load_latest(universe=universe)
    )
    if not res:
        print(f"No backtest found (universe={universe}, backtest_id={backtest_id}).")
        return
    print(BacktestReportGenerator.to_markdown(res, max_trades_rows=30))


def handle_backtest_trades(
    bt_service: BacktestService,
    universe: str,
    backtest_id: Optional[str] = None,
    limit: int = 50,
) -> None:
    res = (
        bt_service.storage.load_by_id(backtest_id)
        if backtest_id
        else bt_service.storage.load_latest(universe=universe)
    )
    if not res:
        print(f"No backtest found (universe={universe}, backtest_id={backtest_id}).")
        return
    print(f"\nTrades for {res.run.backtest_id} ({len(res.trades)} closed trades):")
    print(f"{'ID':<16} {'Symbol':<13} {'Strategy':<16} {'Entry':<11} {'Exit':<11} {'Qty':<5} {'Net P&L':>11} {'R':>6} {'Reason'}")
    print("-" * 105)
    for t in res.trades[:limit]:
        r_str = f"{t.realized_r_multiple:+.2f}" if t.realized_r_multiple is not None else "N/A"
        print(
            f"{t.trade_id:<16} {t.symbol:<13} {t.strategy_id:<16} {t.entry_date:<11} {t.exit_date:<11} "
            f"{t.quantity:<5} ₹{t.net_pnl:>+9,.2f} {r_str:>6} {t.exit_reason}"
        )


def handle_backtest_metrics(
    bt_service: BacktestService,
    universe: str,
    backtest_id: Optional[str] = None,
) -> None:
    res = (
        bt_service.storage.load_by_id(backtest_id)
        if backtest_id
        else bt_service.storage.load_latest(universe=universe)
    )
    if not res:
        print(f"No backtest found (universe={universe}, backtest_id={backtest_id}).")
        return
    m = res.metrics
    b = res.benchmark_comparison
    print(f"\n=== Performance Metrics ({res.run.backtest_id}) ===")
    print(f"Period          : {res.run.start_date} -> {res.run.end_date} ({m.trading_sessions} sessions)")
    print(f"Final Equity    : ₹{m.final_equity:,.2f} (Return: {m.total_return_pct:+.2f}%, Net P&L: ₹{m.net_pnl:+,.2f})")
    print(f"CAGR            : {m.cagr_pct if m.cagr_pct is not None else 'N/A'}% | Max DD: {m.maximum_drawdown_pct:.2f}% | Sharpe: {m.sharpe_ratio} | Sortino: {m.sortino_ratio}")
    print(f"Trades          : {m.total_trades} (Win {m.win_rate_pct:.1f}% | PF: {m.profit_factor} | Expectancy: ₹{m.expectancy:+,.2f})")
    print(f"Costs           : Tx ₹{m.total_transaction_costs:,.2f} | Slippage ₹{m.total_slippage_cost:,.2f}")
    print(f"Benchmark ({b.benchmark_symbol}): {b.benchmark_total_return_pct}% | Excess: {b.excess_return_pct}%")


def handle_backtest_history(bt_service: BacktestService, universe: str, limit: int = 20) -> None:
    runs = bt_service.storage.list_runs(universe=universe, limit=limit)
    print("\n" + "=" * 105)
    print(f"                     PS-02 BACKTEST RUN HISTORY ({universe})")
    print("=" * 105)
    if not runs:
        print("No backtest runs persisted yet.")
    else:
        print(f"{'Backtest ID':<24} {'Start':<11} {'End':<11} {'Trades':>6} {'Ret %':>8} {'MaxDD %':>8} {'Sharpe':>7} {'Status'}")
        print("-" * 105)
        for r in runs:
            sh = f"{r['sharpe_ratio']:.2f}" if r.get("sharpe_ratio") is not None else "N/A"
            print(
                f"{r['backtest_id']:<24} {r['start_date']:<11} {r['end_date']:<11} "
                f"{r['total_trades']:>6} {r['total_return_pct']:>+7.2f}% {r['maximum_drawdown_pct']:>7.2f}% {sh:>7} {r['status']}"
            )
    print("=" * 105 + "\n")


def handle_export_backtest(
    bt_service: BacktestService,
    universe: str,
    output_format: str = "markdown",
    backtest_id: Optional[str] = None,
) -> None:
    res = (
        bt_service.storage.load_by_id(backtest_id)
        if backtest_id
        else bt_service.storage.load_latest(universe=universe)
    )
    if not res:
        print(f"No backtest found (universe={universe}, backtest_id={backtest_id}).")
        return
    if output_format == "json":
        print(BacktestReportGenerator.to_json(res))
    else:
        print(BacktestReportGenerator.to_markdown(res))


def handle_backtest_cost_sensitivity(
    bt_service: BacktestService,
    universe: str,
    start_date: str,
    end_date: str,
    initial_capital: float,
    risk_profile: str,
) -> None:
    cfg = BacktestConfig(
        backtest_name=f"{universe}_cost_sensitivity_{risk_profile}",
        universe=universe,
        start_date=start_date,
        end_date=end_date,
        initial_capital=initial_capital,
        risk_profile=risk_profile,
        risk_config=bt_service._risk_config_for_profile(risk_profile),
        strategy_config=StrategyConfig(risk_profile=risk_profile),
        watchlist_config=WatchlistConfig(universe=universe),
    )
    scenarios = bt_service.run_cost_sensitivity(cfg, slippage_bps_levels=[0.0, 5.0, 20.0], save=False)
    print(BacktestReportGenerator.sensitivity_to_markdown(scenarios))


def _resolve_paper_account_id(pt: PaperTradingService, account_ref: Optional[str]) -> str:
    if not account_ref:
        accounts = pt.accounts.list_accounts()
        if not accounts:
            raise ValueError("No paper accounts exist. Create one first with --task create-paper-account --name default.")
        return accounts[0].account_id
    acc = pt.accounts.resolve_account(account_ref)
    if acc is None:
        raise ValueError(f"Paper account '{account_ref}' not found.")
    return acc.account_id


def handle_create_paper_account(
    pt: PaperTradingService,
    name: str,
    capital: float,
    account_type: str,
    risk_profile: str,
    universe: str,
) -> None:
    acc = pt.accounts.create_account(
        name=name,
        initial_capital=capital,
        account_type=AccountType(account_type),
        risk_profile=risk_profile,
        universe=universe,
    )
    print(
        f"Created paper account: {acc.account_id} (name='{acc.account_name}', "
        f"type={acc.account_type.value}, capital=₹{acc.initial_capital:,.2f}, profile={acc.config.risk_profile})"
    )


def handle_list_paper_accounts(pt: PaperTradingService) -> None:
    accounts = pt.accounts.list_accounts()
    print("\n" + "=" * 105)
    print("                               PS-03 ISOLATED PAPER TRADING ACCOUNTS")
    print("=" * 105)
    if not accounts:
        print("No paper accounts created yet.")
    else:
        print(f"{'Account ID':<24} {'Name':<18} {'Type':<17} {'Status':<10} {'KillSwitch':<11} {'Cash ₹':>14} {'Equity ₹':>14}")
        print("-" * 105)
        for a in accounts:
            print(
                f"{a.account_id:<24} {a.account_name:<18} {a.account_type.value:<17} {a.account_status.value:<10} "
                f"{a.kill_switch_state.value:<11} {a.current_cash:>14,.2f} {a.total_equity:>14,.2f}"
            )
    print("=" * 105 + "\n")


def handle_show_paper_account(pt: PaperTradingService, account_ref: Optional[str]) -> None:
    acc_id = _resolve_paper_account_id(pt, account_ref)
    acc = pt.broker.get_account(acc_id)
    assert acc is not None
    bal = pt.broker.get_balance(acc_id)
    print(f"\n=== Paper Account {acc.account_id} ('{acc.account_name}') ===")
    print(f"Type / Status   : {acc.account_type.value} / {acc.account_status.value}")
    print(f"Risk Profile    : {acc.config.risk_profile} | Kill Switch: {acc.kill_switch_state.value} ({acc.kill_switch_reason})")
    print(f"Cash / Available: ₹{bal['current_cash']:,.2f} / ₹{bal['available_cash']:,.2f} (Reserved: ₹{bal['reserved_cash']:,.2f})")
    print(f"Deployed / Eq   : ₹{bal['deployed_capital']:,.2f} / ₹{bal['total_equity']:,.2f}")
    print(f"Realized / Unr  : ₹{bal['realized_pnl']:+,.2f} / ₹{bal['unrealized_pnl']:+,.2f}")
    print(f"Config Hash     : {acc.config_hash}")


def main():
    parser = argparse.ArgumentParser(
        description="NIFTY 50 Market Data, Technical Indicators, Scanner & Watchlist CLI",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "--task",
        required=True,
        choices=[
            # Market Data Tasks
            "status",
            "validate",
            "fetch-all",
            "update-prices",
            "update-fundamentals",
            "init-db",
            "schedule",
            # Technical Indicators Tasks
            "calculate-indicators",
            "update-indicators",
            "recalculate-indicators",
            "validate-indicators",
            "show-indicators",
            "indicator-status",
            # Stock Scanner Tasks
            "scan-stocks",
            "scan-stock",
            "show-top-stocks",
            "show-stock-score",
            "show-excluded-stocks",
            "scanner-history",
            "validate-scanner",
            # Pre-Market Watchlist Builder Tasks
            "generate-watchlist",
            "show-watchlist",
            "watchlist-history",
            "export-watchlist",
            # Strategy & Risk Management Tasks
            "generate-trade-plans",
            "evaluate-strategies",
            "evaluate-risk",
            "show-trade-plans",
            "show-risk-decisions",
            "strategy-history",
            "risk-report",
            "reset-kill-switch",
            # Backtesting Tasks
            "run-backtest",
            "compare-strategies",
            "show-backtest",
            "backtest-trades",
            "backtest-metrics",
            "backtest-history",
            "export-backtest",
            "backtest-cost-sensitivity",
            # Paper Trading Tasks (PS-03)
            "create-paper-account",
            "paper-accounts",
            "show-paper-account",
            "start-paper-trading",
            "stop-paper-trading",
            "pause-paper-trading",
            "resume-paper-trading",
            "run-paper-cycle",
            "paper-submit-order",
            "paper-orders",
            "paper-order-details",
            "paper-cancel-order",
            "paper-positions",
            "paper-status",
            "paper-health",
            "paper-reconcile",
            "paper-kill-switch",
            "paper-daily-report",
            "paper-performance",
            "paper-history",
            "export-paper-report",
            # Market Feed & Forward Validation Tasks (PS-04)
            "feed-config",
            "feed-providers",
            "feed-capabilities",
            "start-market-feed",
            "stop-market-feed",
            "feed-status",
            "feed-health",
            "fetch-live-quotes",
            "fetch-intraday-data",
            "validate-market-data",
            "start-forward-recorder",
            "stop-forward-recorder",
            "forward-data-status",
            "forward-data-history",
            "feed-quality-report",
            "feed-availability-report",
            "feed-gap-report",
            "compare-feed-providers",
            "forward-validation-report",
            "portfolio-status",
            "portfolio-positions",
            "portfolio-exposure",
            "portfolio-risk",
            "portfolio-drawdown",
            "portfolio-snapshot",
            "portfolio-history",
            "portfolio-alerts",
            "portfolio-reconcile",
            "portfolio-report",
            "portfolio-monitoring-report",
            "portfolio-monitor",
            "trade-journal-sync",
            "trade-journal-status",
            "trade-journal-list",
            "trade-journal-open",
            "trade-journal-closed",
            "trade-journal-detail",
            "trade-journal-performance",
            "trade-journal-execution",
            "trade-journal-strategy",
            "trade-journal-quality",
            "trade-journal-reconcile",
            "trade-journal-report",
            "research-strategy-registry",
            "research-register-strategy",
            "research-baseline",
            "research-experiment-create",
            "research-parameter-search",
            "research-walk-forward",
            "research-out-of-sample",
            "research-robustness",
            "research-cost-sensitivity",
            "research-regime-analysis",
            "research-compare-strategies",
            "research-statistical-validation",
            "research-promotion-review",
            "research-paper-trial-status",
            "research-report",
            "news-source-registry",
            "news-ingest",
            "news-ingest-nse",
            "news-ingest-rss",
            "news-ingest-symbol",
            "news-process-pending",
            "news-deduplicate",
            "news-classify",
            "news-sentiment",
            "news-events",
            "news-company-intelligence",
            "news-market-intelligence",
            "news-event-impact",
            "news-research-dataset",
            "news-data-quality",
            "news-source-health",
            "news-report",
            "news-backfill-nse",
            "news-backfill-status",
            "news-historical-quality-audit",
            "news-event-dataset-build",
            "news-event-study",
            "news-event-policy-list",
            "news-event-aware-experiment",
            "news-event-aware-walk-forward",
            "news-event-aware-report",
            "news-forward-collect",
            "news-forward-health",
            "portfolio-candidates",
            "portfolio-rank",
            "portfolio-correlations",
            "portfolio-optimize",
            "portfolio-allocate",
            "portfolio-risk-report",
            "portfolio-rebalance",
            "portfolio-research",
            "portfolio-walk-forward",
            "portfolio-robustness",
            "portfolio-construction-report",
            "portfolio-config",
            "execution-quality",
            "execution-cost-analysis",
            "execution-slippage-analysis",
            "execution-liquidity-analysis",
            "execution-fill-analysis",
            "execution-market-impact",
            "execution-capacity",
            "execution-simulate",
            "execution-policy-list",
            "execution-policy-compare",
            "execution-strategy-research",
            "execution-walk-forward",
            "execution-robustness",
            "execution-portfolio-analysis",
            "execution-report",
            "strategy-intelligence",
            "strategy-universe",
            "strategy-eligibility",
            "strategy-ranking",
            "strategy-performance",
            "strategy-correlation",
            "strategy-regime-analysis",
            "strategy-allocation",
            "strategy-adaptive-allocation",
            "strategy-multi-portfolio",
            "strategy-walk-forward",
            "strategy-robustness",
            "strategy-capital-budget",
            "strategy-cost-aware-allocation",
            "strategy-intelligence-report",
            "agent-status",
            "agent-live-check",
            "agent-run",
            "paper-hackathon-demo",
        ],
        help="Task to execute.",
    )
    parser.add_argument(
        "--universe",
        default="NIFTY_50",
        choices=["NIFTY_50", "NIFTY_100"],
        help="Stock universe (default: NIFTY_50).",
    )
    parser.add_argument(
        "--symbol",
        default=None,
        help="Specific stock symbol (e.g., RELIANCE.NS).",
    )
    parser.add_argument(
        "--top",
        type=int,
        default=10,
        help="Number of top candidates to display / max watchlist size (default: 10).",
    )
    parser.add_argument(
        "--date",
        default=None,
        help="Target trading date YYYY-MM-DD (used for historical or scheduled evaluation).",
    )
    parser.add_argument(
        "--profile",
        default="balanced",
        choices=["balanced", "trend_momentum", "breakout_focus", "mean_reversion"],
        help="Watchlist scoring profile (default: balanced).",
    )
    parser.add_argument(
        "--risk-profile",
        default="BALANCED",
        choices=["CONSERVATIVE", "BALANCED", "AGGRESSIVE"],
        help="Risk Engine profile (default: BALANCED).",
    )
    parser.add_argument(
        "--watchlist-id",
        default=None,
        help="Specific watchlist ID for inspection or export.",
    )
    parser.add_argument(
        "--trade-plan-id",
        default=None,
        help="Specific TradePlan ID for standalone risk evaluation.",
    )
    parser.add_argument(
        "--output-format",
        default="markdown",
        choices=["markdown", "json", "csv"],
        help="Export output format (default: markdown).",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Force full downloads or recalculations bypassing incremental cache.",
    )
    parser.add_argument(
        "--start-date",
        default="2024-01-01",
        help="Backtest start date YYYY-MM-DD (default: 2024-01-01).",
    )
    parser.add_argument(
        "--end-date",
        default="2026-10-31",
        help="Backtest end date YYYY-MM-DD (default: 2026-10-31).",
    )
    parser.add_argument(
        "--initial-capital",
        type=float,
        default=1_000_000.0,
        help="Initial backtest capital in INR (default: 1000000.0).",
    )
    parser.add_argument(
        "--strategy",
        default=None,
        help="Specific strategy ID to isolate in backtest (e.g., trend_following).",
    )
    parser.add_argument(
        "--backtest-id",
        default=None,
        help="Specific backtest ID for inspection or export.",
    )
    # Paper Trading CLI Arguments (PS-03)
    parser.add_argument("--name", default="default", help="Paper account name (default: default).")
    parser.add_argument("--capital", type=float, default=1_000_000.0, help="Initial paper account capital (default: 1000000.0).")
    parser.add_argument(
        "--account-type",
        default="DEFAULT",
        choices=["DEFAULT", "STRATEGY_ISOLATED", "EXPERIMENTAL"],
        help="Paper account classification.",
    )
    parser.add_argument("--account-id", default=None, help="Target paper account ID or name.")
    parser.add_argument(
        "--mode",
        default="SIGNAL_ONLY",
        choices=["SIGNAL_ONLY", "MANUAL", "AUTOMATED_PAPER"],
        help="Paper trading execution mode (default: SIGNAL_ONLY).",
    )
    parser.add_argument("--confirm", action="store_true", help="Explicit confirmation flag required for AUTOMATED_PAPER.")
    parser.add_argument("--side", default="BUY", choices=["BUY", "SELL"], help="Order side for manual paper order.")
    parser.add_argument(
        "--order-type",
        default="MARKET",
        choices=["MARKET", "LIMIT", "STOP_MARKET", "STOP_LIMIT"],
        help="Order type for manual paper order.",
    )
    parser.add_argument("--quantity", type=int, default=1, help="Order quantity for manual paper order.")
    parser.add_argument("--limit-price", type=float, default=None, help="Limit price for LIMIT / STOP_LIMIT orders.")
    parser.add_argument("--trigger-price", type=float, default=None, help="Trigger price for STOP_MARKET / STOP_LIMIT orders.")
    parser.add_argument("--tif", default="DAY", choices=["DAY", "GTC"], help="Order Time-In-Force.")
    parser.add_argument("--order-id", default=None, help="Specific paper order ID.")
    parser.add_argument("--recover", action="store_true", help="Explicitly recover a HALTED paper account kill switch.")
    # Market Feed CLI Arguments (PS-04)
    parser.add_argument(
        "--provider",
        default="yfinance_delayed",
        help="Market feed provider name (e.g., yfinance_delayed, local_eod_store).",
    )
    parser.add_argument(
        "--interval",
        default="1m",
        choices=["1m", "5m", "1d"],
        help="Polling bar interval for intraday/daily retrieval (default: 1m).",
    )
    # Portfolio Monitoring CLI Arguments (PS-05)
    parser.add_argument("--account", default=None, help="Target paper account ID or name for PS-05 monitoring.")
    parser.add_argument("--ack-alert", default=None, help="Alert ID to acknowledge cleanly.")
    parser.add_argument("--resolve-alert", default=None, help="Alert ID to resolve cleanly.")
    parser.add_argument("--snapshot", action="store_true", help="Persist monitoring snapshot when running monitor/report.")
    parser.add_argument("--live-feed", action="store_true", help="Attempt live PS-04 fetch before monitoring evaluation.")
    # Trade Journal CLI Arguments (PS-06)
    parser.add_argument("--trade-id", default=None, help="Target trade ID for trade-journal-detail or annotation.")
    parser.add_argument("--trade-status", default=None, help="Filter journal entries by TradeLifecycleStatus.")
    parser.add_argument("--from-date", default=None, help="Start date filter YYYY-MM-DD for journal queries.")
    parser.add_argument("--to-date", default=None, help="End date filter YYYY-MM-DD for journal queries.")
    parser.add_argument("--note", default=None, help="Optional manual review note to attach to --trade-id.")
    # Strategy Research CLI Arguments (PS-07)
    parser.add_argument("--experiment", default=None, help="Research experiment ID.")
    parser.add_argument("--exp-type", default="BASELINE", help="ExperimentType when creating a research experiment.")
    parser.add_argument("--budget", type=int, default=6, help="Bounded candidate search budget (default: 6).")
    parser.add_argument("--method", default="random", choices=["random", "grid"], help="Parameter search method.")
    parser.add_argument("--seed", type=int, default=42, help="Deterministic random seed for research runs.")
    parser.add_argument("--promotion-id", default=None, help="Promotion decision ID for review or trial launch.")
    parser.add_argument("--trial-id", default=None, help="Paper trial ID for status evaluation.")
    # News Intelligence CLI Arguments (PS-08)
    parser.add_argument("--event-id", default=None, help="Specific structured financial event ID for PS-08.")
    parser.add_argument("--as-of", default=None, help="Point-in-time UTC/ISO cutoff timestamp for no-look-ahead PS-08 queries.")
    parser.add_argument("--sector", default=None, help="Sector filter for PS-08 sector intelligence.")
    parser.add_argument("--historical", action="store_true", help="Fetch historical NSE disclosures across --start-date..--end-date.")
    # Event Risk Research CLI Arguments (PS-08A)
    parser.add_argument("--policy", default="POL_B_EARNINGS_WINDOW", help="Event-risk policy ID for PS-08A experiments.")
    parser.add_argument("--job-id", default=None, help="Backfill job ID for PS-08A status or resume.")
    parser.add_argument("--study-id", default=None, help="Event study ID for PS-08A inspection.")
    parser.add_argument("--max-windows", type=int, default=None, help="Bounded symbol-window cap per PS-08A backfill execution.")
    parser.add_argument(
        "--backfill-mode",
        default="CURRENT_NIFTY50_BACKFILL",
        choices=["CURRENT_NIFTY50_BACKFILL", "POINT_IN_TIME_NIFTY50"],
        help="Universe survivorship mode for PS-08A historical disclosure research.",
    )
    # Portfolio Construction CLI Arguments (PS-09)
    parser.add_argument(
        "--optimizer",
        default="equal_weight",
        choices=[o.value for o in OptimizerType],
        help="Portfolio optimizer method for PS-09.",
    )
    parser.add_argument(
        "--cov-method",
        default="LEDOIT_WOLF",
        choices=[c.value for c in CovarianceMethod],
        help="Covariance estimator method for PS-09.",
    )
    parser.add_argument(
        "--rebalance-mode",
        default="THRESHOLD_BASED",
        choices=[r.value for r in RebalanceMode],
        help="Portfolio rebalance simulation mode for PS-09.",
    )
    parser.add_argument("--as-of-date", default=None, help="Historical decision date YYYY-MM-DD for PS-09/PS-10.")
    parser.add_argument("--holdout-months", type=int, default=1, help="Untouched holdout period in months for PS-09/PS-10 walk-forward.")
    # Execution Quality Research CLI Arguments (PS-10)
    parser.add_argument("--exec-policy", default=None, help="Specific PS-10 execution policy ID(s), comma-separated.")
    parser.add_argument(
        "--order-style",
        default="MARKET",
        choices=[e.value for e in ExecutionOrderStyle],
        help="Execution simulation order style for PS-10.",
    )
    parser.add_argument("--ps09-run-id", default=None, help="PS-09 Allocation Run ID for PS-10 portfolio capacity check.")
    # Strategy Intelligence & Adaptive Allocation CLI Arguments (PS-11)
    parser.add_argument(
        "--alloc-method",
        default="ALLOC_A_EQUAL_WEIGHT",
        choices=[m.value for m in AllocationMethodType],
        help="Allocation method for PS-11 multi-strategy portfolio / capital budget.",
    )
    parser.add_argument(
        "--conflict-policy",
        default="NET_COMPATIBLE_EXPOSURE",
        choices=[c.value for c in SignalConflictPolicy],
        help="Deterministic conflict-resolution policy for PS-11 multi-strategy portfolio.",
    )

    args = parser.parse_args()

    # Always ensure database schema is ready
    init_db()

    service = MarketDataService(active_universe=args.universe)
    ind_service = IndicatorService(market_service=service)
    scanner_service = ScannerService(market_data_service=service, indicator_service=ind_service)
    wl_builder = WatchlistBuilder(
        market_data_service=service,
        indicator_service=ind_service,
        scanner_service=scanner_service,
    )
    orchestrator = TradingOrchestrator(
        watchlist_builder=wl_builder,
        market_data_service=service,
        indicator_service=ind_service,
    )

    # Market Data Dispatch
    if args.task == "status":
        handle_status(service)

    elif args.task == "validate":
        handle_validate(service, symbol=args.symbol)

    elif args.task == "init-db":
        logger.info(f"Initializing database and syncing universe {args.universe}...")
        u_info = service.universe_mgr.sync_universe_to_database()
        logger.info(f"Synced {u_info['constituents_count']} constituents from {u_info['source']}.")

    elif args.task == "fetch-all":
        logger.info(f"Executing fetch-all for universe: {args.universe}...")
        res = service.refresh_all_data(universe=args.universe, force_full=args.force)
        logger.info(f"Fetch-all complete! Run ID: {res['run_id']}")

    elif args.task == "update-prices":
        logger.info(f"Updating prices for universe: {args.universe}...")
        res = service.refresh_prices(force_full=args.force)
        logger.info(f"Price update complete! Successful: {res['successful']}, Records: {res['records_count']}")

    elif args.task == "update-fundamentals":
        logger.info(f"Updating fundamentals for universe: {args.universe}...")
        res = service.refresh_fundamentals(force=args.force)
        logger.info(f"Fundamentals update complete! Successful: {res['successful']}")

    elif args.task == "schedule":
        logger.info("Starting background scheduler in blocking mode (Ctrl+C to stop)...")
        scheduler = MarketDataScheduler(service=service, blocking=True)
        try:
            scheduler.start()
        except (KeyboardInterrupt, SystemExit):
            logger.info("Scheduler interrupted by user. Stopping gracefully...")
            scheduler.shutdown()

    # Technical Indicators Dispatch
    elif args.task == "calculate-indicators":
        if args.symbol:
            logger.info(f"Calculating indicators for {args.symbol} (force={args.force})...")
            success, count, msg = ind_service.calculate_stock_indicators(args.symbol, force_full=args.force)
            logger.info(f"Result for {args.symbol}: {msg} (Saved: {count} bars)")
        else:
            logger.info(f"Calculating indicators for active universe {args.universe} (force={args.force})...")
            summary = ind_service.calculate_universe_indicators(force_full=args.force)
            logger.info(f"Universe calculation complete: {summary.successful}/{summary.total_symbols} successful.")

    elif args.task == "update-indicators":
        if args.symbol:
            success, count, msg = ind_service.update_stock_indicators(args.symbol)
            logger.info(f"Updated {args.symbol}: {msg}")
        else:
            summary = ind_service.update_universe_indicators()
            logger.info(f"Universe incremental update complete: {summary.successful}/{summary.total_symbols} updated.")

    elif args.task == "recalculate-indicators":
        if args.symbol:
            success, count, msg = ind_service.recalculate_stock_indicators(args.symbol)
            logger.info(f"Recalculated {args.symbol}: {msg}")
        else:
            summary = ind_service.calculate_universe_indicators(force_full=True)
            logger.info(f"Universe recalculation complete: {summary.successful}/{summary.total_symbols} recalculated.")

    elif args.task == "validate-indicators":
        handle_validate_indicators(ind_service, symbol=args.symbol)

    elif args.task == "show-indicators":
        handle_show_indicators(ind_service, symbol=args.symbol)

    elif args.task == "indicator-status":
        handle_indicator_status(ind_service)

    # Stock Scanner Dispatch
    elif args.task == "scan-stocks":
        handle_scan_stocks(scanner_service, universe=args.universe, shortlist_size=args.top)

    elif args.task == "scan-stock" or args.task == "show-stock-score":
        sym = args.symbol
        if not sym:
            print("Please specify --symbol <TICKER.NS>")
        else:
            handle_show_stock_score(scanner_service, symbol=sym, universe=args.universe)

    elif args.task == "show-top-stocks":
        handle_show_top_stocks(scanner_service, universe=args.universe, n=args.top)

    elif args.task == "show-excluded-stocks":
        handle_show_excluded_stocks(scanner_service, universe=args.universe)

    elif args.task == "scanner-history":
        handle_scanner_history(scanner_service, universe=args.universe)

    elif args.task == "validate-scanner":
        handle_validate_scanner(scanner_service, universe=args.universe)

    # Pre-Market Watchlist Builder Dispatch
    elif args.task == "generate-watchlist":
        handle_generate_watchlist(
            wl_builder,
            universe=args.universe,
            trading_date=args.date,
            profile=args.profile,
            max_size=args.top,
        )

    elif args.task == "show-watchlist":
        handle_show_watchlist(
            wl_builder,
            universe=args.universe,
            trading_date=args.date,
            watchlist_id=args.watchlist_id,
        )

    elif args.task == "watchlist-history":
        handle_watchlist_history(wl_builder, universe=args.universe)

    elif args.task == "export-watchlist":
        handle_export_watchlist(
            wl_builder,
            universe=args.universe,
            output_format=args.output_format,
            trading_date=args.date,
            watchlist_id=args.watchlist_id,
        )

    # Strategy & Risk Management Dispatch
    elif args.task == "generate-trade-plans":
        handle_generate_trade_plans(
            orchestrator,
            universe=args.universe,
            trading_date=args.date,
            watchlist_id=args.watchlist_id,
            risk_profile=args.risk_profile,
        )

    elif args.task == "evaluate-strategies":
        handle_evaluate_strategies(
            orchestrator,
            universe=args.universe,
            trading_date=args.date,
            watchlist_id=args.watchlist_id,
        )

    elif args.task == "evaluate-risk":
        handle_evaluate_risk(
            orchestrator,
            trade_plan_id=args.trade_plan_id,
            risk_profile=args.risk_profile,
        )

    elif args.task == "show-trade-plans":
        handle_show_trade_plans(
            orchestrator,
            universe=args.universe,
            trading_date=args.date,
        )

    elif args.task == "show-risk-decisions":
        handle_show_risk_decisions(
            orchestrator,
            universe=args.universe,
            trading_date=args.date,
            output_format=args.output_format,
        )

    elif args.task == "strategy-history":
        handle_strategy_history(orchestrator, universe=args.universe)

    elif args.task == "risk-report":
        handle_risk_report(orchestrator, universe=args.universe, risk_profile=args.risk_profile)

    elif args.task == "reset-kill-switch":
        RiskService().drawdown_monitor.reset_kill_switch()
        print("Risk Kill Switch explicitly reset to ACTIVE.")

    # Backtesting Dispatch
    elif args.task == "run-backtest":
        bt_service = BacktestService()
        handle_run_backtest(
            bt_service,
            universe=args.universe,
            start_date=args.start_date,
            end_date=args.end_date,
            initial_capital=args.initial_capital,
            risk_profile=args.risk_profile,
            strategy_id=args.strategy,
        )

    elif args.task == "compare-strategies":
        bt_service = BacktestService()
        handle_compare_strategies(
            bt_service,
            universe=args.universe,
            start_date=args.start_date,
            end_date=args.end_date,
            initial_capital=args.initial_capital,
            risk_profile=args.risk_profile,
        )

    elif args.task == "show-backtest":
        bt_service = BacktestService()
        handle_show_backtest(bt_service, universe=args.universe, backtest_id=args.backtest_id)

    elif args.task == "backtest-trades":
        bt_service = BacktestService()
        handle_backtest_trades(
            bt_service,
            universe=args.universe,
            backtest_id=args.backtest_id,
            limit=args.top if args.top else 50,
        )

    elif args.task == "backtest-metrics":
        bt_service = BacktestService()
        handle_backtest_metrics(bt_service, universe=args.universe, backtest_id=args.backtest_id)

    elif args.task == "backtest-history":
        bt_service = BacktestService()
        handle_backtest_history(bt_service, universe=args.universe, limit=args.top if args.top else 20)

    elif args.task == "export-backtest":
        bt_service = BacktestService()
        handle_export_backtest(
            bt_service,
            universe=args.universe,
            output_format=args.output_format,
            backtest_id=args.backtest_id,
        )

    elif args.task == "backtest-cost-sensitivity":
        bt_service = BacktestService()
        handle_backtest_cost_sensitivity(
            bt_service,
            universe=args.universe,
            start_date=args.start_date,
            end_date=args.end_date,
            initial_capital=args.initial_capital,
            risk_profile=args.risk_profile,
        )

    # Paper Trading Dispatch (PS-03)
    elif args.task == "create-paper-account":
        pt = PaperTradingService()
        handle_create_paper_account(
            pt,
            name=args.name,
            capital=args.capital,
            account_type=args.account_type,
            risk_profile=args.risk_profile,
            universe=args.universe,
        )

    elif args.task == "paper-accounts":
        handle_list_paper_accounts(PaperTradingService())

    elif args.task == "show-paper-account":
        handle_show_paper_account(PaperTradingService(), args.account_id)

    elif args.task == "start-paper-trading":
        pt = PaperTradingService()
        acc_id = _resolve_paper_account_id(pt, args.account_id)
        try:
            sess = pt.start_trading(
                account_id=acc_id,
                mode=PaperExecutionMode(args.mode),
                confirm_automated=args.confirm,
            )
            print(f"Paper trading session {sess['session_id']} started (account={acc_id}, mode={sess['execution_mode']}, phase={sess['market_phase']}).")
            if PaperExecutionMode(args.mode) in {PaperExecutionMode.SIGNAL_ONLY, PaperExecutionMode.AUTOMATED_PAPER}:
                cyc = pt.run_cycle(
                    account_id=acc_id,
                    trading_date=args.date,
                    mode=PaperExecutionMode(args.mode),
                    confirm_automated=args.confirm,
                )
                print(
                    f"Initial cycle ({cyc['trading_date']}): signals_saved={cyc['signals_saved']}, "
                    f"orders_submitted={cyc['orders_submitted']}, duplicates_skipped={cyc['duplicates_skipped']}"
                )
        except Exception as exc:
            print(f"ERROR starting paper trading: {exc}", file=sys.stderr)
            sys.exit(1)

    elif args.task == "run-paper-cycle":
        pt = PaperTradingService()
        acc_id = _resolve_paper_account_id(pt, args.account_id)
        try:
            cyc = pt.run_cycle(
                account_id=acc_id,
                trading_date=args.date,
                mode=PaperExecutionMode(args.mode),
                confirm_automated=args.confirm,
            )
            print(json.dumps(cyc, indent=2, default=str))
        except Exception as exc:
            print(f"ERROR running paper cycle: {exc}", file=sys.stderr)
            sys.exit(1)

    elif args.task in {"stop-paper-trading", "pause-paper-trading", "resume-paper-trading"}:
        pt = PaperTradingService()
        acc_id = _resolve_paper_account_id(pt, args.account_id)
        if args.task == "stop-paper-trading":
            sess = pt.stop_trading(acc_id)
        elif args.task == "pause-paper-trading":
            sess = pt.pause_trading(acc_id)
        else:
            sess = pt.resume_trading(acc_id)
        print(f"Session {sess['session_id']} for {acc_id} -> {sess['session_status']}.")

    elif args.task == "paper-submit-order":
        if not args.symbol:
            print("ERROR: --symbol is required for paper-submit-order.", file=sys.stderr)
            sys.exit(1)
        pt = PaperTradingService()
        acc_id = _resolve_paper_account_id(pt, args.account_id)
        pt.broker.market_feed.subscribe_universe()
        pt.broker.market_feed.refresh_from_stored_market_data(symbols=[args.symbol])
        resp = pt.submit_manual_order(
            account_id=acc_id,
            symbol=args.symbol,
            side=PaperOrderSide(args.side),
            quantity=args.quantity,
            order_type=PaperOrderType(args.order_type),
            limit_price=args.limit_price,
            trigger_price=args.trigger_price,
            time_in_force=PaperTimeInForce(args.tif),
        )
        print(f"Order Submission {'SUCCESS' if resp.success else 'FAILED'}: {resp.message}")
        if not resp.success:
            sys.exit(1)

    elif args.task == "paper-orders":
        pt = PaperTradingService()
        acc_id = _resolve_paper_account_id(pt, args.account_id)
        orders = pt.broker.get_order_history(acc_id)
        print(f"\nPaper Orders for {acc_id} ({len(orders)} total):")
        print(f"{'Order ID':<34} {'Symbol':<12} {'Side':<5} {'Type':<11} {'Qty':>5} {'Fill':>5} {'Status':<18}")
        print("-" * 96)
        for o in orders[: args.top]:
            print(
                f"{o.order_id:<34} {o.symbol:<12} {o.side.value:<5} {o.order_type.value:<11} "
                f"{o.quantity:>5} {o.filled_quantity:>5} {o.order_status.value:<18}"
            )

    elif args.task == "paper-order-details":
        if not args.order_id:
            print("ERROR: --order-id is required.", file=sys.stderr)
            sys.exit(1)
        pt = PaperTradingService()
        ord_obj = pt.broker.storage.load_order_by_id(args.order_id)
        if not ord_obj:
            print(f"Paper order '{args.order_id}' not found.", file=sys.stderr)
            sys.exit(1)
        print(ord_obj.model_dump_json(indent=2))

    elif args.task == "paper-cancel-order":
        if not args.order_id:
            print("ERROR: --order-id is required.", file=sys.stderr)
            sys.exit(1)
        pt = PaperTradingService()
        acc_id = _resolve_paper_account_id(pt, args.account_id)
        resp = pt.cancel_order(acc_id, args.order_id)
        print(resp.message)
        if not resp.success:
            sys.exit(1)

    elif args.task == "paper-positions":
        pt = PaperTradingService()
        acc_id = _resolve_paper_account_id(pt, args.account_id)
        pos_list = pt.broker.get_positions(acc_id)
        print(f"\nOpen Positions for {acc_id} ({len(pos_list)}):")
        for p in pos_list:
            print(
                f"  {p.symbol:<13} Qty={p.net_quantity:<5} AvgEntry=₹{p.average_entry_price:,.2f} "
                f"Curr=₹{p.current_price:,.2f} UnrPnL=₹{p.unrealized_pnl:+,.2f} Stale={p.is_stale_valuation}"
            )

    elif args.task in {"paper-status", "paper-health"}:
        pt = PaperTradingService()
        pt.broker.market_feed.subscribe_universe()
        pt.broker.market_feed.refresh_from_stored_market_data()
        acc_id = None
        if args.account_id or pt.accounts.list_accounts():
            acc_id = _resolve_paper_account_id(pt, args.account_id)
        print(json.dumps(pt.monitor.build_health_report(account_id=acc_id), indent=2, default=str))

    elif args.task == "paper-reconcile":
        pt = PaperTradingService()
        acc_id = _resolve_paper_account_id(pt, args.account_id)
        rep = pt.reconcile(acc_id)
        print(rep.model_dump_json(indent=2))
        if rep.status == "CRITICAL_MISMATCH":
            sys.exit(1)

    elif args.task == "paper-kill-switch":
        pt = PaperTradingService()
        acc_id = _resolve_paper_account_id(pt, args.account_id)
        if args.recover:
            acc = pt.accounts.recover_kill_switch(acc_id, reason="CLI_EXPLICIT_RECOVERY")
            print(f"Kill switch for {acc_id} recovered -> {acc.kill_switch_state.value}.")
        else:
            acc = pt.broker.get_account(acc_id)
            assert acc is not None
            print(f"Kill switch status for {acc_id}: {acc.kill_switch_state.value} (Reason: {acc.kill_switch_reason})")

    elif args.task in {"paper-daily-report", "export-paper-report"}:
        pt = PaperTradingService()
        acc_id = _resolve_paper_account_id(pt, args.account_id)
        fmt = args.output_format if args.task == "export-paper-report" else "markdown"
        print(pt.generate_daily_report(account_id=acc_id, output_format=fmt, session_date=args.date))

    elif args.task == "paper-performance":
        pt = PaperTradingService()
        acc_id = _resolve_paper_account_id(pt, args.account_id)
        print(json.dumps(pt.get_performance_summary(acc_id, session_date=args.date), indent=2, default=str))

    elif args.task == "paper-history":
        pt = PaperTradingService()
        acc_id = _resolve_paper_account_id(pt, args.account_id)
        sessions = pt.broker.storage.load_sessions(acc_id, limit=args.top)
        signals = pt.broker.storage.load_signals(acc_id, limit=args.top)
        print(json.dumps({"account_id": acc_id, "sessions": sessions, "recent_signals": signals[:10]}, indent=2, default=str))

    # Market Feed & Forward Validation Dispatch (PS-04)
    elif args.task in {
        "feed-config", "feed-providers", "feed-capabilities",
        "start-market-feed", "stop-market-feed", "feed-status", "feed-health",
        "fetch-live-quotes", "fetch-intraday-data", "validate-market-data",
        "start-forward-recorder", "stop-forward-recorder", "forward-data-status", "forward-data-history",
        "feed-quality-report", "feed-availability-report", "feed-gap-report",
        "compare-feed-providers", "forward-validation-report",
    }:
        from backend.market_feed.analytics.feed_analytics import FeedAnalytics
        from backend.market_feed.reporting.feed_report_generator import FeedReportGenerator
        mf_cfg = MarketFeedConfig(universe=args.universe, primary_provider=args.provider)
        mf = MarketFeedService(config=mf_cfg)

        if args.task == "feed-config":
            print(mf.config.model_dump_json(indent=2))
        elif args.task in {"feed-providers", "feed-capabilities"}:
            caps = [c.model_dump(mode="json") for c in mf.get_provider_capabilities()]
            print(json.dumps(caps, indent=2, default=str))
        elif args.task in {"start-market-feed", "start-forward-recorder"}:
            try:
                sess = mf.lifecycle.start(start_background_scheduler=False)
                tick = mf.lifecycle.run_scheduled_tick(allow_when_market_closed=True)
                print(json.dumps({"session": sess, "initial_poll": tick}, indent=2, default=str))
            except Exception as exc:
                print(f"ERROR starting market feed: {exc}", file=sys.stderr)
                sys.exit(1)
        elif args.task in {"stop-market-feed", "stop-forward-recorder"}:
            try:
                sess = mf.lifecycle.stop()
                print(json.dumps(sess, indent=2, default=str))
            except Exception as exc:
                print(f"No running feed session or error stopping: {exc}", file=sys.stderr)
                sys.exit(1)
        elif args.task in {"feed-status", "feed-health", "forward-data-status"}:
            latest_sess = mf.recorder.load_latest_session()
            health = [h.model_dump(mode="json") for h in mf.get_provider_health()]
            snaps = mf.recorder.load_quality_snapshots(limit=1)
            obs_cnt = len(mf.recorder.load_observations(limit=5000))
            print(
                json.dumps(
                    {
                        "primary_provider": mf.config.primary_provider,
                        "latest_session": latest_sess,
                        "providers": health,
                        "latest_poll_snapshot": snaps[0].model_dump(mode="json") if snaps else None,
                        "stored_observations_count": obs_cnt,
                    },
                    indent=2,
                    default=str,
                )
            )
        elif args.task in {"fetch-live-quotes", "fetch-intraday-data", "validate-market-data"}:
            prov = mf.coordinator.registry.get(args.provider)
            if prov and hasattr(prov, "poll_interval"):
                prov.poll_interval = "1d" if args.task == "validate-market-data" else args.interval
            quotes, summary = mf.fetch_and_validate_once(
                symbols=[args.symbol] if args.symbol else None,
                allow_when_market_closed=True,
                record=True,
            )
            print(
                f"[DATA_MODE: {summary.data_mode.value}] Provider={summary.provider} | "
                f"Expected={summary.expected_count} | Received={summary.received_count} | "
                f"Valid={summary.valid_count} | Warn={summary.warning_count} | "
                f"Stale={summary.stale_count} | Invalid={summary.invalid_count} | Missing={summary.missing_count} "
                f"(Completion={summary.completion_pct:.1f}%)"
            )
            for q in quotes[: args.top]:
                print(
                    f"  {q.symbol:<13} Px=₹{q.last_price:<9,.2f} Vol={q.traded_volume} "
                    f"Mode={q.data_mode.value} Qual={q.quality_status.value} Fresh={q.is_fresh} Age={q.freshness_seconds:.0f}s TS={q.event_timestamp}"
                )
        elif args.task == "forward-data-history":
            obs = mf.recorder.load_observations(symbol=args.symbol, limit=args.top)
            print(json.dumps([o.model_dump(mode="json") for o in obs], indent=2, default=str))
        elif args.task == "feed-quality-report":
            print(mf.build_quality_report(output_format=args.output_format))
        elif args.task == "feed-availability-report":
            snaps = mf.recorder.load_quality_snapshots(limit=100)
            print(json.dumps(FeedAnalytics.analyze_poll_snapshots(snaps), indent=2, default=str))
        elif args.task == "feed-gap-report":
            print(json.dumps(mf.recorder.load_gaps(limit=args.top), indent=2, default=str))
        elif args.task == "compare-feed-providers":
            health = mf.get_provider_health()
            print(json.dumps(FeedAnalytics.compare_providers(health), indent=2, default=str))
        elif args.task == "forward-validation-report":
            print(mf.build_forward_validation_report(output_format=args.output_format))

    # PS-05 Portfolio Monitoring Tasks (Strictly Read-Only Observer of PS-03 & PS-04)
    elif args.task in {
        "portfolio-status",
        "portfolio-positions",
        "portfolio-exposure",
        "portfolio-risk",
        "portfolio-drawdown",
        "portfolio-snapshot",
        "portfolio-history",
        "portfolio-alerts",
        "portfolio-reconcile",
        "portfolio-report",
        "portfolio-monitoring-report",
        "portfolio-monitor",
    }:
        target_account = args.account or args.account_id
        pm_cfg = PortfolioMonitoringConfig(risk_profile=args.risk_profile)
        mf_svc = MarketFeedService(config=MarketFeedConfig(primary_provider=args.provider))
        pm_svc = PortfolioMonitoringService(config=pm_cfg, market_feed_service=mf_svc)

        if args.task == "portfolio-status":
            res = pm_svc.get_portfolio_status(account_id_or_name=target_account, attempt_live_fetch=args.live_feed)
            print(pm_svc.report_generator.format_output(res, output_format=args.output_format))
        elif args.task == "portfolio-positions":
            res = pm_svc.get_portfolio_status(account_id_or_name=target_account, attempt_live_fetch=args.live_feed)
            if args.output_format == "json":
                print(json.dumps([p.model_dump(mode="json") for p in res.positions], indent=2, default=str))
            elif args.output_format == "csv":
                print(pm_svc.report_generator.render_positions_csv(res))
            else:
                print(pm_svc.report_generator.render_markdown(res))
        elif args.task == "portfolio-exposure":
            res = pm_svc.get_portfolio_status(account_id_or_name=target_account, attempt_live_fetch=args.live_feed)
            if args.output_format == "csv":
                print(pm_svc.report_generator.render_exposure_csv(res))
            else:
                print(
                    json.dumps(
                        {
                            "exposure": res.exposure.model_dump(mode="json"),
                            "concentration": res.concentration.model_dump(mode="json"),
                        },
                        indent=2,
                        default=str,
                    )
                )
        elif args.task == "portfolio-risk":
            res = pm_svc.get_portfolio_status(account_id_or_name=target_account, attempt_live_fetch=args.live_feed)
            print(json.dumps(res.risk_utilization.model_dump(mode="json"), indent=2, default=str))
        elif args.task == "portfolio-drawdown":
            res = pm_svc.get_portfolio_status(account_id_or_name=target_account, attempt_live_fetch=args.live_feed)
            print(json.dumps(res.drawdown.model_dump(mode="json"), indent=2, default=str))
        elif args.task == "portfolio-snapshot":
            snap = pm_svc.create_snapshot(account_id_or_name=target_account, snapshot_type=SnapshotType.MANUAL)
            print(json.dumps(snap.model_dump(mode="json"), indent=2, default=str))
        elif args.task == "portfolio-history":
            snaps = pm_svc.get_snapshot_history(account_id_or_name=target_account, limit=args.top)
            if args.output_format == "csv":
                print(pm_svc.report_generator.render_pnl_history_csv(snaps))
            else:
                print(json.dumps([s.model_dump(mode="json") for s in snaps], indent=2, default=str))
        elif args.task == "portfolio-alerts":
            if args.ack_alert:
                acked = pm_svc.acknowledge_alert(args.ack_alert)
                print(json.dumps(acked.model_dump(mode="json") if acked else {"error": "Alert not found"}, indent=2, default=str))
            elif args.resolve_alert:
                resolved = pm_svc.resolve_alert(args.resolve_alert)
                print(json.dumps(resolved.model_dump(mode="json") if resolved else {"error": "Alert not found"}, indent=2, default=str))
            else:
                alerts = pm_svc.get_alerts(account_id_or_name=target_account, limit=args.top)
                print(json.dumps([a.model_dump(mode="json") for a in alerts], indent=2, default=str))
        elif args.task == "portfolio-reconcile":
            recon = pm_svc.run_reconciliation(account_id_or_name=target_account)
            print(json.dumps(recon.model_dump(mode="json"), indent=2, default=str))
        elif args.task in {"portfolio-report", "portfolio-monitoring-report"}:
            rep = pm_svc.generate_portfolio_report(
                account_id_or_name=target_account,
                output_format=args.output_format,
                export_files=True,
                persist_snapshot=args.snapshot,
            )
            print(rep["formatted"])
            if rep["exported_paths"]:
                print("\nExported Artifacts:")
                for k, v in rep["exported_paths"].items():
                    print(f"  - {k}: {v}")
        elif args.task == "portfolio-monitor":
            res = pm_svc.run_monitoring_cycle(
                account_id_or_name=target_account,
                snapshot_type=SnapshotType.MONITORING_CYCLE,
                attempt_live_fetch=args.live_feed,
                persist_snapshot=True,
                persist_alerts=True,
            )
            print(pm_svc.report_generator.format_output(res, output_format=args.output_format))

    # PS-06 Trade Journal & Execution Analytics Tasks (Strictly Read-Only over PS-03)
    elif args.task in {
        "trade-journal-sync",
        "trade-journal-status",
        "trade-journal-list",
        "trade-journal-open",
        "trade-journal-closed",
        "trade-journal-detail",
        "trade-journal-performance",
        "trade-journal-execution",
        "trade-journal-strategy",
        "trade-journal-quality",
        "trade-journal-reconcile",
        "trade-journal-report",
    }:
        target_account = args.account or args.account_id
        tj = TradeJournalService(config=TradeJournalConfig())

        if args.task == "trade-journal-sync":
            print(json.dumps(tj.sync_trade_lifecycle(account_id_or_name=target_account).model_dump(mode="json"), indent=2, default=str))
        elif args.task == "trade-journal-status":
            ov = tj.get_overall_performance(account_id_or_name=target_account)
            rec = tj.run_journal_reconciliation(account_id_or_name=target_account)
            print(json.dumps({"overall": ov.model_dump(mode="json"), "reconciliation": rec.model_dump(mode="json")}, indent=2, default=str))
        elif args.task == "trade-journal-list":
            t_status = TradeLifecycleStatus(args.trade_status) if args.trade_status else None
            flt = TradeFilter(
                symbol=args.symbol,
                strategy_id=args.strategy,
                trade_status=t_status,
                from_date=args.from_date,
                to_date=args.to_date,
                limit=args.top,
            )
            items = tj.get_trade_history(account_id_or_name=target_account, filters=flt)
            print(json.dumps([i.model_dump(mode="json") for i in items], indent=2, default=str))
        elif args.task == "trade-journal-open":
            items = tj.get_open_trades(account_id_or_name=target_account)
            print(json.dumps([i.model_dump(mode="json") for i in items], indent=2, default=str))
        elif args.task == "trade-journal-closed":
            items = tj.get_closed_trades(account_id_or_name=target_account)
            print(json.dumps([i.model_dump(mode="json") for i in items], indent=2, default=str))
        elif args.task == "trade-journal-detail":
            if not args.trade_id:
                print("Error: --trade-id is required for trade-journal-detail.", file=sys.stderr)
                sys.exit(1)
            if args.note:
                tj.add_trade_annotation(target_account, args.trade_id, TradeAnnotationCreate(review_notes=args.note))
            t = tj.get_trade(target_account, args.trade_id)
            if t is None:
                print(f"Trade '{args.trade_id}' not found.", file=sys.stderr)
                sys.exit(1)
            evts = tj.get_trade_events(target_account, args.trade_id)
            anns = tj.get_trade_annotations(target_account, args.trade_id)
            print(
                json.dumps(
                    {
                        "trade": t.model_dump(mode="json"),
                        "lifecycle_events": [e.model_dump(mode="json") for e in evts],
                        "annotations": [a.model_dump(mode="json") for a in anns],
                    },
                    indent=2,
                    default=str,
                )
            )
        elif args.task == "trade-journal-performance":
            ov = tj.get_overall_performance(account_id_or_name=target_account)
            bd = tj.get_historical_breakdowns(account_id_or_name=target_account)
            print(json.dumps({"overall": ov.model_dump(mode="json"), "breakdowns": bd}, indent=2, default=str))
        elif args.task == "trade-journal-execution":
            ex = tj.get_execution_summary(account_id_or_name=target_account)
            print(json.dumps(ex.model_dump(mode="json"), indent=2, default=str))
        elif args.task == "trade-journal-strategy":
            st = tj.get_strategy_performance(account_id_or_name=target_account, strategy_id=args.strategy)
            print(json.dumps([s.model_dump(mode="json") for s in st], indent=2, default=str))
        elif args.task == "trade-journal-quality":
            beh = tj.get_behavioral_analytics(account_id_or_name=target_account)
            items = tj.get_trade_history(account_id_or_name=target_account, filters=TradeFilter(limit=args.top))
            print(
                json.dumps(
                    {
                        "behavioral": beh.model_dump(mode="json"),
                        "trade_quality": [i.quality.model_dump(mode="json") for i in items],
                    },
                    indent=2,
                    default=str,
                )
            )
        elif args.task == "trade-journal-reconcile":
            rec = tj.run_journal_reconciliation(account_id_or_name=target_account, sync_first=False)
            print(json.dumps(rec.model_dump(mode="json"), indent=2, default=str))
        elif args.task == "trade-journal-report":
            rep = tj.generate_trade_journal_report(
                account_id_or_name=target_account,
                output_format=args.output_format,
                export_files=True,
                sync_first=True,
            )
            print(rep["formatted"])
            if rep["exported_paths"]:
                print("\nExported Artifacts:")
                for k, v in rep["exported_paths"].items():
                    print(f"  - {k}: {v}")

    # PS-07 Strategy Research, Robustness & Walk-Forward Tasks
    elif args.task in {
        "research-strategy-registry",
        "research-register-strategy",
        "research-baseline",
        "research-experiment-create",
        "research-parameter-search",
        "research-walk-forward",
        "research-out-of-sample",
        "research-robustness",
        "research-cost-sensitivity",
        "research-regime-analysis",
        "research-compare-strategies",
        "research-statistical-validation",
        "research-promotion-review",
        "research-paper-trial-status",
        "research-report",
    }:
        rs_cfg = StrategyResearchConfig(universe=args.universe, risk_profile=args.risk_profile)
        rs = StrategyResearchService(config=rs_cfg)
        strat = args.strategy or "trend_following"

        if args.task == "research-strategy-registry":
            vers = rs.registry_service.list_versions(strategy_id=args.strategy)
            print(json.dumps([v.model_dump(mode="json") for v in vers], indent=2, default=str))
        elif args.task == "research-register-strategy":
            ver = rs.register_strategy(strategy_id=strat, notes=args.note)
            print(json.dumps(ver.model_dump(mode="json"), indent=2, default=str))
        elif args.task == "research-baseline":
            rep, exp = rs.run_baseline(strategy_id=strat, start_date=args.start_date, end_date=args.end_date)
            print(rs.report_generator.render_baseline_markdown(exp, rep) if args.output_format == "markdown" else rep.model_dump_json(indent=2))
        elif args.task == "research-experiment-create":
            exp = rs.create_experiment(
                experiment_type=ExperimentType(args.exp_type),
                strategy_id=strat,
                start_date=args.start_date,
                end_date=args.end_date,
                random_seed=args.seed,
            )
            print(exp.model_dump_json(indent=2))
        elif args.task == "research-parameter-search":
            if not args.experiment:
                print("Error: --experiment is required.", file=sys.stderr)
                sys.exit(1)
            print(rs.run_parameter_search(args.experiment, method=args.method, budget=args.budget).model_dump_json(indent=2))
        elif args.task == "research-walk-forward":
            if not args.experiment:
                print("Error: --experiment is required.", file=sys.stderr)
                sys.exit(1)
            wf = rs.run_walk_forward(args.experiment, candidate_budget=args.budget)
            exp = rs.repository.get_experiment(args.experiment)
            print(rs.report_generator.render_walk_forward_markdown(exp, wf) if args.output_format == "markdown" else wf.model_dump_json(indent=2))
        elif args.task == "research-out-of-sample":
            if not args.experiment:
                print("Error: --experiment is required.", file=sys.stderr)
                sys.exit(1)
            oos, stat = rs.run_out_of_sample(args.experiment)
            print(json.dumps({"oos": oos.model_dump(mode="json"), "statistical": stat.model_dump(mode="json")}, indent=2, default=str))
        elif args.task in {"research-robustness", "research-cost-sensitivity"}:
            if not args.experiment:
                print("Error: --experiment is required.", file=sys.stderr)
                sys.exit(1)
            rob = rs.run_robustness(args.experiment)
            exp = rs.repository.get_experiment(args.experiment)
            print(rs.report_generator.render_robustness_markdown(exp, rob) if args.output_format == "markdown" else rob.model_dump_json(indent=2))
        elif args.task == "research-regime-analysis":
            if not args.experiment:
                print("Error: --experiment is required.", file=sys.stderr)
                sys.exit(1)
            print(rs.run_regime_analysis(args.experiment).model_dump_json(indent=2))
        elif args.task == "research-compare-strategies":
            rows = rs.compare_strategies(start_date=args.start_date, end_date=args.end_date)
            print(rs.report_generator.render_comparison_markdown(rows, args.start_date, args.end_date) if args.output_format == "markdown" else json.dumps(rows, indent=2, default=str))
        elif args.task == "research-statistical-validation":
            if not args.experiment:
                print("Error: --experiment is required.", file=sys.stderr)
                sys.exit(1)
            _, stat = rs.run_out_of_sample(args.experiment, export_report=False)
            print(stat.model_dump_json(indent=2))
        elif args.task == "research-promotion-review":
            if args.promotion_id and (args.confirm or args.note):
                print(rs.promotion_service.review_promotion(args.promotion_id, approve=args.confirm).model_dump_json(indent=2))
            elif args.experiment:
                print(rs.review_for_promotion(args.experiment).model_dump_json(indent=2))
            else:
                print("Error: --experiment or --promotion-id required.", file=sys.stderr)
                sys.exit(1)
        elif args.task == "research-paper-trial-status":
            if args.promotion_id:
                t = rs.launch_paper_trial(args.promotion_id, execution_mode=args.mode, confirm_automated=args.confirm)
                print(t.model_dump_json(indent=2))
            elif args.trial_id:
                print(rs.evaluate_paper_trial(args.trial_id).model_dump_json(indent=2))
            else:
                print(json.dumps([t.model_dump(mode="json") for t in rs.paper_trial_service.list_trials()], indent=2, default=str))
        elif args.task == "research-report":
            if not args.experiment:
                print("Error: --experiment is required.", file=sys.stderr)
                sys.exit(1)
            exp = rs.repository.get_experiment(args.experiment)
            runs = rs.repository.load_runs(args.experiment)
            print(json.dumps({"experiment": exp.model_dump(mode="json") if exp else None, "runs": [r.model_dump(mode="json") for r in runs]}, indent=2, default=str))

    # PS-08A Historical Disclosure Research & Event-Risk Validation Tasks (check before generic news-*)
    elif args.task in {
        "news-backfill-nse",
        "news-backfill-status",
        "news-historical-quality-audit",
        "news-event-dataset-build",
        "news-event-study",
        "news-event-policy-list",
        "news-event-aware-experiment",
        "news-event-aware-walk-forward",
        "news-event-aware-report",
        "news-forward-collect",
        "news-forward-health",
    }:
        err_cfg = EventRiskResearchConfig(universe=args.universe)
        err = EventRiskResearchService(config=err_cfg, market_data_service=service)
        bf_mode = UniverseBackfillMode(args.backfill_mode)

        if args.task == "news-backfill-nse":
            if args.job_id:
                job = err.resume_nse_backfill(args.job_id, max_windows=args.max_windows)
            else:
                syms = [s.strip() for s in args.symbol.split(",") if s.strip()] if args.symbol else None
                job = err.run_nse_backfill(
                    start_date=args.start_date,
                    end_date=args.end_date,
                    symbols=syms,
                    universe_mode=bf_mode,
                    stop_after_windows=args.max_windows,
                )
            print(job.model_dump_json(indent=2))
        elif args.task == "news-backfill-status":
            if args.job_id:
                job = err.repository.get_backfill_job(args.job_id)
                cps = err.repository.list_checkpoints(args.job_id)
                print(json.dumps({"job": job.model_dump(mode="json") if job else None, "checkpoints": [c.model_dump(mode="json") for c in cps[:50]]}, indent=2, default=str))
            else:
                jobs = err.repository.list_backfill_jobs(limit=20)
                print(json.dumps([j.model_dump(mode="json") for j in jobs], indent=2, default=str))
        elif args.task == "news-historical-quality-audit":
            audit = err.run_quality_audit(args.start_date, args.end_date, universe_mode=bf_mode, min_events=1)
            print(audit.model_dump_json(indent=2))
        elif args.task == "news-event-dataset-build":
            manifest, items = err.build_event_dataset(args.start_date, args.end_date, universe_mode=bf_mode)
            print(json.dumps({"manifest": manifest.model_dump(mode="json"), "items_count": len(items), "items_preview": [i.model_dump(mode="json") for i in items[:10]]}, indent=2, default=str))
        elif args.task == "news-event-study":
            if args.study_id:
                st = err.repository.get_event_study(args.study_id)
                print(st.model_dump_json(indent=2) if st else "{}")
            else:
                st = err.run_event_impact_study(args.start_date, args.end_date, universe_mode=bf_mode)
                print(st.model_dump_json(indent=2))
        elif args.task == "news-event-policy-list":
            pols = err.list_policies()
            print(json.dumps([p.model_dump(mode="json") for p in pols], indent=2, default=str))
        elif args.task == "news-event-aware-experiment":
            strat = args.strategy or "trend_following"
            res = err.run_strategy_comparison(strat, args.policy, args.start_date, args.end_date)
            print(res.model_dump_json(indent=2))
        elif args.task == "news-event-aware-walk-forward":
            strat = args.strategy or "trend_following"
            res = err.run_walk_forward_comparison(strat, args.policy, args.start_date, args.end_date)
            print(res.model_dump_json(indent=2))
        elif args.task == "news-event-aware-report":
            if args.experiment:
                exp = err.repository.get_strategy_experiment(args.experiment)
                if exp:
                    paths = err.reporter.export_strategy_validation_report(exp)
                    print(json.dumps({"experiment": exp.model_dump(mode="json"), "exported": paths}, indent=2, default=str))
                else:
                    print("Experiment not found.", file=sys.stderr)
                    sys.exit(1)
            else:
                print("Error: --experiment is required.", file=sys.stderr)
                sys.exit(1)
        elif args.task == "news-forward-collect":
            run = err.collect_forward_disclosures(trigger_mode="MANUAL", symbol=args.symbol)
            print(run.model_dump_json(indent=2))
        elif args.task == "news-forward-health":
            runs = err.repository.list_forward_collection_runs(limit=10)
            print(json.dumps([r.model_dump(mode="json") for r in runs], indent=2, default=str))

    # PS-08 News, Events & Sentiment Intelligence Tasks
    elif args.task.startswith("news-"):
        ni_cfg = NewsIntelligenceConfig(universe=args.universe)
        ni = NewsIntelligenceService(config=ni_cfg, market_data_service=service)
        batch_lim = min(500, max(1, args.top if args.top else 50))

        if args.task == "news-source-registry":
            sources = ni.list_sources(sync_db=True)
            print(json.dumps([s.model_dump(mode="json") for s in sources], indent=2, default=str))
        elif args.task == "news-ingest":
            runs = ni.ingest_all(symbol=args.symbol, limit=batch_lim)
            processed = ni.process_pending(limit=batch_lim)
            print(json.dumps({"ingestion_runs": [r.model_dump(mode="json") for r in runs], "processed_events": len(processed)}, indent=2, default=str))
        elif args.task == "news-ingest-nse":
            if args.historical and args.symbol:
                run = ni.ingest_historical_nse(args.symbol, start_date=args.start_date, end_date=args.end_date, limit=batch_lim)
            else:
                run = ni.ingest_provider("nse_corporate_announcements", mode="MANUAL", symbol=args.symbol, limit=batch_lim)
            processed = ni.process_pending(limit=batch_lim)
            print(json.dumps({"ingestion_run": run.model_dump(mode="json"), "processed_events": len(processed)}, indent=2, default=str))
        elif args.task == "news-ingest-rss":
            runs = [
                ni.ingest_provider(m.provider_id, mode="MANUAL", limit=batch_lim)
                for m in ni.list_sources(sync_db=True)
                if m.source_type.value in {"OFFICIAL_EXCHANGE", "REGULATOR_RSS", "MEDIA_RSS", "MACRO_FEED"} and m.provider_id != "nse_corporate_announcements"
            ]
            processed = ni.process_pending(limit=batch_lim)
            print(json.dumps({"rss_runs": [r.model_dump(mode="json") for r in runs], "processed_events": len(processed)}, indent=2, default=str))
        elif args.task == "news-ingest-symbol":
            if not args.symbol:
                print("Error: --symbol is required for news-ingest-symbol.", file=sys.stderr)
                sys.exit(1)
            r1 = ni.ingest_provider("nse_corporate_announcements", mode="HISTORICAL" if args.historical else "MANUAL", symbol=args.symbol, start_date=args.start_date, end_date=args.end_date, limit=batch_lim)
            r2 = ni.ingest_provider("yfinance_rolling_news", mode="MANUAL", symbol=args.symbol, limit=min(20, batch_lim))
            processed = ni.process_pending(limit=batch_lim)
            print(json.dumps({"nse": r1.model_dump(mode="json"), "yfinance": r2.model_dump(mode="json"), "processed_events": len(processed)}, indent=2, default=str))
        elif args.task in {"news-process-pending", "news-deduplicate", "news-classify", "news-sentiment"}:
            evs = ni.process_pending(limit=batch_lim)
            print(json.dumps({"processed_events": len(evs), "events": [e.model_dump(mode="json") for e in evs[:20]]}, indent=2, default=str))
        elif args.task == "news-events":
            evs = ni.get_market_events(as_of=args.as_of, limit=batch_lim)
            print(json.dumps([e.model_dump(mode="json") for e in evs], indent=2, default=str))
        elif args.task == "news-company-intelligence":
            if not args.symbol:
                print("Error: --symbol is required for news-company-intelligence.", file=sys.stderr)
                sys.exit(1)
            evs = ni.get_company_events(symbol=args.symbol, as_of=args.as_of, limit=batch_lim)
            news = ni.get_company_news(symbol=args.symbol, as_of=args.as_of, limit=batch_lim)
            print(json.dumps({"symbol": args.symbol, "articles_count": len(news), "events_count": len(evs), "events": [e.model_dump(mode="json") for e in evs[:20]]}, indent=2, default=str))
        elif args.task == "news-market-intelligence":
            snap = ni.get_intelligence_snapshot(as_of=args.as_of, limit=batch_lim)
            print(json.dumps(snap, indent=2, default=str))
        elif args.task == "news-event-impact":
            if not args.event_id:
                print("Error: --event-id is required for news-event-impact.", file=sys.stderr)
                sys.exit(1)
            imp = ni.get_event_impact(args.event_id)
            print(json.dumps([i.model_dump(mode="json") for i in imp], indent=2, default=str))
        elif args.task == "news-research-dataset":
            manifest, rows = ni.build_research_dataset(
                start_date=args.start_date,
                end_date=args.end_date,
                universe=args.universe,
                as_of_timestamp_utc=args.as_of,
                include_impact_labels=True,
            )
            print(json.dumps({"manifest": manifest.model_dump(mode="json"), "rows_preview": rows[:10]}, indent=2, default=str))
        elif args.task in {"news-data-quality", "news-source-health"}:
            sources = ni.list_sources(sync_db=True)
            tel = ni.integration_service.measure_ingestion_latency_telemetry(limit=100)
            print(json.dumps({"sources": [s.model_dump(mode="json") for s in sources], "telemetry": tel}, indent=2, default=str))
        elif args.task == "news-report":
            paths = ni.export_full_intelligence_reports()
            print(json.dumps({"exported_reports": paths}, indent=2, default=str))

    # PS-09 Portfolio Construction & Capital Allocation Tasks
    elif args.task.startswith("portfolio-"):
        pc_cfg = PortfolioConstructionConfig(universe=args.universe)
        pc_cfg.risk_estimation.covariance_method = CovarianceMethod(args.cov_method)
        pc_cfg.optimizer.default_optimizer = OptimizerType(args.optimizer)
        pc_cfg.rebalance.mode = RebalanceMode(args.rebalance_mode)
        pc = PortfolioConstructionService(config=pc_cfg, market_data_service=service, indicator_service=ind_service)
        opt_t = OptimizerType(args.optimizer)
        as_of_dt = args.as_of_date

        if args.task == "portfolio-config":
            print(json.dumps({"config": pc_cfg.model_dump(mode="json"), "config_hash": pc_cfg.compute_hash()}, indent=2, default=str))
        elif args.task == "portfolio-candidates":
            rep = pc.aggregate_candidates(decision_date=as_of_dt, export=True)
            print(rep.model_dump_json(indent=2))
        elif args.task == "portfolio-rank":
            rep, ranked = pc.rank_candidates(decision_date=as_of_dt, export=True)
            print(json.dumps({"decision_date": rep.decision_date, "ranked": [r.model_dump(mode="json") for r in ranked]}, indent=2, default=str))
        elif args.task == "portfolio-correlations":
            syms = [s.strip() for s in args.symbol.split(",") if s.strip()] if args.symbol else None
            cov, corr = pc.analyze_correlations(decision_date=as_of_dt, symbols=syms, covariance_method=CovarianceMethod(args.cov_method), export=True)
            print(json.dumps({"covariance_warnings": cov.warnings, "condition_number": cov.condition_number, "correlation_report": corr.model_dump(mode="json")}, indent=2, default=str))
        elif args.task in {"portfolio-optimize", "portfolio-allocate", "portfolio-risk-report"}:
            persist_flag = (args.task == "portfolio-allocate")
            plan, opt_res, _, _, _ = pc.run_allocation(optimizer_type=opt_t, decision_date=as_of_dt, persist=persist_flag, export=True)
            if args.task == "portfolio-optimize":
                print(opt_res.model_dump_json(indent=2))
            elif args.task == "portfolio-risk-report":
                print(plan.portfolio_risk.model_dump_json(indent=2) if plan.portfolio_risk else "{}")
            else:
                print(plan.model_dump_json(indent=2))
        elif args.task == "portfolio-rebalance":
            reb = pc.simulate_rebalance(optimizer_type=opt_t, decision_date=as_of_dt, rebalance_mode=RebalanceMode(args.rebalance_mode), persist=True, export=True)
            print(reb.model_dump_json(indent=2))
        elif args.task == "portfolio-research":
            syms = [s.strip() for s in args.symbol.split(",") if s.strip()] if args.symbol else None
            comp = pc.run_research_comparison(args.start_date, args.end_date, symbols=syms, persist=True, export=True)
            print(comp.model_dump_json(indent=2))
        elif args.task == "portfolio-walk-forward":
            syms = [s.strip() for s in args.symbol.split(",") if s.strip()] if args.symbol else None
            wf = pc.run_walk_forward(args.start_date, args.end_date, holdout_months=args.holdout_months, symbols=syms, persist=True, export=True)
            print(wf.model_dump_json(indent=2))
        elif args.task == "portfolio-robustness":
            syms = [s.strip() for s in args.symbol.split(",") if s.strip()] if args.symbol else None
            rob = pc.run_robustness(args.start_date, args.end_date, symbols=syms, persist=True, export=True)
            print(rob.model_dump_json(indent=2))
        elif args.task == "portfolio-construction-report":
            latest = pc.repository.get_latest_allocation_run()
            if latest:
                paths = pc.reporter.export_allocation_and_risk_reports(latest)
                print(json.dumps({"allocation_run_id": latest.allocation_run_id, "exported": paths}, indent=2, default=str))
            else:
                plan, _, _, _, _ = pc.run_allocation(optimizer_type=opt_t, decision_date=as_of_dt, persist=True, export=True)
                print(json.dumps({"allocation_run_id": plan.allocation_run_id, "exported": "reports/portfolio_construction/"}, indent=2, default=str))

    # PS-10 Execution Quality & Market Microstructure Research Tasks
    elif args.task.startswith("execution-"):
        ex_cfg = ExecutionResearchConfig(universe=args.universe)
        ex = ExecutionResearchService(config=ex_cfg, market_data_service=service)
        pol_list = [p.strip() for p in args.exec_policy.split(",") if p.strip()] if args.exec_policy else None
        syms = [s.strip() for s in args.symbol.split(",") if s.strip()] if args.symbol else None
        strat_id = args.strategy or "trend_following"

        if args.task in {"execution-quality", "execution-fill-analysis"}:
            dq, fq, _ = ex.run_execution_quality_audit(account_id_or_name=args.account or "paper_nifty50_default", persist=True, export=True)
            print(dq.model_dump_json(indent=2) if args.task == "execution-quality" else fq.model_dump_json(indent=2))
        elif args.task == "execution-cost-analysis":
            tca = ex.run_cost_analysis(account_id_or_name=args.account or "paper_nifty50_default", as_of_date=args.as_of_date, persist=True, export=True)
            print(tca.model_dump_json(indent=2))
        elif args.task == "execution-slippage-analysis":
            sl = ex.run_slippage_analysis(account_id_or_name=args.account or "paper_nifty50_default", export=True)
            print(sl.model_dump_json(indent=2))
        elif args.task == "execution-liquidity-analysis":
            liq = ex.run_liquidity_analysis(as_of_date=args.as_of_date, symbols=syms, persist=True, export=True)
            print(liq.model_dump_json(indent=2))
        elif args.task == "execution-market-impact":
            sym = (syms[0] if syms else "RELIANCE.NS")
            imp = ex.run_market_impact_analysis(symbol=sym, as_of_date=args.as_of_date, persist=True, export=True)
            print(imp.model_dump_json(indent=2))
        elif args.task == "execution-simulate":
            sym = (syms[0] if syms else "RELIANCE.NS")
            q = args.quantity if args.quantity > 1 else 500
            sim = ex.simulate_execution(
                symbol=sym,
                side=args.side,
                quantity=q,
                as_of_date=args.as_of_date,
                order_style=ExecutionOrderStyle(args.order_style),
                policy_id=(pol_list[0] if pol_list else "POL_A_PS03_BASELINE"),
                persist=True,
            )
            print(sim.model_dump_json(indent=2))
        elif args.task == "execution-policy-list":
            pols = ex.list_policies()
            print(json.dumps([p.model_dump(mode="json") for p in pols], indent=2, default=str))
        elif args.task in {"execution-policy-compare", "execution-strategy-research"}:
            rep = ex.run_strategy_execution_research(
                strategy_id=strat_id,
                start_date=args.start_date or "2026-07-01",
                end_date=args.end_date or "2026-08-31",
                policy_ids=pol_list,
                include_cost_stress=(args.task == "execution-strategy-research"),
                persist=True,
                export=True,
            )
            print(rep.model_dump_json(indent=2))
        elif args.task == "execution-walk-forward":
            wf = ex.run_walk_forward(
                strategy_id=strat_id,
                start_date=args.start_date or "2026-05-01",
                end_date=args.end_date or "2026-08-31",
                policy_ids=pol_list,
                holdout_months=args.holdout_months,
                persist=True,
                export=True,
            )
            print(wf.model_dump_json(indent=2))
        elif args.task == "execution-robustness":
            rob = ex.run_robustness(
                strategy_id=strat_id,
                start_date=args.start_date or "2026-07-01",
                end_date=args.end_date or "2026-08-31",
                persist=True,
                export=True,
            )
            print(rob.model_dump_json(indent=2))
        elif args.task in {"execution-capacity", "execution-portfolio-analysis"}:
            cap = ex.run_portfolio_capacity_analysis(ps09_run_id=args.ps09_run_id, persist=True, export=True)
            print(cap.model_dump_json(indent=2))
        elif args.task == "execution-report":
            latest = ex.repository.get_latest_strategy_experiment()
            if latest:
                paths = ex.reporter.export_strategy_and_policy_reports(latest)
                print(json.dumps({"experiment_id": latest.experiment_id, "exported": paths}, indent=2, default=str))
            else:
                print(json.dumps({"message": "No strategy execution experiment stored yet; run execution-strategy-research first."}, indent=2))

    # ------------------------------------------------------------------
    # Quantitative Strategy Intelligence & Adaptive Allocation (PS-11)
    # ------------------------------------------------------------------
    elif args.task.startswith("strategy-"):
        si_cfg = StrategyIntelligenceConfig(
            universe=args.universe,
            initial_capital_inr=args.initial_capital,
            random_seed=args.seed,
        )
        si = StrategyIntelligenceService(config=si_cfg, market_data_service=service)
        sd_ps11 = "2026-01-01" if args.start_date == "2024-01-01" and args.task not in {"strategy-walk-forward"} else args.start_date
        ed_ps11 = "2026-10-30" if args.end_date == "2026-10-31" else args.end_date

        if args.task == "strategy-intelligence":
            res = si.run_full_intelligence_pipeline(
                start_date=sd_ps11,
                end_date=ed_ps11,
                as_of_date=args.as_of_date,
                holdout_months=args.holdout_months,
                persist=True,
                export=True,
            )
            print(res.model_dump_json(indent=2))
        elif args.task == "strategy-universe":
            u_rep, _ = si.run_universe_and_eligibility(start_date=sd_ps11, end_date=ed_ps11, as_of_date=args.as_of_date, persist=True, export=True)
            print(u_rep.model_dump_json(indent=2))
        elif args.task == "strategy-eligibility":
            _, e_rep = si.run_universe_and_eligibility(start_date=sd_ps11, end_date=ed_ps11, as_of_date=args.as_of_date, persist=True, export=True)
            print(e_rep.model_dump_json(indent=2))
        elif args.task == "strategy-ranking":
            print(si.run_ranking(start_date=sd_ps11, end_date=ed_ps11, as_of_date=args.as_of_date, persist=True, export=True).model_dump_json(indent=2))
        elif args.task == "strategy-performance":
            print(si.run_performance_intelligence(start_date=sd_ps11, end_date=ed_ps11, persist=True, export=True).model_dump_json(indent=2))
        elif args.task == "strategy-correlation":
            print(si.run_correlation_analysis(start_date=sd_ps11, end_date=ed_ps11, as_of_date=args.as_of_date, persist=True, export=True).model_dump_json(indent=2))
        elif args.task == "strategy-regime-analysis":
            print(si.run_regime_analysis(start_date=sd_ps11, end_date=ed_ps11, as_of_date=args.as_of_date, export=True).model_dump_json(indent=2))
        elif args.task == "strategy-allocation":
            print(si.run_allocation_comparison(start_date=sd_ps11, end_date=ed_ps11, as_of_date=args.as_of_date, persist=True, export=True).model_dump_json(indent=2))
        elif args.task == "strategy-adaptive-allocation":
            print(si.run_adaptive_allocation(start_date=sd_ps11, end_date=ed_ps11, export=True).model_dump_json(indent=2))
        elif args.task == "strategy-multi-portfolio":
            print(
                si.run_multi_strategy_portfolio(
                    start_date=sd_ps11,
                    end_date=ed_ps11,
                    as_of_date=args.as_of_date,
                    method=AllocationMethodType(args.alloc_method),
                    conflict_policy=SignalConflictPolicy(args.conflict_policy),
                    persist=True,
                    export=True,
                ).model_dump_json(indent=2)
            )
        elif args.task == "strategy-walk-forward":
            wf_sd = "2026-01-01" if args.start_date == "2024-01-01" else args.start_date
            print(
                si.run_walk_forward(
                    start_date=wf_sd,
                    end_date=ed_ps11,
                    holdout_months=args.holdout_months,
                    persist=True,
                    export=True,
                ).model_dump_json(indent=2)
            )
        elif args.task == "strategy-robustness":
            print(si.run_robustness(start_date=sd_ps11, end_date=ed_ps11, persist=True, export=True).model_dump_json(indent=2))
        elif args.task == "strategy-capital-budget":
            print(
                si.run_capital_budget(
                    start_date=sd_ps11,
                    end_date=ed_ps11,
                    as_of_date=args.as_of_date,
                    method=AllocationMethodType(args.alloc_method),
                    persist=True,
                    export=True,
                ).model_dump_json(indent=2)
            )
        elif args.task == "strategy-cost-aware-allocation":
            print(si.run_cost_aware_allocation(start_date=sd_ps11, end_date=ed_ps11, export=True).model_dump_json(indent=2))
        elif args.task == "strategy-intelligence-report":
            latest = si.repository.get_latest_master_experiment()
            if latest:
                paths = si.reporter.export_all_from_master(latest)
                print(json.dumps({"experiment_id": latest.experiment_id, "exported": paths}, indent=2, default=str))
            else:
                print(json.dumps({"message": "No strategy intelligence experiment stored yet; run strategy-intelligence first."}, indent=2))

    # PS-02 Gemini Autonomous Quantitative Agent & Hackathon Demo Tasks
    elif args.task in {"agent-status", "agent-live-check", "agent-run", "paper-hackathon-demo"}:
        from backend.agent_controller import AgentRunRequest, AgentService
        from scripts.paper_hackathon_demo import run_hackathon_demo

        if args.task == "agent-status":
            svc = AgentService()
            print(svc.get_gemini_status(validate_live=False).model_dump_json(indent=2))
        elif args.task == "agent-live-check":
            svc = AgentService()
            print(svc.get_gemini_status(validate_live=True).model_dump_json(indent=2))
        elif args.task == "agent-run":
            svc = AgentService()
            req = AgentRunRequest(
                objective=args.objective if hasattr(args, "objective") and args.objective else (
                    f"Analyze {args.strategy or 'trend_following'} on {args.symbol or 'RELIANCE.NS'} using PS-07/PS-11, check news and backtest vs Buy-and-Hold."
                ),
                paper_account_id=args.account or "paper_hackathon_demo",
                execute_paper_trade=False,
                preferred_strategy=args.strategy,
                preferred_symbol=args.symbol,
                universe=args.universe,
            )
            print(svc.run_objective(req).model_dump_json(indent=2))
        else:
            run_hackathon_demo(
                mode="deterministic_demo",
                account_id=args.account or "paper_hackathon_demo",
                symbol=args.symbol or "RELIANCE.NS",
                strategy=args.strategy or "trend_following",
            )


if __name__ == "__main__":
    main()
