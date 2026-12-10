"""
High-Level Backtest Service for PS-02.
Provides programmatic APIs for single-portfolio backtests, isolated individual
strategy backtests, cross-strategy comparisons, transaction cost / slippage
sensitivity sweeps, risk-profile comparisons, and walk-forward boundary slicing.
"""

from datetime import datetime, timedelta
from typing import Any, Callable, Dict, List, Optional, Literal

from backend.backtesting.backtest_config import (
    BacktestConfig,
    SlippageConfig,
)
from backend.backtesting.backtest_storage import BacktestStorage
from backend.backtesting.engine.backtest_engine import BacktestEngine
from backend.backtesting.reporting.backtest_report_generator import BacktestReportGenerator
from backend.backtesting.schemas.backtest_schema import (
    BacktestResult,
    WalkForwardWindow,
)
from backend.backtesting.schemas.performance_schema import CostSensitivityResult
from backend.backtesting.portfolio.corporate_action_handler import CorporateActionEvent
from backend.risk.risk_config import RiskConfig
from backend.strategy.strategy_config import StrategyConfig
from backend.watchlist.watchlist_config import WatchlistConfig
from backend.utils.logger import get_logger

logger = get_logger("backtest_service")


class BacktestService:
    """High-level entry point orchestrating backtests, storage, and reports."""

    def __init__(
        self,
        engine: Optional[BacktestEngine] = None,
        storage: Optional[BacktestStorage] = None,
    ):
        self.engine = engine or BacktestEngine()
        self.storage = storage or BacktestStorage()

    def run_backtest(
        self,
        config: BacktestConfig,
        save: bool = True,
        generate_report: bool = True,
        corporate_actions: Optional[List[CorporateActionEvent]] = None,
        point_in_time_records: Optional[List[Dict[str, Optional[str]]]] = None,
        entry_gate: Optional[Callable[[Any, str], bool]] = None,
    ) -> BacktestResult:
        """Execute a full event-driven backtest and optionally persist & report it."""
        result = self.engine.run(
            config=config,
            corporate_actions=corporate_actions,
            point_in_time_records=point_in_time_records,
            entry_gate=entry_gate,
        )
        if save:
            self.storage.save_backtest(result)
        if generate_report:
            report_path = BacktestReportGenerator.save_markdown_report(result)
            logger.info(f"Saved backtest Markdown report to {report_path}")
        return result

    def run_individual_strategy_backtest(
        self,
        strategy_id: str,
        universe: str = "NIFTY_50",
        start_date: str = "2024-01-01",
        end_date: str = "2026-10-31",
        initial_capital: float = 1_000_000.0,
        risk_profile: Literal["CONSERVATIVE", "BALANCED", "AGGRESSIVE"] = "BALANCED",
        save: bool = True,
        generate_report: bool = True,
    ) -> BacktestResult:
        """Isolate and backtest a single strategy plugin on the exact same engine."""
        risk_cfg = self._risk_config_for_profile(risk_profile)
        strat_cfg = StrategyConfig(
            enabled_strategies=[strategy_id],
            risk_profile=risk_profile,
        )
        wl_cfg = WatchlistConfig(universe=universe)

        config = BacktestConfig(
            backtest_name=f"{universe}_{strategy_id}_{risk_profile}",
            universe=universe,
            start_date=start_date,
            end_date=end_date,
            initial_capital=initial_capital,
            enabled_strategies=[strategy_id],
            risk_profile=risk_profile,
            risk_config=risk_cfg,
            strategy_config=strat_cfg,
            watchlist_config=wl_cfg,
        )
        return self.run_backtest(
            config=config,
            save=save,
            generate_report=generate_report,
        )

    def compare_strategies(
        self,
        strategies: Optional[List[str]] = None,
        universe: str = "NIFTY_50",
        start_date: str = "2024-01-01",
        end_date: str = "2026-10-31",
        initial_capital: float = 1_000_000.0,
        risk_profile: Literal["CONSERVATIVE", "BALANCED", "AGGRESSIVE"] = "BALANCED",
        save: bool = True,
    ) -> Dict[str, BacktestResult]:
        """Run isolated backtests for each strategy plus the combined portfolio."""
        strategy_list = strategies or [
            "trend_following",
            "momentum",
            "breakout",
            "pullback",
            "mean_reversion",
        ]
        results: Dict[str, BacktestResult] = {}

        for sid in strategy_list:
            results[sid] = self.run_individual_strategy_backtest(
                strategy_id=sid,
                universe=universe,
                start_date=start_date,
                end_date=end_date,
                initial_capital=initial_capital,
                risk_profile=risk_profile,
                save=save,
                generate_report=False,
            )

        # Combined portfolio benchmark across all requested strategies
        combined_cfg = BacktestConfig(
            backtest_name=f"{universe}_combined_{risk_profile}",
            universe=universe,
            start_date=start_date,
            end_date=end_date,
            initial_capital=initial_capital,
            enabled_strategies=strategy_list,
            risk_profile=risk_profile,
            risk_config=self._risk_config_for_profile(risk_profile),
            strategy_config=StrategyConfig(
                enabled_strategies=strategy_list,
                risk_profile=risk_profile,
            ),
            watchlist_config=WatchlistConfig(universe=universe),
        )
        results["combined_portfolio"] = self.run_backtest(
            config=combined_cfg,
            save=save,
            generate_report=True,
        )
        return results

    def run_cost_sensitivity(
        self,
        base_config: BacktestConfig,
        slippage_bps_levels: Optional[List[float]] = None,
        save: bool = False,
    ) -> List[CostSensitivityResult]:
        """Measure robustness across zero/base/high slippage scenarios."""
        levels = slippage_bps_levels if slippage_bps_levels is not None else [0.0, 5.0, 20.0]
        labels = {0.0: "LOW (0 bps)", 5.0: "BASE (5 bps)", 20.0: "HIGH (20 bps)"}
        out: List[CostSensitivityResult] = []

        for bps in levels:
            scenario_label = labels.get(bps, f"SLIPPAGE_{bps:g}_BPS")
            cfg = base_config.model_copy(
                deep=True,
                update={
                    "backtest_id": None,
                    "backtest_name": f"{base_config.backtest_name}_slip_{bps:g}bps",
                    "slippage_config": SlippageConfig(
                        model_type="FIXED_BPS",
                        fixed_bps=float(bps),
                    ),
                },
            )
            res = self.run_backtest(config=cfg, save=save, generate_report=False)
            out.append(
                CostSensitivityResult(
                    scenario_name=scenario_label,
                    slippage_bps=float(bps),
                    total_trades=res.metrics.total_trades,
                    net_pnl=res.metrics.net_pnl,
                    total_return_pct=res.metrics.total_return_pct,
                    total_costs=res.metrics.total_transaction_costs,
                    total_slippage=res.metrics.total_slippage_cost,
                    sharpe_ratio=res.metrics.sharpe_ratio,
                    maximum_drawdown_pct=res.metrics.maximum_drawdown_pct,
                )
            )
        return out

    def run_risk_profile_comparison(
        self,
        base_config: BacktestConfig,
        profiles: Optional[List[Literal["CONSERVATIVE", "BALANCED", "AGGRESSIVE"]]] = None,
        save: bool = True,
    ) -> Dict[str, BacktestResult]:
        """Evaluate the exact same signal set across Risk Engine profiles."""
        target_profiles = profiles or ["CONSERVATIVE", "BALANCED", "AGGRESSIVE"]
        results: Dict[str, BacktestResult] = {}

        for profile in target_profiles:
            r_cfg = self._risk_config_for_profile(profile)
            s_cfg = base_config.strategy_config.model_copy(
                deep=True,
                update={"risk_profile": profile},
            )
            cfg = base_config.model_copy(
                deep=True,
                update={
                    "backtest_id": None,
                    "backtest_name": f"{base_config.backtest_name}_{profile}",
                    "risk_profile": profile,
                    "risk_config": r_cfg,
                    "strategy_config": s_cfg,
                },
            )
            results[profile] = self.run_backtest(config=cfg, save=save, generate_report=False)
        return results

    @staticmethod
    def build_walk_forward_windows(
        start_date: str,
        end_date: str,
        train_months: int = 12,
        validation_months: int = 3,
        test_months: int = 3,
        step_months: int = 3,
    ) -> List[WalkForwardWindow]:
        """
        Pure date-slicing helper producing disjoint Train / Validation / Test boundaries
        for walk-forward evaluation without optimization leakage.
        """
        start_dt = datetime.strptime(start_date, "%Y-%m-%d")
        end_dt = datetime.strptime(end_date, "%Y-%m-%d")
        windows: List[WalkForwardWindow] = []

        def _add_months(dt: datetime, months: int) -> datetime:
            return dt + timedelta(days=30 * months)

        cursor = start_dt
        idx = 1
        while True:
            tr_start = cursor
            tr_end = _add_months(tr_start, train_months) - timedelta(days=1)
            val_start = tr_end + timedelta(days=1)
            val_end = _add_months(val_start, validation_months) - timedelta(days=1)
            te_start = val_end + timedelta(days=1)
            te_end = _add_months(te_start, test_months) - timedelta(days=1)
            if te_end > end_dt:
                break
            windows.append(
                WalkForwardWindow(
                    window_id=f"WF_{idx:02d}",
                    train_start=tr_start.strftime("%Y-%m-%d"),
                    train_end=tr_end.strftime("%Y-%m-%d"),
                    validation_start=val_start.strftime("%Y-%m-%d"),
                    validation_end=val_end.strftime("%Y-%m-%d"),
                    test_start=te_start.strftime("%Y-%m-%d"),
                    test_end=te_end.strftime("%Y-%m-%d"),
                )
            )
            idx += 1
            cursor = _add_months(cursor, step_months)

        return windows

    @staticmethod
    def _risk_config_for_profile(
        risk_profile: Literal["CONSERVATIVE", "BALANCED", "AGGRESSIVE"]
    ) -> RiskConfig:
        return RiskConfig.from_profile(risk_profile)
