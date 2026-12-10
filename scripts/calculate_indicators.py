"""
Script to calculate and update technical indicators for active universe or specific stock.
Usage Examples:
    python scripts/calculate_indicators.py --universe NIFTY_50
    python scripts/calculate_indicators.py --symbol RELIANCE.NS
    python scripts/calculate_indicators.py --universe NIFTY_50 --force
"""

import sys
import argparse
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from backend.data_engine.data_service import MarketDataService
from backend.indicators.indicator_service import IndicatorService
from backend.utils.logger import get_logger

logger = get_logger("script_calculate_indicators")


def main():
    parser = argparse.ArgumentParser(description="Calculate technical indicators for equities.")
    parser.add_argument(
        "--universe",
        default="NIFTY_50",
        choices=["NIFTY_50", "NIFTY_100"],
        help="Stock universe to calculate indicators for.",
    )
    parser.add_argument(
        "--symbol",
        default=None,
        help="Specific stock symbol to calculate (e.g., RELIANCE.NS).",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Force full recalculation instead of incremental update.",
    )
    args = parser.parse_args()

    market_service = MarketDataService(active_universe=args.universe)
    service = IndicatorService(market_service=market_service)

    if args.symbol:
        logger.info(f"Calculating indicators for single symbol: {args.symbol} (force={args.force})...")
        success, count, msg = service.calculate_stock_indicators(args.symbol, force_full=args.force)
        logger.info(f"Result for {args.symbol}: {msg} (Saved: {count} bars)")
    else:
        logger.info(f"Calculating indicators for universe: {args.universe} (force={args.force})...")
        summary = service.calculate_universe_indicators(force_full=args.force)
        print("\n" + "=" * 65)
        print("         TECHNICAL INDICATOR CALCULATION REPORT")
        print("=" * 65)
        print(f"Task Name             : {summary.task_name}")
        print(f"Universe              : {summary.universe}")
        print(f"Total Symbols         : {summary.total_symbols}")
        print(f"Successfully Calculated: {summary.successful}")
        print(f"Failed                : {summary.failed}")
        print(f"Total Indicator Bars  : {summary.total_indicator_records:,}")
        print(f"Benchmark Processed   : {summary.benchmark_processed}")
        print(f"Execution Duration    : {summary.duration_seconds:.2f}s")
        if summary.errors:
            print("Errors / Failures:")
            for err in summary.errors:
                print(f"  - {err}")
        print("=" * 65 + "\n")


if __name__ == "__main__":
    main()

