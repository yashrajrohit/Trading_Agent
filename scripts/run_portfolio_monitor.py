"""
Standalone runner script for PS-05 Portfolio Monitoring Engine.
Runs one complete read-only monitoring cycle on the specified paper account,
optionally exports artifacts, and exits without triggering any trading actions.
"""

import argparse
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from backend.database.connection import init_db
from backend.portfolio_monitoring import (
    PortfolioMonitoringConfig,
    PortfolioMonitoringService,
    SnapshotType,
)


def main() -> None:
    parser = argparse.ArgumentParser(description="PS-05 Standalone Portfolio Monitor")
    parser.add_argument("--account", default=None, help="Target paper account ID or name.")
    parser.add_argument("--risk-profile", default="BALANCED", choices=["CONSERVATIVE", "BALANCED", "AGGRESSIVE"])
    parser.add_argument("--output-format", default="markdown", choices=["markdown", "json", "csv"])
    parser.add_argument("--export", action="store_true", help="Export all JSON/Markdown/CSV artifacts.")
    parser.add_argument("--no-persist", action="store_true", help="Evaluate read-only without persisting snapshots/alerts.")
    args = parser.parse_args()

    init_db()
    svc = PortfolioMonitoringService(config=PortfolioMonitoringConfig(risk_profile=args.risk_profile))

    if args.export:
        rep = svc.generate_portfolio_report(
            account_id_or_name=args.account,
            output_format=args.output_format,
            export_files=True,
            persist_snapshot=not args.no_persist,
        )
        print(rep["formatted"])
        print("\nExported Artifacts:")
        for k, v in rep["exported_paths"].items():
            print(f"  - {k}: {v}")
    else:
        res = svc.run_monitoring_cycle(
            account_id_or_name=args.account,
            snapshot_type=SnapshotType.MONITORING_CYCLE,
            persist_snapshot=not args.no_persist,
            persist_alerts=not args.no_persist,
        )
        print(svc.report_generator.format_output(res, output_format=args.output_format))


if __name__ == "__main__":
    main()

