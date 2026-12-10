"""
Strict Frozen Out-of-Sample Evaluation Service for PS-07.
Evaluates an immutable frozen strategy configuration on an untouched final test window
and detects repeated usage / contamination of the same test period.
"""

import uuid
from typing import Any, Dict, List, Optional

from backend.strategy.strategy_config import StrategyConfig
from backend.strategy_research.config import StrategyResearchConfig
from backend.strategy_research.enums import ExperimentStatus
from backend.strategy_research.optimization.search_space import validate_candidate_params
from backend.strategy_research.schemas import (
    OutOfSampleResult,
    ResearchExperiment,
    ResearchExperimentRun,
)
from backend.strategy_research.services.experiment_service import ExperimentService
from backend.utils.helpers import get_current_ist_time


class OutOfSampleService:
    """Evaluates frozen strategy parameters on unseen test windows with contamination audit."""

    def __init__(
        self,
        config: Optional[StrategyResearchConfig] = None,
        experiment_service: Optional[ExperimentService] = None,
    ):
        self.config = config or StrategyResearchConfig()
        self.exp_service = experiment_service or ExperimentService(research_config=self.config)

    def evaluate_oos(
        self,
        exp: ResearchExperiment,
        frozen_params: Optional[Dict[str, Any]] = None,
        base_strategy_config: Optional[StrategyConfig] = None,
        point_in_time_records: Optional[List[Dict[str, Optional[str]]]] = None,
    ) -> tuple[OutOfSampleResult, List[float]]:
        self.exp_service.ensure_eligible(exp)
        started_iso = get_current_ist_time().isoformat()
        run_id = f"OOSRUN_{uuid.uuid4().hex[:10].upper()}"
        self.exp_service.repository.update_experiment_status(
            exp.experiment_id, ExperimentStatus.RUNNING, started_at=started_iso
        )

        params = dict(frozen_params or {})
        ok, err, s_cfg = validate_candidate_params(exp.strategy_id, params, base_config=base_strategy_config)
        if not ok or s_cfg is None:
            done_iso = get_current_ist_time().isoformat()
            self.exp_service.repository.update_experiment_status(
                exp.experiment_id, ExperimentStatus.FAILED, completed_at=done_iso, failure_reason=err
            )
            raise ValueError(f"Invalid frozen parameters for OOS evaluation: {err}")

        prior_cnt = self.exp_service.repository.count_runs_for_window(
            exp.strategy_id, exp.start_date, exp.end_date, exp.experiment_type.value
        )
        prior_runs_this_exp = len(self.exp_service.repository.load_runs(exp.experiment_id))
        eval_cnt = prior_cnt + prior_runs_this_exp
        contaminated = eval_cnt > 1

        warnings: List[str] = []
        if contaminated:
            warnings.append(
                f"TEST_CONTAMINATION_WARNING: Test window {exp.start_date}..{exp.end_date} for "
                f"'{exp.strategy_id}' has been evaluated {eval_cnt} times; it is no longer pristine unseen data."
            )

        bt_cfg = self.exp_service.build_backtest_config(
            strategy_id=exp.strategy_id,
            start_date=exp.start_date,
            end_date=exp.end_date,
            strategy_config=s_cfg,
            risk_profile=self.config.risk_profile,
            universe=exp.universe_id,
            benchmark=exp.benchmark_id,
            warmup_period=200,
            tag="PS07_OOS",
        )
        res = self.exp_service.run_isolated_backtest(bt_cfg, point_in_time_records=point_in_time_records)
        summary = self.exp_service.summarize_backtest(res)
        trade_pnls = [float(t.net_pnl) for t in res.trades]
        if summary.sample_warning:
            warnings.append(summary.sample_warning)

        out = OutOfSampleResult(
            experiment_id=exp.experiment_id,
            run_id=run_id,
            strategy_id=exp.strategy_id,
            strategy_version_id=exp.strategy_version_id,
            frozen_params=params,
            test_start=exp.start_date,
            test_end=exp.end_date,
            evaluation_count_on_test_period=eval_cnt,
            is_contaminated=contaminated,
            metrics=summary,
            warnings=warnings,
        )

        done_iso = get_current_ist_time().isoformat()
        self.exp_service.repository.save_run(
            ResearchExperimentRun(
                run_id=run_id,
                experiment_id=exp.experiment_id,
                status=ExperimentStatus.COMPLETED,
                config_hash=exp.experiment_config_hash,
                random_seed=exp.random_seed,
                started_at=started_iso,
                completed_at=done_iso,
                summary={
                    "net_pnl": summary.net_pnl,
                    "total_trades": summary.total_trades,
                    "is_contaminated": contaminated,
                },
            )
        )
        self.exp_service.repository.update_experiment_status(
            exp.experiment_id, ExperimentStatus.COMPLETED, completed_at=done_iso
        )
        return out, trade_pnls

