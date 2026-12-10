"""
Script to initialize SQLite database tables and seed index constituents.
Usage: python scripts/initialize_database.py [--universe NIFTY_50]
"""

import sys
import argparse
from pathlib import Path

# Add project root to sys.path
BASE_DIR = Path(__file__).resolve().parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from backend.database.connection import init_db
from backend.data_engine.universe_manager import StockUniverseManager
from backend.utils.logger import get_logger

logger = get_logger("script_init_db")


def main():
    parser = argparse.ArgumentParser(description="Initialize Market Data Engine SQLite database.")
    parser.add_argument(
        "--universe",
        default="NIFTY_50",
        choices=["NIFTY_50", "NIFTY_100"],
        help="Active stock universe to initialize and sync.",
    )
    args = parser.parse_args()

    logger.info("Initializing database schema...")
    init_db()

    logger.info(f"Syncing initial constituent universe: {args.universe}...")
    mgr = StockUniverseManager(active_universe=args.universe)
    result = mgr.sync_universe_to_database()

    logger.info(
        f"Database initialization complete! "
        f"Synced {result['constituents_count']} constituents for {result['index_name']} from {result['source']}."
    )


if __name__ == "__main__":
    main()

