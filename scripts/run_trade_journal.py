"""
Standalone runner script for PS-06 Trade Journal & Execution Analytics Engine.
Synchronizes PS-03 records idempotently into PS-06 journal projections and exports
account-isolated Markdown/JSON/CSV reports without modifying source trading ledgers.
"""

import argparse
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from backend.database.connection import init_db
from backend.trade_journal import TradeJournalConfig, TradeJournalService


def main() -> None:
    parser = argparse.ArgumentParser(description="PS-06 Standalone Trade Journal Sync & Report")
    parser.add_argument("--account", default=None, help="Target paper account ID or name.")
    parser.add_argument("--output-format", default="markdown", choices=["markdown", "json", "csv"])
    parser.add_argument("--export", action="store_true", help="Export all JSON/Markdown/CSV artifacts.")
    args = parser.parse_args()

    init_db()
    tj = TradeJournalService(config=TradeJournalConfig())
    sync_res = tj.sync_trade_lifecycle(account_id_or_name=args.account)
    rep = tj.generate_trade_journal_report(
        account_id_or_name=args.account,
        output_format=args.output_format,
        export_files=args.export,
        sync_first=False,
    )
    print(f"[SYNC] {sync_res.sync_id} | Account={sync_res.account_id} | Discovered={sync_res.trades_discovered} | Recon={sync_res.reconciliation_status.value}")
    print(rep["formatted"])
    if rep["exported_paths"]:
        print("\nExported Artifacts:")
        for k, v in rep["exported_paths"].items():
            print(f"  - {k}: {v}")


if __name__ == "__main__":
    main()

