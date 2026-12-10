"""
Unified Orchestration Service for PS-07 Strategy Research, Robustness, Walk-Forward & Paper Trials.
Provides cohesive programmatic and CLI interfaces over immutable strategy versions,
reproducible experiments, data integrity manifests, baseline/search/walk-forward/OOS/robustness/regime/
statistical validation, promotion gates, and isolated PS-03/04/05/06 paper trials.
"""

import uuid
from typing import Any, Dict, List, Optional

from backend.backtesting.backtest_service import BacktestService
from backend.data_engine.data_service import MarketDataService
from backend.paper_trading.storage.paper_trading_storage import PaperTradingStorage
from backend.strategy.strategy_config import StrategyConfig
from backend.strategy_research.config import StrategyResearchConfig
from backend.strategy_research.enums import ExperimentStatus, ExperimentType
from backend.strategy_research.reporting.research_report import ResearchReportGenerator
from backend.strategy_research.repositories.research_repository import ResearchRepository
from backend.strategy_research.schemas import (
    BaselineStrategyReport,
    OutOfSampleResult,
    PaperTrialState,
    ParameterSearchResult,
    PromotionDecision,
    RegimeAnalysisResult,
    ResearchExperiment,
    ResearchExperimentRun,
    RobustnessResult,
    StatisticalValidationResult,
    StrategyResearchVersion,
    WalkForwardResult,
)
from backend.strategy_research.services.experiment_service import ExperimentService
from backend.strategy_research.services.out_of_sample_service import OutOfSampleService
from backend.strategy_research.services.paper_trial_service import PaperTrialService
from backend.strategy_research.services.parameter_search_service import ParameterSearchService
from backend.strategy_research.services.promotion_service import StrategyPromotionService
from backend.strategy_research.services.regime_analysis_service import MarketRegimeResearchService
from backend.strategy_research.services.robustness_service import StrategyRobustnessService
from backend.strategy_research.services.statistical_validation_service import StatisticalValidationService
from backend.strategy_research.services.strategy_registry_service import StrategyResearchRegistryService
from backend.strategy_research.services.walk_forward_service import WalkForwardResearchService
from backend.strategy_research.validation.data_integrity import ResearchDataValidator
from backend.utils.helpers import get_current_ist_time


class StrategyResearchService:
    """Master facade for reproducible quantitative strategy research and paper trials."""

    ALL_STRATEGIES = ["trend_following", "momentum", "breakout", "pullback", "mean_reversion"]

    def __init__(
        self,
        config: Optional[StrategyResearchConfig] = None,
        repository: Optional[ResearchRepository] = None,
        backtest_service: Optional[BacktestService] = None,
        market_data_service: Optional[MarketDataService] = None,
        paper_storage: Optional[PaperTradingStorage] = None,
        report_generator: Optional[ResearchReportGenerator] = None,
    ):
        self.config = config or StrategyResearchConfig()
        self.repository = repository or ResearchRepository()
        self.registry_service = StrategyResearchRegistryService(repository=self.repository)
        self.data_validator = ResearchDataValidator(market_data_service=market_data_service)
        self.exp_service = ExperimentService(
            research_config=self.config,
            repository=self.repository,
            registry_service=self.registry_service,
            data_validator=self.data_validator,
            backtest_service=backtest_service,
        )
        self.search_service = ParameterSearchService(config=self.config, experiment_service=self.exp_service)
        self.wf_service = WalkForwardResearchService(config=self.config, experiment_service=self.exp_service)
        self.oos_service = OutOfSampleService(config=self.config, experiment_service=self.exp_service)
        self.robustness_service = StrategyRobustnessService(config=self.config, experiment_service=self.exp_service)
        self.regime_service = MarketRegimeResearchService(config=self.config, experiment_service=self.exp_service)
        self.stat_service = StatisticalValidationService(config=self.config, repository=self.repository)
        self.promotion_service = StrategyPromotionService(config=self.config, repository=self.repository)
        self.paper_trial_service = PaperTrialService(
            config=self.config,
            repository=self.repository,
            paper_storage=paper_storage,
        )
        self.report_generator = report_generator or ResearchReportGenerator()

    # ------------------------------------------------------------------
    # 1. Registry & Experiments
    # ------------------------------------------------------------------
    def register_strategy(self, strategy_id: str, notes: Optional[str] = None) -> StrategyResearchVersion:
        return self.registry_service.register_version(
            strategy_id=strategy_id,
            risk_profile=self.config.risk_profile,
            universe=self.config.universe,
            benchmark=self.config.benchmark,
            notes=notes,
        )

    def create_experiment(
        self,
        experiment_type: ExperimentType,
        strategy_id: str,
        start_date: str,
        end_date: str,
        experiment_name: Optional[str] = None,
        random_seed: Optional[int] = None,
        strategy_config: Optional[StrategyConfig] = None,
        point_in_time_records: Optional[List[Dict[str, Optional[str]]]] = None,
    ) -> ResearchExperiment:
        return self.exp_service.create_experiment(
            experiment_type=experiment_type,
            strategy_id=strategy_id,
            start_date=start_date,
            end_date=end_date,
            experiment_name=experiment_name,
            strategy_config=strategy_config,
            random_seed=random_seed,
            point_in_time_records=point_in_time_records,
        )

    # ------------------------------------------------------------------
    # 2. Baseline Strategy Evaluation
    # ------------------------------------------------------------------
    def run_baseline(
        self,
        strategy_id: str,
        start_date: str,
        end_date: str,
        strategy_config: Optional[StrategyConfig] = None,
        warmup_period: int = 200,
        export_report: bool = True,
        point_in_time_records: Optional[List[Dict[str, Optional[str]]]] = None,
    ) -> tuple[BaselineStrategyReport, ResearchExperiment]:
        exp = self.create_experiment(
            ExperimentType.BASELINE,
            strategy_id,
            start_date,
            end_date,
            strategy_config=strategy_config,
            point_in_time_records=point_in_time_records,
        )
        self.exp_service.ensure_eligible(exp)
        started_iso = get_current_ist_time().isoformat()
        run_id = f"BRUN_{uuid.uuid4().hex[:10].upper()}"
        self.repository.update_experiment_status(exp.experiment_id, ExperimentStatus.RUNNING, started_at=started_iso)

        bt_cfg = self.exp_service.build_backtest_config(
            strategy_id=exp.strategy_id,
            start_date=start_date,
            end_date=end_date,
            strategy_config=strategy_config,
            risk_profile=self.config.risk_profile,
            universe=exp.universe_id,
            benchmark=exp.benchmark_id,
            warmup_period=warmup_period,
            tag="PS07_BASELINE",
        )
        res = self.exp_service.run_isolated_backtest(bt_cfg, point_in_time_records=point_in_time_records)
        summary = self.exp_service.summarize_backtest(res)
        diags: List[str] = []
        if summary.net_pnl < 0:
            diags.append(f"NEGATIVE_EXPECTANCY: Net P&L is ₹{summary.net_pnl:,.2f} (gross ₹{summary.gross_pnl:,.2f}).")
        if summary.gross_pnl > 0 >= summary.net_pnl:
            diags.append("COST_DRAG_ERASED_GROSS_EDGE: Gross P&L was positive before transaction/slippage costs.")
        if summary.total_trades == 0:
            diags.append("ZERO_TRADES: Strategy generated zero completed trades in the period.")
        elif summary.total_trades < 20:
            diags.append(f"SMALL_SAMPLE: Only {summary.total_trades} completed trades executed.")
        if summary.maximum_drawdown_pct > 15.0:
            diags.append(f"HIGH_DRAWDOWN: Maximum drawdown reached {summary.maximum_drawdown_pct:.2f}%.")
        if not exp.is_survivorship_bias_free:
            diags.append("SURVIVORSHIP_WARNING: Historical index membership fell back to current constituents.")

        reg_rows = [
            {
                "regime": gb.group_key,
                "total_trades": gb.total_trades,
                "win_rate_pct": gb.win_rate_pct,
                "net_pnl": gb.net_pnl,
                "expectancy": gb.expectancy,
            }
            for gb in res.regime_breakdowns
        ]
        rep = BaselineStrategyReport(
            strategy_id=exp.strategy_id,
            strategy_version_id=exp.strategy_version_id,
            experiment_id=exp.experiment_id,
            run_id=run_id,
            metrics=summary,
            regime_summary=reg_rows,
            diagnostics=diags,
        )

        # Also persist Statistical Validation cleanly for downstream review
        self.stat_service.validate_trade_pnls(
            exp.experiment_id,
            run_id,
            exp.strategy_id,
            [float(t.net_pnl) for t in res.trades],
            seed=exp.random_seed,
        )

        paths = (
            self.report_generator.export_report(
                "baseline",
                exp,
                rep.model_dump(mode="json"),
                self.report_generator.render_baseline_markdown(exp, rep),
            )
            if export_report
            else {}
        )
        done_iso = get_current_ist_time().isoformat()
        self.repository.save_run(
            ResearchExperimentRun(
                run_id=run_id,
                experiment_id=exp.experiment_id,
                status=ExperimentStatus.COMPLETED,
                config_hash=exp.experiment_config_hash,
                random_seed=exp.random_seed,
                started_at=started_iso,
                completed_at=done_iso,
                summary=summary.model_dump(mode="json"),
                report_paths=paths,
            )
        )
        self.repository.update_experiment_status(exp.experiment_id, ExperimentStatus.COMPLETED, completed_at=done_iso)
        return rep, self.repository.get_experiment(exp.experiment_id) or exp

    # ------------------------------------------------------------------
    # 3. Search, Walk-Forward, OOS, Robustness, Regime, Comparison
    # ------------------------------------------------------------------
    def run_parameter_search(
        self,
        experiment_id: str,
        train_start: Optional[str] = None,
        train_end: Optional[str] = None,
        validation_start: Optional[str] = None,
        validation_end: Optional[str] = None,
        method: Optional[str] = None,
        budget: Optional[int] = None,
        custom_space: Optional[Dict[str, List[Any]]] = None,
        export_report: bool = True,
    ) -> ParameterSearchResult:
        exp = self.repository.get_experiment(experiment_id)
        if exp is None:
            raise ValueError(f"Experiment '{experiment_id}' not found.")
        res = self.search_service.run_search(
            exp,
            train_start=train_start or exp.start_date,
            train_end=train_end or exp.end_date,
            validation_start=validation_start,
            validation_end=validation_end,
            method=method,
            budget=budget,
            custom_space=custom_space,
        )
        if export_report:
            self.report_generator.export_report(
                "parameter_search",
                exp,
                res.model_dump(mode="json"),
                f"# PS-07 Parameter Search: {exp.strategy_id}\n- Method: {res.method} | Seed: {res.random_seed} | Evaluated: {res.candidates_evaluated}\n",
                csv_rows=[
                    {
                        "candidate_index": c.candidate_index,
                        "status": c.status,
                        "params_hash": c.params_hash,
                        "composite_score": c.composite_score,
                        "train_net_pnl": c.train_metrics.net_pnl if c.train_metrics else None,
                        "val_net_pnl": c.validation_metrics.net_pnl if c.validation_metrics else None,
                    }
                    for c in res.all_candidates
                ],
            )
        return res

    def run_walk_forward(
        self,
        experiment_id: str,
        train_months: Optional[int] = None,
        validation_months: Optional[int] = None,
        test_months: Optional[int] = None,
        step_months: Optional[int] = None,
        window_mode: Optional[str] = None,
        candidate_budget: int = 4,
        custom_space: Optional[Dict[str, List[Any]]] = None,
        export_report: bool = True,
    ) -> WalkForwardResult:
        exp = self.repository.get_experiment(experiment_id)
        if exp is None:
            raise ValueError(f"Experiment '{experiment_id}' not found.")
        wf = self.wf_service.run_walk_forward(
            exp,
            train_months=train_months,
            validation_months=validation_months,
            test_months=test_months,
            step_months=step_months,
            window_mode=window_mode,
            candidate_budget=candidate_budget,
            custom_space=custom_space,
        )
        if export_report:
            self.report_generator.export_report(
                "walk_forward",
                exp,
                wf.model_dump(mode="json"),
                self.report_generator.render_walk_forward_markdown(exp, wf),
            )
        return wf

    def run_out_of_sample(
        self,
        experiment_id: str,
        frozen_params: Optional[Dict[str, Any]] = None,
        export_report: bool = True,
    ) -> tuple[OutOfSampleResult, StatisticalValidationResult]:
        exp = self.repository.get_experiment(experiment_id)
        if exp is None:
            raise ValueError(f"Experiment '{experiment_id}' not found.")
        oos, pnls = self.oos_service.evaluate_oos(exp, frozen_params=frozen_params)
        stat = self.stat_service.validate_trade_pnls(
            exp.experiment_id,
            oos.run_id,
            exp.strategy_id,
            pnls,
            is_out_of_sample=True,
            seed=exp.random_seed,
        )
        if export_report:
            self.report_generator.export_report(
                "out_of_sample",
                exp,
                {"oos": oos.model_dump(mode="json"), "statistical": stat.model_dump(mode="json")},
                f"# PS-07 Out-of-Sample Report: {exp.strategy_id}\n- Period: {oos.test_start}..{oos.test_end}\n- Contaminated: {oos.is_contaminated}\n- Net P&L: ₹{oos.metrics.net_pnl:,.2f} | Trades: {oos.metrics.total_trades} | Stat Class: {stat.classification.value}\n",
            )
        return oos, stat

    def run_robustness(
        self,
        experiment_id: str,
        center_params: Optional[Dict[str, Any]] = None,
        slippage_stress_bps: Optional[List[float]] = None,
        export_report: bool = True,
    ) -> RobustnessResult:
        exp = self.repository.get_experiment(experiment_id)
        if exp is None:
            raise ValueError(f"Experiment '{experiment_id}' not found.")
        rob = self.robustness_service.evaluate_robustness(
            exp, center_params=center_params, slippage_stress_bps=slippage_stress_bps
        )
        if export_report:
            self.report_generator.export_report(
                "robustness",
                exp,
                rob.model_dump(mode="json"),
                self.report_generator.render_robustness_markdown(exp, rob),
            )
        return rob

    def run_regime_analysis(self, experiment_id: str, export_report: bool = True) -> RegimeAnalysisResult:
        exp = self.repository.get_experiment(experiment_id)
        if exp is None:
            raise ValueError(f"Experiment '{experiment_id}' not found.")
        reg = self.regime_service.analyze_regimes(exp)
        if export_report:
            self.report_generator.export_report(
                "regime_analysis",
                exp,
                reg.model_dump(mode="json"),
                f"# PS-07 Market Regime Analysis: {exp.strategy_id}\n- Dominant Regime: {reg.dominant_regime} | Fragile: {reg.regime_fragile}\n",
            )
        return reg

    def compare_strategies(
        self,
        strategies: Optional[List[str]] = None,
        start_date: str = "2025-06-01",
        end_date: str = "2026-10-31",
        warmup_period: int = 200,
    ) -> List[Dict[str, Any]]:
        targets = strategies or list(self.ALL_STRATEGIES)
        rows: List[Dict[str, Any]] = []
        last_exp: Optional[ResearchExperiment] = None

        for sid in targets:
            rep, exp = self.run_baseline(
                sid, start_date=start_date, end_date=end_date, warmup_period=warmup_period, export_report=False
            )
            last_exp = exp
            m = rep.metrics
            # Composite score: considers return, drawdown penalty & insufficient sample penalty (never return-only!)
            score = m.total_return_pct - 0.5 * m.maximum_drawdown_pct - (5.0 if m.total_trades < 10 else 0.0)
            rows.append(
                {
                    "strategy_id": sid,
                    "strategy_version_id": exp.strategy_version_id,
                    "experiment_id": exp.experiment_id,
                    "total_trades": m.total_trades,
                    "win_rate_pct": m.win_rate_pct,
                    "total_return_pct": m.total_return_pct,
                    "net_pnl": m.net_pnl,
                    "maximum_drawdown_pct": m.maximum_drawdown_pct,
                    "sharpe_ratio": m.sharpe_ratio,
                    "expectancy_inr": m.expectancy_inr,
                    "total_costs": round(m.total_transaction_costs + m.total_slippage_cost, 2),
                    "composite_score": round(score, 4),
                    "is_survivorship_bias_free": exp.is_survivorship_bias_free,
                }
            )

        rows.sort(key=lambda r: (r["composite_score"], -r["maximum_drawdown_pct"], r["strategy_id"]), reverse=True)
        if last_exp is not None:
            self.report_generator.export_report(
                "strategy_comparison",
                last_exp,
                {"comparisons": rows},
                self.report_generator.render_comparison_markdown(rows, start_date, end_date),
                csv_rows=rows,
            )
        return rows

    # ------------------------------------------------------------------
    # 4. Promotion & Paper Trials
    # ------------------------------------------------------------------
    def review_for_promotion(
        self,
        experiment_id: str,
        walk_forward: Optional[WalkForwardResult] = None,
        oos: Optional[OutOfSampleResult] = None,
        robustness: Optional[RobustnessResult] = None,
        statistical: Optional[StatisticalValidationResult] = None,
    ) -> PromotionDecision:
        exp = self.repository.get_experiment(experiment_id)
        if exp is None:
            raise ValueError(f"Experiment '{experiment_id}' not found.")
        dec = self.promotion_service.evaluate_candidate(
            exp, walk_forward=walk_forward, oos=oos, robustness=robustness, statistical=statistical
        )
        self.report_generator.export_report(
            "promotion",
            exp,
            dec.model_dump(mode="json"),
            f"# PS-07 Promotion Decision: {exp.strategy_id}\n- Status: `{dec.status.value}`\n- Reasons:\n" + "\n".join(f"  - {r}" for r in dec.reasons),
        )
        return dec

    def launch_paper_trial(
        self,
        promotion_id: str,
        execution_mode: Optional[str] = None,
        confirm_automated: bool = False,
        initial_capital: Optional[float] = None,
    ) -> PaperTrialState:
        promo = self.repository.get_promotion(promotion_id)
        if promo is None:
            raise ValueError(f"Promotion '{promotion_id}' not found.")
        return self.paper_trial_service.launch_paper_trial(
            promo,
            execution_mode=execution_mode,
            confirm_automated=confirm_automated,
            initial_capital=initial_capital,
        )

    def evaluate_paper_trial(self, trial_id: str) -> PaperTrialState:
        trials = [t for t in self.paper_trial_service.list_trials() if t.trial_id == trial_id]
        if not trials:
            raise ValueError(f"Paper trial '{trial_id}' not found.")
        return self.paper_trial_service.evaluate_trial(trials[0])

