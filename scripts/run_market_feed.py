"""
Standalone Runner Script for PS-04 Market Feed & Forward Validation Engine.
Audits provider capabilities, executes validated polling (strictly tagged by DataMode),
records deduplicated forward observations, optionally triggers an isolated SIGNAL_ONLY
paper cycle, and prints Quality + Forward Validation reports.
"""

import argparse
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from backend.database.connection import init_db
from backend.market_feed import MarketFeedConfig, MarketFeedService


def main() -> None:
    parser = argparse.ArgumentParser(description="Run PS-04 Market Feed & Forward Validation")
    parser.add_argument("--universe", default="NIFTY_50", choices=["NIFTY_50", "NIFTY_100"])
    parser.add_argument("--provider", default="local_eod_store", choices=["yfinance_delayed", "local_eod_store"])
    parser.add_argument("--account-id", default=None, help="Optional paper account for SIGNAL_ONLY forward cycle")
    parser.add_argument("--allow-closed", action="store_true", help="Allow maintenance poll outside regular NSE hours")
    args = parser.parse_args()

    init_db()
    cfg = MarketFeedConfig(universe=args.universe, primary_provider=args.provider)
    mf = MarketFeedService(config=cfg)

    quotes, summary = mf.fetch_and_validate_once(allow_when_market_closed=args.allow_closed or True, record=True)
    print(
        f"[PS-04 Poll] Provider={summary.provider} Mode={summary.data_mode.value} | "
        f"Completion={summary.completion_pct:.1f}% (Valid={summary.valid_count}, Stale={summary.stale_count}, Missing={summary.missing_count})"
    )

    if args.account_id:
        acc = mf.paper_bridge.paper_service.accounts.resolve_account(args.account_id)
        if acc:
            cyc = mf.paper_bridge.run_signal_only_forward_cycle(
                account_id=acc.account_id, quotes=quotes, summary=summary
            )
            print(f"[PS-04 -> PS-03 SIGNAL_ONLY] Result: {cyc}")

    print("\n" + mf.build_quality_report(output_format="markdown"))


if __name__ == "__main__":
    main()

