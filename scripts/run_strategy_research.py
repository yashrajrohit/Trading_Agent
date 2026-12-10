"""
Standalone runner for PS-07 Strategy Research, Robustness & Walk-Forward Engine.
Runs bounded baseline evaluation and/or comparison across stored NIFTY 50 history
without altering PS-03 paper accounts or PS-02 backtest_runs.
"""

import argparse
import json
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from backend.database.connection import init_db
from backend.strategy_research import StrategyResearchConfig, StrategyResearchService


def main() -> None:
    parser = argparse.ArgumentParser(description="PS-07 Strategy Research Runner")
    parser.add_argument("--strategy", default="trend_following", help="Target strategy ID.")
    parser.add_argument("--start-date", default="2026-01-01")
    parser.add_argument("--end-date", default="2026-10-31")
    parser.add_argument("--compare", action="store_true", help="Compare all 5 registered strategies.")
    args = parser.parse_args()

    init_db()
    rs = StrategyResearchService(config=StrategyResearchConfig())

    if args.compare:
        rows = rs.compare_strategies(start_date=args.start_date, end_date=args.end_date)
        print(json.dumps(rows, indent=2, default=str))
    else:
        rep, exp = rs.run_baseline(strategy_id=args.strategy, start_date=args.start_date, end_date=args.end_date)
        print(rs.report_generator.render_baseline_markdown(exp, rep))


if __name__ == "__main__":
    main()

