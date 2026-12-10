"""
Standalone Script for PS-02 Strategy & Trade Planning Engine + Risk Management Engine.
Evaluates the active or historical Pre-Market Watchlist, generates signals and
hypothetical trade plans, runs mandatory Risk Engine approval/sizing checks,
persists audit logs, and prints the Markdown/JSON report.

Usage:
    python scripts/run_strategy_and_risk.py [--date YYYY-MM-DD] [--risk-profile BALANCED] [--format markdown]
"""

import argparse
import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from backend.database.connection import init_db
from backend.risk.risk_config import RiskConfig
from backend.trading.trading_orchestrator import TradingOrchestrator
from backend.trading.trading_report_generator import TradingReportGenerator


def main():
    parser = argparse.ArgumentParser(description="Run PS-02 Strategy & Risk Management Pipeline")
    parser.add_argument("--universe", default="NIFTY_50", choices=["NIFTY_50", "NIFTY_100"])
    parser.add_argument("--date", default=None, help="Target trading date YYYY-MM-DD")
    parser.add_argument("--watchlist-id", default=None, help="Optional source watchlist ID")
    parser.add_argument("--risk-profile", default="BALANCED", choices=["CONSERVATIVE", "BALANCED", "AGGRESSIVE"])
    parser.add_argument("--format", default="markdown", choices=["markdown", "json"])
    args = parser.parse_args()

    init_db()
    r_cfg = RiskConfig.from_profile(args.risk_profile)
    orchestrator = TradingOrchestrator()
    res = orchestrator.run_pipeline(
        watchlist_id=args.watchlist_id,
        trading_date=args.date,
        universe=args.universe,
        risk_config=r_cfg,
        save=True,
        generate_report=True,
    )

    if args.format == "json":
        print(TradingReportGenerator.to_json(res))
    else:
        print(TradingReportGenerator.to_markdown(res))


if __name__ == "__main__":
    main()

