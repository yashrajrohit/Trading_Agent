"""
Standalone PS-08A Historical Disclosure Research & Event-Risk Validation Runner.
Usage:
    python scripts/run_event_risk_research.py --symbol RELIANCE --start-date 2026-07-01 --end-date 2026-08-31 --strategy trend_following --policy POL_B_EARNINGS_WINDOW
"""

import argparse
import json
import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from backend.database.connection import init_db
from backend.event_risk_research import (
    EventRiskResearchConfig,
    EventRiskResearchService,
    UniverseBackfillMode,
)


def main() -> None:
    parser = argparse.ArgumentParser(description="Run PS-08A Historical Disclosure Research & Event-Risk Validation.")
    parser.add_argument("--symbol", default=None, help="Single symbol (e.g. RELIANCE) or omitted for full NIFTY_50.")
    parser.add_argument("--start-date", default="2026-07-01", help="Start date YYYY-MM-DD.")
    parser.add_argument("--end-date", default="2026-08-31", help="End date YYYY-MM-DD.")
    parser.add_argument("--strategy", default="trend_following", help="PS-02 strategy ID.")
    parser.add_argument("--policy", default="POL_B_EARNINGS_WINDOW", help="Event-risk policy ID.")
    parser.add_argument("--skip-backfill", action="store_true", help="Skip live HTTP NSE backfill and audit/study stored disclosures.")
    args = parser.parse_args()

    init_db()
    err = EventRiskResearchService(config=EventRiskResearchConfig())
    out: dict = {}

    if not args.skip_backfill:
        syms = [s.strip() for s in args.symbol.split(",") if s.strip()] if args.symbol else None
        job = err.run_nse_backfill(
            start_date=args.start_date,
            end_date=args.end_date,
            symbols=syms,
            universe_mode=UniverseBackfillMode.CURRENT_NIFTY50_BACKFILL,
        )
        out["backfill_job"] = job.model_dump(mode="json")

    audit = err.run_quality_audit(args.start_date, args.end_date, min_events=1)
    out["quality_audit"] = audit.model_dump(mode="json")

    study = err.run_event_impact_study(args.start_date, args.end_date)
    out["event_study"] = {"study_id": study.study_id, "events_analyzed": study.total_events_analyzed}

    comp = err.run_strategy_comparison(args.strategy, args.policy, args.start_date, args.end_date)
    out["strategy_comparison"] = {
        "experiment_id": comp.experiment_id,
        "acceptance_status": comp.acceptance_status.value,
        "deltas": comp.deltas,
    }
    print(json.dumps(out, indent=2, default=str))


if __name__ == "__main__":
    main()

