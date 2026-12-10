"""
Standalone Research-Only Runner for PS-11 Quantitative Strategy Intelligence & Adaptive Allocation.
Executes full pipeline cleanly in RESEARCH_ONLY mode without touching live/paper orders or accounts.
"""

import argparse
import json
import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from backend.database.connection import init_db
from backend.strategy_intelligence import StrategyIntelligenceConfig, StrategyIntelligenceService


def main():
    parser = argparse.ArgumentParser(description="PS-11 Strategy Intelligence & Adaptive Allocation Runner")
    parser.add_argument("--start-date", default="2026-01-01")
    parser.add_argument("--end-date", default="2026-10-30")
    parser.add_argument("--as-of-date", default=None)
    parser.add_argument("--holdout-months", type=int, default=1)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--skip-event-comparison", action="store_true")
    args = parser.parse_args()

    init_db()
    cfg = StrategyIntelligenceConfig(random_seed=args.seed)
    svc = StrategyIntelligenceService(config=cfg)
    res = svc.run_full_intelligence_pipeline(
        start_date=args.start_date,
        end_date=args.end_date,
        as_of_date=args.as_of_date,
        holdout_months=args.holdout_months,
        include_event_comparison=not args.skip_event_comparison,
        persist=True,
        export=True,
    )
    print(
        json.dumps(
            {
                "experiment_id": res.experiment_id,
                "span": f"{res.start_date}..{res.end_date}",
                "as_of_date": res.as_of_date,
                "total_strategies": res.universe_report.total_strategies,
                "eligible_research_scope": res.eligibility_report.eligible_strategy_ids,
                "excluded_strategies": res.eligibility_report.excluded_strategy_ids,
                "overall_conclusion": res.overall_conclusion.value,
                "equal_weight_net_pct": res.adaptive_report.equal_weight_net_return_pct,
                "adaptive_net_pct": res.adaptive_report.adaptive_net_return_pct,
                "walk_forward_folds": len(res.walk_forward_report.folds) if res.walk_forward_report else 0,
                "holdout_preserved_untouched": res.walk_forward_report.holdout_preserved_untouched if res.walk_forward_report else None,
                "robustness_survived": (
                    f"{res.robustness_report.adaptive_survived_stress_count}/{res.robustness_report.total_scenarios}"
                    if res.robustness_report
                    else None
                ),
                "verdict": res.research_only_verdict,
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()

