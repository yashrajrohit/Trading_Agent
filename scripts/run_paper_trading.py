"""
Standalone Runner Script for PS-03 MockBroker & Paper Trading Engine.
Defaults strictly to SIGNAL_ONLY mode on a separate isolated ₹10,00,000 paper account.
AUTOMATED_PAPER execution requires explicit `--confirm` activation.
"""

import argparse
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from backend.database.connection import init_db
from backend.paper_trading import (
    PaperExecutionMode,
    PaperTradingService,
)


def main() -> None:
    parser = argparse.ArgumentParser(description="Run PS-03 Forward Paper Trading Session")
    parser.add_argument("--account-name", default="paper_nifty50_default", help="Paper account name")
    parser.add_argument("--capital", type=float, default=1_000_000.0, help="Initial capital if creating new account")
    parser.add_argument("--risk-profile", default="BALANCED", choices=["CONSERVATIVE", "BALANCED", "AGGRESSIVE"])
    parser.add_argument("--universe", default="NIFTY_50", choices=["NIFTY_50", "NIFTY_100"])
    parser.add_argument("--date", default=None, help="Target evaluation trading date YYYY-MM-DD")
    parser.add_argument(
        "--mode",
        default="SIGNAL_ONLY",
        choices=["SIGNAL_ONLY", "MANUAL", "AUTOMATED_PAPER"],
        help="Execution mode (default: SIGNAL_ONLY)",
    )
    parser.add_argument("--confirm", action="store_true", help="Explicit confirmation required for AUTOMATED_PAPER")
    args = parser.parse_args()

    init_db()
    pt = PaperTradingService()
    acc = pt.accounts.resolve_account(args.account_name)
    if acc is None:
        acc = pt.accounts.create_account(
            name=args.account_name,
            initial_capital=args.capital,
            risk_profile=args.risk_profile,
            universe=args.universe,
        )
        print(f"Created isolated paper account '{acc.account_name}' (ID: {acc.account_id}, Capital: ₹{acc.initial_capital:,.2f})")

    mode_enum = PaperExecutionMode(args.mode)
    sess = pt.start_trading(account_id=acc.account_id, mode=mode_enum, confirm_automated=args.confirm)
    print(f"Started session {sess['session_id']} | mode={sess['execution_mode']} | phase={sess['market_phase']}")

    cycle = pt.run_cycle(
        account_id=acc.account_id,
        trading_date=args.date,
        mode=mode_enum,
        confirm_automated=args.confirm,
    )
    print(
        f"Cycle complete ({cycle['trading_date']} | regime={cycle['market_regime']}): "
        f"signals_saved={cycle['signals_saved']}, duplicates_skipped={cycle['duplicates_skipped']}, "
        f"orders_submitted={cycle['orders_submitted']}"
    )

    report_md = pt.generate_daily_report(account_id=acc.account_id, output_format="markdown")
    print("\n" + report_md)
    pt.stop_trading(account_id=acc.account_id)


if __name__ == "__main__":
    main()

