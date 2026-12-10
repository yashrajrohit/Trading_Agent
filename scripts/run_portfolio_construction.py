"""
Standalone Research-Only Runner for PS-09 Portfolio Construction & Capital Allocation Engine.
Strictly isolated: never executes broker orders or modifies PS-03 paper accounts.
Usage:
    python scripts/run_portfolio_construction.py --as-of-date 2026-11-06 --optimizer risk_parity
"""

import argparse
import json
import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from backend.database.connection import init_db
from backend.portfolio_construction import (
    OptimizerType,
    PortfolioConstructionConfig,
    PortfolioConstructionService,
    RebalanceMode,
)


def main() -> None:
    parser = argparse.ArgumentParser(description="Run PS-09 Research-Only Portfolio Construction Workflow.")
    parser.add_argument("--as-of-date", default=None, help="Decision cutoff date YYYY-MM-DD (defaults to latest ^NSEI date).")
    parser.add_argument("--optimizer", default="equal_weight", choices=[o.value for o in OptimizerType], help="Primary optimizer method.")
    parser.add_argument("--start-date", default="2026-04-01", help="Research comparison start date YYYY-MM-DD.")
    parser.add_argument("--end-date", default="2026-10-31", help="Research comparison end date YYYY-MM-DD.")
    parser.add_argument("--with-research", action="store_true", help="Also run multi-allocator historical comparison & walk-forward.")
    args = parser.parse_args()

    init_db()
    cfg = PortfolioConstructionConfig()
    cfg.optimizer.default_optimizer = OptimizerType(args.optimizer)
    pc = PortfolioConstructionService(config=cfg)

    plan, opt_res, agg_rep, ranked, _ = pc.run_allocation(
        optimizer_type=OptimizerType(args.optimizer),
        decision_date=args.as_of_date,
        persist=True,
        export=True,
    )
    reb = pc.simulate_rebalance(
        optimizer_type=OptimizerType(args.optimizer),
        decision_date=plan.decision_date,
        current_holdings={a.symbol: a.target_shares for a in plan.allocations},
        current_cash_inr=plan.cash_reserve_inr,
        rebalance_mode=RebalanceMode.THRESHOLD_BASED,
        persist=True,
        export=True,
    )

    out = {
        "decision_date": plan.decision_date,
        "operating_mode": plan.operating_mode.value,
        "candidates": {
            "raw": agg_rep.total_raw_candidates,
            "eligible": agg_rep.eligible_count + agg_rep.eligible_with_limitations_count,
            "rejected": agg_rep.rejected_count,
        },
        "top_ranked": [{"rank": r.rank, "symbol": r.symbol, "score": r.total_score} for r in ranked[:5]],
        "allocation": {
            "run_id": plan.allocation_run_id,
            "optimizer": plan.optimizer_used.value,
            "status": plan.solver_status.value,
            "invested_inr": plan.invested_capital_inr,
            "cash_reserve_inr": plan.cash_reserve_inr,
            "holdings": len(plan.allocations),
        },
        "rebalance_check": {
            "rebalance_id": reb.rebalance_id,
            "should_rebalance": reb.should_rebalance,
            "paper_execution_performed": reb.paper_execution_performed,
        },
    }
    if args.with_research:
        comp = pc.run_research_comparison(args.start_date, args.end_date, persist=True, export=True)
        out["research_comparison_id"] = comp.experiment_id

    print(json.dumps(out, indent=2, default=str))


if __name__ == "__main__":
    main()

