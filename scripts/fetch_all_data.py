"""
Script to execute the complete data collection pipeline for the active universe.
Fetches constituents, benchmark history, equity daily prices, fundamentals, and financial statements.
Usage: python scripts/fetch_all_data.py [--universe NIFTY_50] [--force]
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

logger = get_logger("script_fetch_all")


def main():
    parser = argparse.ArgumentParser(description="Fetch all market and fundamental data.")
    parser.add_argument(
        "--universe",
        default="NIFTY_50",
        choices=["NIFTY_50", "NIFTY_100"],
        help="Stock universe to collect data for.",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Force redownload 5-year history and refresh fundamentals.",
    )
    args = parser.parse_args()

    # Ensure DB tables exist
    init_db()

    service = MarketDataService(active_universe=args.universe)
    logger.info(f"Initiating full data collection for {args.universe} (force={args.force})...")
    res = service.refresh_all_data(universe=args.universe, force_full=args.force)

    logger.info(f"Full data fetch finished successfully! Run ID: {res['run_id']}")


if __name__ == "__main__":
    main()

