"""
Research Experiment Registry & Reproducible Backtest Adapter for PS-07.
Wraps PS-02 BacktestService/BacktestEngine (save=False by default so PS-02 backtest_runs
stay completely isolated) while enforcing immutable experiment specifications and runs.
"""

import uuid
from typing import Any, Dict, List, Optional

from backend.backtesting.backtest_config import (
    BacktestConfig,
    ExecutionConfig,
    SlippageConfig,
    TransactionCostConfig,
)
from backend.backtesting.backtest_service import BacktestService
from backend.backtesting.schemas.backtest_schema import BacktestResult
from backend.risk.risk_config import RiskConfig
from backend.strategy.strategy_config import StrategyConfig
from backend.strategy_research.config import StrategyResearchConfig
from backend.strategy_research.enums import (
    DataEligibilityStatus,
    ExperimentStatus,
    ExperimentType,
)
from backend.strategy_research.repositories.research_repository import ResearchRepository
from backend.strategy_research.schemas import (
    CompactPerformanceSummary,
    ResearchExperiment,
    ResearchExperimentRun,
    StrategyResearchVersion,
)
from backend.strategy_research.services.strategy_registry_service import StrategyResearchRegistryService
from backend.strategy_research.utils.hashing import canonical_hash
from backend.strategy_research.validation.data_integrity import ResearchDataValidator
from backend.utils.helpers import get_current_ist_time
from backend.watchlist.watchlist_config import WatchlistConfig


class ExperimentService:
    """Creates, persists, retrieves, and executes immutable research experiments."""

    def __init__(
        self,
        research_config: Optional[StrategyResearchConfig] = None,
        repository: Optional[ResearchRepository] = None,
        registry_service: Optional[StrategyResearchRegistryService] = None,
        data_validator: Optional[ResearchDataValidator] = None,
        backtest_service: Optional[BacktestService] = None,
    ):
        self.research_config = research_config or StrategyResearchConfig()
        self.repository = repository or ResearchRepository()
        self.registry_service = registry_service or StrategyResearchRegistryService(repository=self.repository)
        self.data_validator = data_validator or ResearchDataValidator()
        self.backtest_service = backtest_service or BacktestService()

    def create_experiment(
        self,
        experiment_type: ExperimentType,
        strategy_id: str,
        start_date: str,
        end_date: str,
        experiment_name: Optional[str] = None,
        strategy_config: Optional[StrategyConfig] = None,
        execution_config: Optional[ExecutionConfig] = None,
        transaction_cost_config: Optional[TransactionCostConfig] = None,
        slippage_config: Optional[SlippageConfig] = None,
        universe: Optional[str] = None,
        benchmark: Optional[str] = None,
        risk_profile: Optional[str] = None,
        random_seed: Optional[int] = None,
        training_window: Optional[str] = None,
        validation_window: Optional[str] = None,
        test_window: Optional[str] = None,
        extra_config: Optional[Dict[str, Any]] = None,
        point_in_time_records: Optional[List[Dict[str, Optional[str]]]] = None,
    ) -> ResearchExperiment:
        univ = universe or self.research_config.universe
        bmk = benchmark or self.research_config.benchmark
        rprof = risk_profile or self.research_config.risk_profile
        seed = random_seed if random_seed is not None else self.research_config.experiments.default_random_seed

        exec_cfg = execution_config or ExecutionConfig()
        cost_cfg = transaction_cost_config or TransactionCostConfig()
        slip_cfg = slippage_config or SlippageConfig()

        ver: StrategyResearchVersion = self.registry_service.register_version(
            strategy_id=strategy_id,
            strategy_config=strategy_config,
            risk_profile=rprof,
            universe=univ,
            benchmark=bmk,
            execution_config=exec_cfg,
            transaction_cost_config=cost_cfg,
            slippage_config=slip_cfg,
        )

        manifest, eligibility = self.data_validator.build_manifest_and_eligibility(
            universe=univ,
            benchmark=bmk,
            start_date=start_date,
            end_date=end_date,
            point_in_time_records=point_in_time_records,
        )

        payload = {
            "experiment_type": experiment_type.value,
            "strategy_id": ver.strategy_id,
            "strategy_version_id": ver.version_id,
            "strategy_config_hash": ver.config_hash,
            "universe": univ,
            "benchmark": bmk,
            "start_date": start_date,
            "end_date": end_date,
            "training_window": training_window,
            "validation_window": validation_window,
            "test_window": test_window,
            "risk_profile": rprof,
            "risk_config_hash": ver.risk_config_hash,
            "execution_config": exec_cfg.model_dump(mode="json"),
            "cost_config": cost_cfg.model_dump(mode="json"),
            "slippage_config": slip_cfg.model_dump(mode="json"),
            "data_manifest_hash": manifest.manifest_hash,
            "random_seed": seed,
            "extra_config": extra_config or {},
        }
        exp_hash = canonical_hash(payload)
        exp_id = f"EXP_{experiment_type.value[:4]}_{ver.strategy_id[:6].upper()}_{exp_hash[:8].upper()}_{uuid.uuid4().hex[:4].upper()}"
        now_iso = get_current_ist_time().isoformat()

        exp = ResearchExperiment(
            experiment_id=exp_id,
            experiment_name=experiment_name or f"{experiment_type.value}_{ver.strategy_id}_{start_date}_{end_date}",
            experiment_type=experiment_type,
            strategy_id=ver.strategy_id,
            strategy_version_id=ver.version_id,
            strategy_config_hash=ver.config_hash,
            universe_id=univ,
            universe_definition_hash=canonical_hash({"universe": univ, "method": manifest.universe_method}),
            benchmark_id=bmk,
            start_date=start_date,
            end_date=end_date,
            training_window=training_window,
            validation_window=validation_window,
            test_window=test_window,
            execution_config_hash=ver.execution_config_hash,
            risk_config_hash=ver.risk_config_hash,
            data_manifest_hash=manifest.manifest_hash,
            random_seed=seed,
            experiment_config_hash=exp_hash,
            eligibility_status=eligibility.status,
            is_survivorship_bias_free=manifest.is_survivorship_bias_free,
            experiment_status=ExperimentStatus.CREATED,
            manifest=manifest,
            eligibility=eligibility,
            config_payload=payload,
            created_at=now_iso,
        )
        saved, _ = self.repository.save_experiment(exp)
        return saved

    @staticmethod
    def build_backtest_config(
        strategy_id: str,
        start_date: str,
        end_date: str,
        strategy_config: Optional[StrategyConfig] = None,
        risk_profile: str = "BALANCED",
        universe: str = "NIFTY_50",
        benchmark: str = "^NSEI",
        initial_capital: float = 1_000_000.0,
        execution_config: Optional[ExecutionConfig] = None,
        transaction_cost_config: Optional[TransactionCostConfig] = None,
        slippage_config: Optional[SlippageConfig] = None,
        warmup_period: int = 200,
        tag: str = "PS07",
    ) -> BacktestConfig:
        s_cfg = (strategy_config or StrategyConfig(enabled_strategies=[strategy_id])).model_copy(
            deep=True,
            update={"enabled_strategies": [strategy_id]},
        )
        return BacktestConfig(
            backtest_name=f"{tag}_{universe}_{strategy_id}_{start_date}_{end_date}",
            universe=universe,
            start_date=start_date,
            end_date=end_date,
            initial_capital=initial_capital,
            benchmark_symbol=benchmark,
            enabled_strategies=[strategy_id],
            risk_profile=risk_profile,
            risk_config=RiskConfig.from_profile(risk_profile),
            strategy_config=s_cfg,
            watchlist_config=WatchlistConfig(universe=universe, benchmark=benchmark),
            execution_config=execution_config or ExecutionConfig(),
            transaction_cost_config=transaction_cost_config or TransactionCostConfig(),
            slippage_config=slippage_config or SlippageConfig(),
            warmup_period=warmup_period,
        )

    @staticmethod
    def summarize_backtest(res: BacktestResult) -> CompactPerformanceSummary:
        m = res.metrics
        n = m.total_trades
        warn = (
            f"Small completed trade sample (n={n} < 30)."
            if 0 < n < 30
            else ("Zero completed trades executed in this window." if n == 0 else None)
        )
        return CompactPerformanceSummary(
            total_trades=m.total_trades,
            winning_trades=m.winning_trades,
            losing_trades=m.losing_trades,
            win_rate_pct=m.win_rate_pct if m.total_trades > 0 else None,
            profit_factor=m.profit_factor,
            expectancy_inr=m.expectancy if m.total_trades > 0 else None,
            gross_pnl=m.gross_pnl,
            net_pnl=m.net_pnl,
            total_return_pct=m.total_return_pct,
            cagr_pct=m.cagr_pct,
            maximum_drawdown_pct=m.maximum_drawdown_pct,
            sharpe_ratio=m.sharpe_ratio,
            sortino_ratio=m.sortino_ratio,
            calmar_ratio=m.calmar_ratio,
            avg_holding_days=m.average_holding_period,
            total_transaction_costs=m.total_transaction_costs,
            total_slippage_cost=m.total_slippage_cost,
            turnover_ratio=m.turnover_ratio,
            average_exposure_pct=m.average_exposure_pct,
            benchmark_return_pct=res.benchmark_comparison.benchmark_total_return_pct,
            backtest_id=res.run.backtest_id,
            is_survivorship_bias_free=res.run.is_survivorship_bias_free,
            sample_warning=warn,
        )

    def run_isolated_backtest(
        self,
        config: BacktestConfig,
        point_in_time_records: Optional[List[Dict[str, Optional[str]]]] = None,
    ) -> BacktestResult:
        """Invoke existing PS-02 BacktestEngine strictly with save=False & generate_report=False."""
        return self.backtest_service.run_backtest(
            config=config,
            save=False,
            generate_report=False,
            point_in_time_records=point_in_time_records,
        )

    def ensure_eligible(self, exp: ResearchExperiment) -> None:
        if exp.eligibility_status == DataEligibilityStatus.INELIGIBLE:
            msg = "; ".join(exp.eligibility.blocking_errors) or "Dataset INELIGIBLE for research."
            self.repository.update_experiment_status(
                exp.experiment_id,
                ExperimentStatus.FAILED,
                completed_at=get_current_ist_time().isoformat(),
                failure_reason=msg,
            )
            raise ValueError(f"Experiment {exp.experiment_id} rejected: {msg}")

