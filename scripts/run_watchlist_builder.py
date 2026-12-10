"""
Standalone Runner Script for PS-02 Pre-Market Watchlist Builder.
Generates a deterministic pre-market watchlist, prints the Markdown summary,
and persists SQLite, JSON, Parquet, and Markdown artifacts.

Usage:
    python scripts/run_watchlist_builder.py [--universe NIFTY_50] [--date YYYY-MM-DD] [--profile balanced] [--top 10]
"""

import argparse
import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from backend.database.connection import init_db
from backend.watchlist.watchlist_config import WatchlistConfig
from backend.watchlist.watchlist_builder import WatchlistBuilder
from backend.watchlist.report_generator import WatchlistReportGenerator


def main():
    parser = argparse.ArgumentParser(description="Run PS-02 Pre-Market Watchlist Builder")
    parser.add_argument("--universe", default="NIFTY_50", choices=["NIFTY_50", "NIFTY_100"])
    parser.add_argument("--date", default=None, help="Target trading date YYYY-MM-DD (default: today IST)")
    parser.add_argument(
        "--profile",
        default="balanced",
        choices=["balanced", "trend_momentum", "breakout_focus", "mean_reversion"],
    )
    parser.add_argument("--top", type=int, default=10, help="Maximum watchlist size")
    parser.add_argument("--format", default="markdown", choices=["markdown", "json"], help="Console output format")
    args = parser.parse_args()

    init_db()
    cfg = WatchlistConfig.from_profile(args.profile, universe=args.universe, max_watchlist_size=args.top)
    builder = WatchlistBuilder()
    result = builder.generate_watchlist(trading_date=args.date, config=cfg, save=True, generate_report=True)

    if args.format == "json":
        print(WatchlistReportGenerator.to_json(result))
    else:
        print(WatchlistReportGenerator.to_markdown(result))


if __name__ == "__main__":
    main()

