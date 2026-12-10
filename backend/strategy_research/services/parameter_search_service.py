"""
Bounded Parameter Search Engine (Grid & Seeded Random Search) for PS-07.
Evaluates candidates on Training + Validation windows (NEVER Test windows),
scores candidates using risk-adjusted expectancy + drawdown + sample penalties,
and persists EVERY evaluated and rejected/failed candidate for auditability.
"""

import uuid
from typing import Any, Dict, List, Optional

from backend.strategy.strategy_config import StrategyConfig
from backend.strategy_research.config import StrategyResearchConfig
from backend.strategy_research.enums import ExperimentStatus
from backend.strategy_research.optimization.search_space import (
    generate_candidates,
    validate_candidate_params,
)
from backend.strategy_research.schemas import (
    CandidateEvaluation,
    CompactPerformanceSummary,
    ParameterSearchResult,
    ResearchExperiment,
    ResearchExperimentRun,
)
from backend.strategy_research.services.experiment_service import ExperimentService
from backend.strategy_research.utils.hashing import canonical_hash
from backend.utils.helpers import get_current_ist_time


class ParameterSearchService:
    """Deterministic grid and random search strictly separated from test windows."""

    def __init__(
        self,
        config: Optional[StrategyResearchConfig] = None,
        experiment_service: Optional[ExperimentService] = None,
    ):
        self.config = config or StrategyResearchConfig()
        self.exp_service = experiment_service or ExperimentService(research_config=self.config)

    def _score_candidate(
        self,
        train_m: CompactPerformanceSummary,
        val_m: Optional[CompactPerformanceSummary],
    ) -> float:
        """
        Risk-adjusted objective considering validation (or train) return, expectancy,
        drawdown penalty, and insufficient trade penalty.
        """
        target = val_m if val_m is not None else train_m
        ret = target.total_return_pct
        dd_pen = self.config.search.drawdown_penalty_weight * target.maximum_drawdown_pct
        min_tr = self.config.search.min_trades_for_selection
        sample_pen = -5.0 if target.total_trades < min_tr else 0.0
        # Penalize wide train-to-val degradation if validation exists
        overfit_pen = 0.0
        if val_m is not None and train_m.total_return_pct > val_m.total_return_pct:
            overfit_pen = 0.25 * (train_m.total_return_pct - val_m.total_return_pct)
        return round(ret - dd_pen + sample_pen - overfit_pen, 4)

    def run_search(
        self,
        exp: ResearchExperiment,
        train_start: str,
        train_end: str,
        validation_start: Optional[str] = None,
        validation_end: Optional[str] = None,
        method: Optional[str] = None,
        budget: Optional[int] = None,
        custom_space: Optional[Dict[str, List[Any]]] = None,
        base_strategy_config: Optional[StrategyConfig] = None,
        point_in_time_records: Optional[List[Dict[str, Optional[str]]]] = None,
    ) -> ParameterSearchResult:
        self.exp_service.ensure_eligible(exp)
        started_iso = get_current_ist_time().isoformat()
        run_id = f"RRUN_{uuid.uuid4().hex[:10].upper()}"
        search_method = method or self.config.search.default_method
        max_b = min(
            budget or self.config.search.max_budget,
            self.config.experiments.max_candidates,
        )

        self.exp_service.repository.update_experiment_status(
            exp.experiment_id, ExperimentStatus.RUNNING, started_at=started_iso
        )

        raw_candidates = generate_candidates(
            strategy_id=exp.strategy_id,
            method=search_method,
            budget=max_b,
            seed=exp.random_seed,
            custom_space=custom_space,
        )

        evaluations: List[CandidateEvaluation] = []
        valid_evals: List[CandidateEvaluation] = []

        for idx, params in enumerate(raw_candidates, start=1):
            p_hash = canonical_hash(params)
            ok, err_msg, s_cfg = validate_candidate_params(exp.strategy_id, params, base_config=base_strategy_config)
            if not ok or s_cfg is None:
                evaluations.append(
                    CandidateEvaluation(
                        candidate_index=idx,
                        params=params,
                        params_hash=p_hash,
                        status="REJECTED_INVALID",
                        rejection_or_error=err_msg,
                    )
                )
                continue

            try:
                tr_bt_cfg = self.exp_service.build_backtest_config(
                    strategy_id=exp.strategy_id,
                    start_date=train_start,
                    end_date=train_end,
                    strategy_config=s_cfg,
                    risk_profile=self.config.risk_profile,
                    universe=exp.universe_id,
                    benchmark=exp.benchmark_id,
                    tag="PS07_TRAIN",
                )
                tr_res = self.exp_service.run_isolated_backtest(
                    tr_bt_cfg, point_in_time_records=point_in_time_records
                )
                tr_sum = self.exp_service.summarize_backtest(tr_res)

                val_sum: Optional[CompactPerformanceSummary] = None
                if validation_start and validation_end:
                    val_bt_cfg = self.exp_service.build_backtest_config(
                        strategy_id=exp.strategy_id,
                        start_date=validation_start,
                        end_date=validation_end,
                        strategy_config=s_cfg,
                        risk_profile=self.config.risk_profile,
                        universe=exp.universe_id,
                        benchmark=exp.benchmark_id,
                        tag="PS07_VAL",
                    )
                    val_res = self.exp_service.run_isolated_backtest(
                        val_bt_cfg, point_in_time_records=point_in_time_records
                    )
                    val_sum = self.exp_service.summarize_backtest(val_res)

                score = self._score_candidate(tr_sum, val_sum)
                ev = CandidateEvaluation(
                    candidate_index=idx,
                    params=params,
                    params_hash=p_hash,
                    status="EVALUATED",
                    composite_score=score,
                    train_metrics=tr_sum,
                    validation_metrics=val_sum,
                )
                evaluations.append(ev)
                valid_evals.append(ev)
            except Exception as exc:
                evaluations.append(
                    CandidateEvaluation(
                        candidate_index=idx,
                        params=params,
                        params_hash=p_hash,
                        status="FAILED",
                        rejection_or_error=str(exc),
                    )
                )

        # Deterministic selection tie-breaking: highest composite_score, lowest params_hash
        selected = (
            max(valid_evals, key=lambda c: (float(c.composite_score or -1e9), c.params_hash))
            if valid_evals
            else None
        )
        warnings: List[str] = []
        if len(raw_candidates) > 10:
            warnings.append(
                f"Multiple testing notice: {len(raw_candidates)} candidates tested; selection bias inflates in-sample scores."
            )
        if not valid_evals:
            warnings.append("Zero valid candidate evaluations succeeded.")

        self.exp_service.repository.save_candidates_batch(exp.experiment_id, run_id, evaluations)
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
                    "evaluated": len(valid_evals),
                    "rejected_or_failed": len(evaluations) - len(valid_evals),
                    "selected_params": selected.params if selected else None,
                    "selected_score": selected.composite_score if selected else None,
                },
            )
        )
        self.exp_service.repository.update_experiment_status(
            exp.experiment_id, ExperimentStatus.COMPLETED, completed_at=done_iso
        )

        return ParameterSearchResult(
            experiment_id=exp.experiment_id,
            run_id=run_id,
            strategy_id=exp.strategy_id,
            method=search_method,
            random_seed=exp.random_seed,
            budget=max_b,
            candidates_evaluated=len(valid_evals),
            candidates_rejected_or_failed=len(evaluations) - len(valid_evals),
            selected_candidate=selected,
            all_candidates=evaluations,
            warnings=warnings,
        )

