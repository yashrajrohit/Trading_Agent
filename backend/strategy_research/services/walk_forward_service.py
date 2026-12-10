"""
Chronological Walk-Forward Validation Service for PS-07.
Enforces strict temporal isolation (Train -> Validation Selection -> Parameter Freeze -> Unseen Test),
supports both ROLLING and EXPANDING training windows, tracks test contamination,
and aggregates trade-level OOS metrics across folds rather than stitching synthetic equity curves.
"""

import uuid
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional

from backend.strategy.strategy_config import StrategyConfig
from backend.strategy_research.config import StrategyResearchConfig
from backend.strategy_research.enums import ExperimentStatus
from backend.strategy_research.optimization.search_space import (
    generate_candidates,
    validate_candidate_params,
)
from backend.strategy_research.schemas import (
    ResearchExperiment,
    ResearchExperimentRun,
    WalkForwardFoldResult,
    WalkForwardResult,
)
from backend.strategy_research.services.experiment_service import ExperimentService
from backend.strategy_research.utils.hashing import canonical_hash
from backend.utils.helpers import get_current_ist_time


class WalkForwardResearchService:
    """Executes leak-free chronological walk-forward optimization and unseen testing."""

    def __init__(
        self,
        config: Optional[StrategyResearchConfig] = None,
        experiment_service: Optional[ExperimentService] = None,
    ):
        self.config = config or StrategyResearchConfig()
        self.exp_service = experiment_service or ExperimentService(research_config=self.config)

    @staticmethod
    def build_folds(
        start_date: str,
        end_date: str,
        train_months: int,
        validation_months: int,
        test_months: int,
        step_months: int,
        window_mode: str = "EXPANDING",
    ) -> List[Dict[str, str]]:
        """Generate chronological disjoint Train / Validation / Test fold tuples."""
        start_dt = datetime.strptime(start_date, "%Y-%m-%d")
        end_dt = datetime.strptime(end_date, "%Y-%m-%d")
        folds: List[Dict[str, str]] = []

        def _add_m(dt: datetime, m: int) -> datetime:
            return dt + timedelta(days=30 * m)

        cursor = start_dt
        idx = 1
        while True:
            tr_start = start_dt if window_mode == "EXPANDING" else cursor
            tr_end = _add_m(cursor, train_months) - timedelta(days=1)
            val_start = tr_end + timedelta(days=1)
            val_end = _add_m(val_start, validation_months) - timedelta(days=1)
            te_start = val_end + timedelta(days=1)
            te_end = _add_m(te_start, test_months) - timedelta(days=1)
            if te_end > end_dt:
                break
            folds.append(
                {
                    "fold_index": idx,
                    "train_start": tr_start.strftime("%Y-%m-%d"),
                    "train_end": tr_end.strftime("%Y-%m-%d"),
                    "validation_start": val_start.strftime("%Y-%m-%d"),
                    "validation_end": val_end.strftime("%Y-%m-%d"),
                    "test_start": te_start.strftime("%Y-%m-%d"),
                    "test_end": te_end.strftime("%Y-%m-%d"),
                }
            )
            idx += 1
            cursor = _add_m(cursor, step_months)
        return folds

    def run_walk_forward(
        self,
        exp: ResearchExperiment,
        train_months: Optional[int] = None,
        validation_months: Optional[int] = None,
        test_months: Optional[int] = None,
        step_months: Optional[int] = None,
        window_mode: Optional[str] = None,
        candidate_budget: int = 4,
        custom_space: Optional[Dict[str, List[Any]]] = None,
        base_strategy_config: Optional[StrategyConfig] = None,
        point_in_time_records: Optional[List[Dict[str, Optional[str]]]] = None,
    ) -> WalkForwardResult:
        self.exp_service.ensure_eligible(exp)
        started_iso = get_current_ist_time().isoformat()
        run_id = f"WFRUN_{uuid.uuid4().hex[:10].upper()}"
        wf_cfg = self.config.walk_forward
        mode = window_mode or wf_cfg.window_mode

        raw_folds = self.build_folds(
            start_date=exp.start_date,
            end_date=exp.end_date,
            train_months=train_months or wf_cfg.training_months,
            validation_months=validation_months or wf_cfg.validation_months,
            test_months=test_months or wf_cfg.test_months,
            step_months=step_months or wf_cfg.step_months,
            window_mode=mode,
        )

        self.exp_service.repository.update_experiment_status(
            exp.experiment_id, ExperimentStatus.RUNNING, started_at=started_iso
        )

        if not raw_folds:
            done_iso = get_current_ist_time().isoformat()
            msg = f"Insufficient span {exp.start_date}..{exp.end_date} for any complete walk-forward fold."
            self.exp_service.repository.update_experiment_status(
                exp.experiment_id, ExperimentStatus.FAILED, completed_at=done_iso, failure_reason=msg
            )
            raise ValueError(msg)

        prior_wf_cnt = self.exp_service.repository.count_runs_for_window(
            exp.strategy_id, exp.start_date, exp.end_date, exp.experiment_type.value
        )
        contaminated = prior_wf_cnt > 1

        candidates = generate_candidates(
            strategy_id=exp.strategy_id,
            method="random",
            budget=max(1, min(candidate_budget, self.config.search.max_budget)),
            seed=exp.random_seed,
            custom_space=custom_space,
        )

        fold_results: List[WalkForwardFoldResult] = []
        all_test_pnls: List[float] = []
        selected_hashes: List[str] = []

        for fspec in raw_folds:
            idx = int(fspec["fold_index"])
            notes: List[str] = []
            if contaminated:
                notes.append("Dataset previously evaluated in walk-forward; mark potential selection feedback.")

            best_score = -1e12
            best_params: Dict[str, Any] = {}
            best_cfg: Optional[StrategyConfig] = None
            best_tr_m = None
            best_val_m = None

            # Search & select strictly BEFORE test_start (no test data touched!)
            for params in candidates:
                ok, _, s_cfg = validate_candidate_params(exp.strategy_id, params, base_config=base_strategy_config)
                if not ok or s_cfg is None:
                    continue
                tr_bt = self.exp_service.build_backtest_config(
                    exp.strategy_id, fspec["train_start"], fspec["train_end"],
                    strategy_config=s_cfg, risk_profile=self.config.risk_profile,
                    universe=exp.universe_id, benchmark=exp.benchmark_id,
                    warmup_period=200, tag=f"WF{idx}_TR",
                )
                tr_res = self.exp_service.run_isolated_backtest(tr_bt, point_in_time_records=point_in_time_records)
                tr_m = self.exp_service.summarize_backtest(tr_res)

                val_bt = self.exp_service.build_backtest_config(
                    exp.strategy_id, fspec["validation_start"], fspec["validation_end"],
                    strategy_config=s_cfg, risk_profile=self.config.risk_profile,
                    universe=exp.universe_id, benchmark=exp.benchmark_id,
                    warmup_period=200, tag=f"WF{idx}_VAL",
                )
                val_res = self.exp_service.run_isolated_backtest(val_bt, point_in_time_records=point_in_time_records)
                val_m = self.exp_service.summarize_backtest(val_res)

                score = val_m.total_return_pct - 0.5 * val_m.maximum_drawdown_pct
                if val_m.total_trades < wf_cfg.minimum_fold_trades:
                    score -= 5.0
                if score > best_score:
                    best_score = score
                    best_params = dict(params)
                    best_cfg = s_cfg
                    best_tr_m = tr_m
                    best_val_m = val_m

            if best_cfg is None:
                fold_results.append(
                    WalkForwardFoldResult(
                        fold_index=idx,
                        status="FAILED",
                        notes=["No valid candidate succeeded during train/validation."],
                        test_contaminated=contaminated,
                        **{k: fspec[k] for k in ("train_start", "train_end", "validation_start", "validation_end", "test_start", "test_end")},
                    )
                )
                continue

            # Freeze selected parameters & evaluate ONCE on unseen Test window
            sel_hash = best_cfg.compute_hash()
            selected_hashes.append(sel_hash)
            te_bt = self.exp_service.build_backtest_config(
                exp.strategy_id, fspec["test_start"], fspec["test_end"],
                strategy_config=best_cfg, risk_profile=self.config.risk_profile,
                universe=exp.universe_id, benchmark=exp.benchmark_id,
                warmup_period=200, tag=f"WF{idx}_TEST",
            )
            te_res = self.exp_service.run_isolated_backtest(te_bt, point_in_time_records=point_in_time_records)
            te_m = self.exp_service.summarize_backtest(te_res)
            trade_pnls = [float(t.net_pnl) for t in te_res.trades]
            all_test_pnls.extend(trade_pnls)

            fold_results.append(
                WalkForwardFoldResult(
                    fold_index=idx,
                    train_start=fspec["train_start"],
                    train_end=fspec["train_end"],
                    validation_start=fspec["validation_start"],
                    validation_end=fspec["validation_end"],
                    test_start=fspec["test_start"],
                    test_end=fspec["test_end"],
                    selected_params=best_params,
                    selected_config_hash=sel_hash,
                    train_metrics=best_tr_m,
                    validation_metrics=best_val_m,
                    test_metrics=te_m,
                    test_trade_pnls=trade_pnls,
                    test_contaminated=contaminated,
                    status="COMPLETED",
                    notes=notes,
                )
            )

        completed = [f for f in fold_results if f.status == "COMPLETED" and f.test_metrics is not None]
        agg_trades = sum(f.test_metrics.total_trades for f in completed)
        agg_pnl = round(sum(f.test_metrics.net_pnl for f in completed), 2)
        wins = sum(1 for p in all_test_pnls if p > 0)
        prof_folds = sum(1 for f in completed if f.test_metrics.net_pnl > 0)
        distinct_cnt = len(set(selected_hashes))
        stab = (
            round(max(0.0, 1.0 - (max(0, distinct_cnt - 1) / max(1, len(completed) - 1))), 3)
            if len(completed) > 1
            else (1.0 if completed else None)
        )

        wf_res = WalkForwardResult(
            experiment_id=exp.experiment_id,
            run_id=run_id,
            strategy_id=exp.strategy_id,
            window_mode=mode,
            folds_count=len(raw_folds),
            completed_folds_count=len(completed),
            folds=fold_results,
            aggregate_test_trades=agg_trades,
            aggregate_test_net_pnl=agg_pnl,
            aggregate_test_expectancy_inr=round(sum(all_test_pnls) / len(all_test_pnls), 2) if all_test_pnls else None,
            aggregate_test_win_rate_pct=round((wins / len(all_test_pnls)) * 100.0, 2) if all_test_pnls else None,
            profitable_folds_count=prof_folds,
            fold_consistency_pct=round((prof_folds / len(completed)) * 100.0, 2) if completed else None,
            worst_fold_drawdown_pct=max((f.test_metrics.maximum_drawdown_pct for f in completed), default=None),
            parameter_stability_score=stab,
            distinct_selected_param_sets=distinct_cnt,
            limitations=[
                "Independent folds aggregate trade-level outcomes rather than concatenating separate reset capital curves.",
                "Universe survivorship bias flag matches data manifest.",
            ],
        )

        done_iso = get_current_ist_time().isoformat()
        self.exp_service.repository.save_walk_forward_folds(exp.experiment_id, run_id, fold_results)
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
                    "folds_completed": len(completed),
                    "aggregate_test_trades": agg_trades,
                    "aggregate_test_net_pnl": agg_pnl,
                    "fold_consistency_pct": wf_res.fold_consistency_pct,
                },
            )
        )
        self.exp_service.repository.update_experiment_status(
            exp.experiment_id, ExperimentStatus.COMPLETED, completed_at=done_iso
        )
        return wf_res

