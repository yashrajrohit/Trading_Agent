"""
Standalone Research-Only Runner for PS-10 Execution Quality & Market Microstructure Research.
Never creates paper/live orders or mutates PS-03 / PS-09 accounting records.
Usage:
    python scripts/run_execution_research.py --as-of-date 2026-11-06 --strategy trend_following --start-date 2026-07-01 --end-date 2026-08-31
"""

import argparse
import json
import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from backend.database.connection import init_db
from backend.execution_research import ExecutionResearchConfig, ExecutionResearchService


def main() -> None:
    parser = argparse.ArgumentParser(description="Run PS-10 Research-Only Execution Quality & Microstructure Pipeline.")
    parser.add_argument("--as-of-date", default="2026-11-06", help="Liquidity & capacity snapshot date YYYY-MM-DD.")
    parser.add_argument("--symbol", default="RELIANCE.NS", help="Symbol for market impact & simulation sample.")
    parser.add_argument("--strategy", default="trend_following", help="PS-02 strategy ID for execution cost research.")
    parser.add_argument("--start-date", default="2026-07-01", help="Strategy execution research start date YYYY-MM-DD.")
    parser.add_argument("--end-date", default="2026-08-31", help="Strategy execution research end date YYYY-MM-DD.")
    parser.add_argument("--skip-strategy-sweep", action="store_true", help="Run fast audit/liquidity/impact/capacity checks only.")
    args = parser.parse_args()

    init_db()
    ex = ExecutionResearchService(config=ExecutionResearchConfig())

    dq, fq, _ = ex.run_execution_quality_audit(persist=True, export=True)
    tca = ex.run_cost_analysis(as_of_date=args.as_of_date, persist=True, export=True)
    slip = ex.run_slippage_analysis(export=True)
    liq = ex.run_liquidity_analysis(as_of_date=args.as_of_date, persist=True, export=True)
    imp = ex.run_market_impact_analysis(symbol=args.symbol, as_of_date=args.as_of_date, persist=True, export=True)
    cap = ex.run_portfolio_capacity_analysis(persist=True, export=True)

    out = {
        "data_quality": {"audit_id": dq.audit_id, "total_orders": dq.total_orders_inspected, "observed_ps03": dq.observed_paper_orders_count, "simulated_ps02": dq.simulated_backtest_orders_count},
        "fill_quality": {"mean_fill_ratio": fq.mean_fill_ratio, "completion_rate_pct": fq.completion_rate_pct, "exchange_latency": fq.real_exchange_latency_status.value},
        "tca": {"analysis_id": tca.analysis_id, "notional_inr": tca.total_notional_inr, "mean_cost_bps": tca.mean_cost_bps, "spread_provenance": tca.spread_provenance.value},
        "slippage": {"simulated_mean_bps": slip.simulated_mean_bps, "observed_paper_mean_bps": slip.observed_paper_mean_bps},
        "liquidity": {"symbols": liq.symbols_evaluated, "tiers": liq.tier_counts},
        "market_impact": {"calibration_eligible": imp.calibration_eligible, "observed_samples": imp.observed_calibration_samples},
        "portfolio_capacity": {"ps09_run_id": cap.ps09_allocation_run_id, "all_in_cost_inr": cap.total_all_in_cost_inr, "capacity_5pct_adv_inr": cap.portfolio_capacity_5pct_adv_inr},
    }

    if not args.skip_strategy_sweep:
        rep = ex.run_strategy_execution_research(
            strategy_id=args.strategy,
            start_date=args.start_date,
            end_date=args.end_date,
            policy_ids=["POL_A_PS03_BASELINE", "POL_B_CONSERVATIVE_SLIPPAGE", "POL_C_PARTICIPATION_CAPPED"],
            include_cost_stress=True,
            persist=True,
            export=True,
        )
        out["strategy_research"] = {
            "experiment_id": rep.experiment_id,
            "viability": [{"policy": r.policy_id, "net_pnl": r.net_pnl_inr, "status": r.viability_status.value} for r in rep.rows],
        }

    print(json.dumps(out, indent=2, default=str))


if __name__ == "__main__":
    main()

