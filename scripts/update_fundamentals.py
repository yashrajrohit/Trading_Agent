"""
Script to refresh company fundamentals and valuation metrics.
Usage: python scripts/update_fundamentals.py [--universe NIFTY_50] [--force]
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

logger = get_logger("script_update_fundamentals")


def main():
    parser = argparse.ArgumentParser(description="Update company fundamentals.")
    parser.add_argument(
        "--universe",
        default="NIFTY_50",
        choices=["NIFTY_50", "NIFTY_100"],
        help="Stock universe to update fundamentals for.",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Force refresh even if data is within freshness cache window.",
    )
    args = parser.parse_args()

    init_db()
    service = MarketDataService(active_universe=args.universe)
    logger.info(f"Triggering fundamentals update for universe '{args.universe}'...")
    summary = service.refresh_fundamentals(force=args.force)

    logger.info(
        f"Fundamentals update completed! Successful: {summary['successful']}, "
        f"Failed: {summary['failed']}."
    )


if __name__ == "__main__":
    main()

