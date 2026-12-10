"""
Standalone Backtest Runner Script for PS-02.
Supports combined portfolio simulation, isolated strategy comparisons,
cost/slippage sensitivity checks, and risk-profile comparisons.
"""

import argparse
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from backend.backtesting.backtest_config import BacktestConfig
from backend.backtesting.backtest_service import BacktestService
from backend.backtesting.reporting.backtest_report_generator import BacktestReportGenerator
from backend.database.connection import init_db
from backend.strategy.strategy_config import StrategyConfig
from backend.watchlist.watchlist_config import WatchlistConfig


def main() -> None:
    parser = argparse.ArgumentParser(description="Run PS-02 Event-Driven Backtest Scenarios")
    parser.add_argument("--universe", default="NIFTY_50", choices=["NIFTY_50", "NIFTY_100"])
    parser.add_argument("--start-date", default="2024-01-01")
    parser.add_argument("--end-date", default="2026-10-31")
    parser.add_argument("--capital", type=float, default=1_000_000.0)
    parser.add_argument("--risk-profile", default="BALANCED", choices=["CONSERVATIVE", "BALANCED", "AGGRESSIVE"])
    parser.add_argument("--strategy", default=None, help="Run isolated single strategy (optional)")
    parser.add_argument("--compare-strategies", action="store_true", help="Compare all 5 strategies + combined")
    parser.add_argument("--cost-sensitivity", action="store_true", help="Run 0/5/20 bps slippage sensitivity")
    parser.add_argument("--compare-risk-profiles", action="store_true", help="Compare CONSERVATIVE/BALANCED/AGGRESSIVE")
    parser.add_argument("--no-save", action="store_true", help="Skip persisting results to SQLite and disk")
    args = parser.parse_args()

    init_db()
    service = BacktestService()
    save_flag = not args.no_save

    if args.compare_strategies:
        results = service.compare_strategies(
            universe=args.universe,
            start_date=args.start_date,
            end_date=args.end_date,
            initial_capital=args.capital,
            risk_profile=args.risk_profile,
            save=save_flag,
        )
        print(BacktestReportGenerator.comparison_to_markdown(results))
        return

    base_cfg = BacktestConfig(
        backtest_name=f"{args.universe}_{args.strategy or 'combined'}_{args.risk_profile}",
        universe=args.universe,
        start_date=args.start_date,
        end_date=args.end_date,
        initial_capital=args.capital,
        enabled_strategies=[args.strategy] if args.strategy else None,
        risk_profile=args.risk_profile,
        risk_config=service._risk_config_for_profile(args.risk_profile),
        strategy_config=StrategyConfig(
            enabled_strategies=[args.strategy] if args.strategy else [
                "trend_following", "momentum", "breakout", "pullback", "mean_reversion"
            ],
            risk_profile=args.risk_profile,
        ),
        watchlist_config=WatchlistConfig(universe=args.universe),
    )

    if args.cost_sensitivity:
        scenarios = service.run_cost_sensitivity(base_cfg, slippage_bps_levels=[0.0, 5.0, 20.0], save=False)
        print(BacktestReportGenerator.sensitivity_to_markdown(scenarios))
        return

    if args.compare_risk_profiles:
        prof_results = service.run_risk_profile_comparison(base_cfg, save=save_flag)
        print(BacktestReportGenerator.comparison_to_markdown(prof_results))
        return

    res = service.run_backtest(base_cfg, save=save_flag, generate_report=save_flag)
    print(BacktestReportGenerator.to_markdown(res, max_trades_rows=25))


if __name__ == "__main__":
    main()

