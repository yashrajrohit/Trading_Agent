"""
Script to incrementally update price data for active universe constituents and benchmark.
Usage: python scripts/update_prices.py [--universe NIFTY_50] [--force]
"""

import sys
import argparse
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from backend.database.connection import init_db
from backend.data_engine.data_service import MarketDataService
from backend.utils.logger import get_logger

logger = get_logger("script_update_prices")


def main():
    parser = argparse.ArgumentParser(description="Update daily equity and benchmark prices.")
    parser.add_argument(
        "--universe",
        default="NIFTY_50",
        choices=["NIFTY_50", "NIFTY_100"],
        help="Stock universe to update prices for.",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Force full 5-year history redownload.",
    )
    args = parser.parse_args()

    init_db()
    service = MarketDataService(active_universe=args.universe)
    logger.info(f"Triggering price update for universe '{args.universe}'...")
    summary = service.refresh_prices(force_full=args.force)

    logger.info(
        f"Price update completed! Successful: {summary['successful']}, "
        f"Failed: {summary['failed']}, Records Saved: {summary['records_count']}."
    )


if __name__ == "__main__":
    main()

