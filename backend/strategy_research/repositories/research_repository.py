"""
Transactional SQLite Persistence Repository for PS-07 Strategy Research Engine.
Manages ONLY PS-07 tables (`research_*`). Never alters PS-02/03/04/05/06 ledgers or backtests.
Enforces strategy version immutability and run history preservation.
"""

import json
from typing import List, Optional, Tuple

from backend.database.connection import get_db_session
from backend.database.models import (
    PaperTrialRecord,
    ResearchCandidateRecord,
    ResearchExperimentRecord,
    ResearchExperimentRunRecord,
    RobustnessResultRecord,
    StatisticalValidationRecord,
    StrategyPromotionRecord,
    StrategyResearchVersionRecord,
    WalkForwardFoldRecord,
)
from backend.strategy_research.enums import ExperimentStatus, PromotionStatus
from backend.strategy_research.schemas import (
    CandidateEvaluation,
    PaperTrialState,
    PromotionDecision,
    ResearchExperiment,
    ResearchExperimentRun,
    RobustnessResult,
    StatisticalValidationResult,
    StrategyResearchVersion,
    WalkForwardFoldResult,
)


class ResearchRepository:
    """SQLite persistence layer for immutable strategy research artifacts."""

    # ------------------------------------------------------------------
    # Strategy Research Versions (Immutable)
    # ------------------------------------------------------------------
    def save_strategy_version(self, ver: StrategyResearchVersion) -> Tuple[StrategyResearchVersion, bool]:
        with get_db_session() as db:
            existing = (
                db.query(StrategyResearchVersionRecord)
                .filter(
                    StrategyResearchVersionRecord.strategy_id == ver.strategy_id,
                    StrategyResearchVersionRecord.implementation_version == ver.implementation_version,
                    StrategyResearchVersionRecord.config_hash == ver.config_hash,
                )
                .first()
            )
            if existing is not None:
                return self._row_to_strategy_version(existing), False

            db.add(
                StrategyResearchVersionRecord(
                    version_id=ver.version_id,
                    strategy_id=ver.strategy_id,
                    strategy_name=ver.strategy_name,
                    implementation_version=ver.implementation_version,
                    config_version=ver.config_version,
                    config_hash=ver.config_hash,
                    code_version=ver.code_version,
                    indicator_config_hash=ver.indicator_config_hash,
                    risk_config_hash=ver.risk_config_hash,
                    execution_config_hash=ver.execution_config_hash,
                    universe=ver.universe,
                    benchmark=ver.benchmark,
                    config_json=json.dumps(ver.full_config, sort_keys=True, default=str),
                    parameters_json=json.dumps(ver.parameters, sort_keys=True, default=str),
                    notes=ver.notes,
                    created_at=ver.created_at,
                )
            )
            db.flush()
            return ver, True

    @staticmethod
    def _row_to_strategy_version(r: StrategyResearchVersionRecord) -> StrategyResearchVersion:
        full_cfg = json.loads(r.config_json) if r.config_json else {}
        return StrategyResearchVersion(
            version_id=r.version_id,
            strategy_id=r.strategy_id,
            strategy_name=r.strategy_name,
            implementation_version=r.implementation_version,
            config_version=r.config_version,
            config_hash=r.config_hash,
            code_version=r.code_version,
            indicator_config_hash=r.indicator_config_hash,
            risk_config_hash=r.risk_config_hash,
            execution_config_hash=r.execution_config_hash,
            universe=r.universe,
            benchmark=r.benchmark,
            parameters=json.loads(r.parameters_json) if r.parameters_json else {},
            required_indicators=full_cfg.get("required_indicators", []),
            supported_regimes=full_cfg.get("supported_regimes", []),
            full_config=full_cfg,
            notes=r.notes,
            created_at=r.created_at,
        )

    def get_strategy_version(self, version_id: str) -> Optional[StrategyResearchVersion]:
        with get_db_session() as db:
            row = db.query(StrategyResearchVersionRecord).filter_by(version_id=version_id).first()
            return self._row_to_strategy_version(row) if row else None

    def list_strategy_versions(self, strategy_id: Optional[str] = None) -> List[StrategyResearchVersion]:
        with get_db_session() as db:
            q = db.query(StrategyResearchVersionRecord)
            if strategy_id:
                q = q.filter(StrategyResearchVersionRecord.strategy_id == strategy_id)
            rows = q.order_by(StrategyResearchVersionRecord.created_at.desc(), StrategyResearchVersionRecord.id.desc()).all()
            return [self._row_to_strategy_version(r) for r in rows]

    # ------------------------------------------------------------------
    # Experiments & Runs (Preserve Existing Runs)
    # ------------------------------------------------------------------
    def save_experiment(self, exp: ResearchExperiment) -> Tuple[ResearchExperiment, bool]:
        with get_db_session() as db:
            existing = db.query(ResearchExperimentRecord).filter_by(experiment_id=exp.experiment_id).first()
            if existing is not None:
                return self._row_to_experiment(existing), False

            db.add(
                ResearchExperimentRecord(
                    experiment_id=exp.experiment_id,
                    experiment_name=exp.experiment_name,
                    experiment_type=exp.experiment_type.value,
                    strategy_id=exp.strategy_id,
                    strategy_version_id=exp.strategy_version_id,
                    strategy_config_hash=exp.strategy_config_hash,
                    universe_id=exp.universe_id,
                    universe_definition_hash=exp.universe_definition_hash,
                    benchmark_id=exp.benchmark_id,
                    start_date=exp.start_date,
                    end_date=exp.end_date,
                    training_window=exp.training_window,
                    validation_window=exp.validation_window,
                    test_window=exp.test_window,
                    execution_config_hash=exp.execution_config_hash,
                    risk_config_hash=exp.risk_config_hash,
                    data_version=exp.data_version,
                    data_manifest_hash=exp.data_manifest_hash,
                    random_seed=exp.random_seed,
                    experiment_config_hash=exp.experiment_config_hash,
                    eligibility_status=exp.eligibility_status.value,
                    is_survivorship_bias_free=exp.is_survivorship_bias_free,
                    experiment_status=exp.experiment_status.value,
                    failure_reason=exp.failure_reason,
                    config_json=json.dumps(exp.config_payload, sort_keys=True, default=str),
                    eligibility_json=exp.eligibility.model_dump_json(),
                    manifest_json=exp.manifest.model_dump_json(),
                    created_at=exp.created_at,
                    started_at=exp.started_at,
                    completed_at=exp.completed_at,
                )
            )
            db.flush()
            return exp, True

    def update_experiment_status(
        self,
        experiment_id: str,
        status: ExperimentStatus,
        started_at: Optional[str] = None,
        completed_at: Optional[str] = None,
        failure_reason: Optional[str] = None,
    ) -> None:
        with get_db_session() as db:
            row = db.query(ResearchExperimentRecord).filter_by(experiment_id=experiment_id).first()
            if row is None:
                return
            row.experiment_status = status.value
            if started_at:
                row.started_at = started_at
            if completed_at:
                row.completed_at = completed_at
            if failure_reason is not None:
                row.failure_reason = failure_reason
            db.flush()

    @staticmethod
    def _row_to_experiment(r: ResearchExperimentRecord) -> ResearchExperiment:
        from backend.strategy_research.schemas import ResearchDataEligibilityReport, ResearchDataManifest
        from backend.strategy_research.enums import DataEligibilityStatus, ExperimentType

        return ResearchExperiment(
            experiment_id=r.experiment_id,
            experiment_name=r.experiment_name,
            experiment_type=ExperimentType(r.experiment_type),
            strategy_id=r.strategy_id,
            strategy_version_id=r.strategy_version_id,
            strategy_config_hash=r.strategy_config_hash,
            universe_id=r.universe_id,
            universe_definition_hash=r.universe_definition_hash,
            benchmark_id=r.benchmark_id,
            start_date=r.start_date,
            end_date=r.end_date,
            training_window=r.training_window,
            validation_window=r.validation_window,
            test_window=r.test_window,
            execution_config_hash=r.execution_config_hash,
            risk_config_hash=r.risk_config_hash,
            data_version=r.data_version,
            data_manifest_hash=r.data_manifest_hash,
            random_seed=r.random_seed,
            experiment_config_hash=r.experiment_config_hash,
            eligibility_status=DataEligibilityStatus(r.eligibility_status),
            is_survivorship_bias_free=r.is_survivorship_bias_free,
            experiment_status=ExperimentStatus(r.experiment_status),
            failure_reason=r.failure_reason,
            manifest=ResearchDataManifest.model_validate_json(r.manifest_json),
            eligibility=ResearchDataEligibilityReport.model_validate_json(r.eligibility_json),
            config_payload=json.loads(r.config_json) if r.config_json else {},
            created_at=r.created_at,
            started_at=r.started_at,
            completed_at=r.completed_at,
        )

    def get_experiment(self, experiment_id: str) -> Optional[ResearchExperiment]:
        with get_db_session() as db:
            row = db.query(ResearchExperimentRecord).filter_by(experiment_id=experiment_id).first()
            return self._row_to_experiment(row) if row else None

    def list_experiments(self, strategy_id: Optional[str] = None, limit: int = 100) -> List[ResearchExperiment]:
        with get_db_session() as db:
            q = db.query(ResearchExperimentRecord)
            if strategy_id:
                q = q.filter(ResearchExperimentRecord.strategy_id == strategy_id)
            rows = q.order_by(ResearchExperimentRecord.id.desc()).limit(limit).all()
            return [self._row_to_experiment(r) for r in rows]

    def count_runs_for_window(self, strategy_id: str, start_date: str, end_date: str, experiment_type: str) -> int:
        """Detect prior evaluations on the same period to track test-period contamination."""
        with get_db_session() as db:
            return (
                db.query(ResearchExperimentRecord)
                .filter(
                    ResearchExperimentRecord.strategy_id == strategy_id,
                    ResearchExperimentRecord.experiment_type == experiment_type,
                    ResearchExperimentRecord.start_date == start_date,
                    ResearchExperimentRecord.end_date == end_date,
                )
                .count()
            )

    def save_run(self, run: ResearchExperimentRun) -> int:
        with get_db_session() as db:
            existing_cnt = (
                db.query(ResearchExperimentRunRecord)
                .filter(ResearchExperimentRunRecord.experiment_id == run.experiment_id)
                .count()
            )
            run_num = existing_cnt + 1
            db.add(
                ResearchExperimentRunRecord(
                    run_id=run.run_id,
                    experiment_id=run.experiment_id,
                    run_number=run_num,
                    status=run.status.value,
                    config_hash=run.config_hash,
                    random_seed=run.random_seed,
                    started_at=run.started_at,
                    completed_at=run.completed_at,
                    summary_json=json.dumps(run.summary, sort_keys=True, default=str),
                    report_paths_json=json.dumps(run.report_paths, sort_keys=True, default=str),
                    error_message=run.error_message,
                )
            )
            db.flush()
            return run_num

    def load_runs(self, experiment_id: str) -> List[ResearchExperimentRun]:
        with get_db_session() as db:
            rows = (
                db.query(ResearchExperimentRunRecord)
                .filter(ResearchExperimentRunRecord.experiment_id == experiment_id)
                .order_by(ResearchExperimentRunRecord.run_number.asc())
                .all()
            )
            return [
                ResearchExperimentRun(
                    run_id=r.run_id,
                    experiment_id=r.experiment_id,
                    run_number=r.run_number,
                    status=ExperimentStatus(r.status),
                    config_hash=r.config_hash,
                    random_seed=r.random_seed,
                    started_at=r.started_at,
                    completed_at=r.completed_at,
                    summary=json.loads(r.summary_json) if r.summary_json else {},
                    report_paths=json.loads(r.report_paths_json) if r.report_paths_json else {},
                    error_message=r.error_message,
                )
                for r in rows
            ]

    # ------------------------------------------------------------------
    # Candidates, Folds, Robustness, Stats, Promotions, Paper Trials
    # ------------------------------------------------------------------
    def save_candidates_batch(self, experiment_id: str, run_id: str, candidates: List[CandidateEvaluation]) -> None:
        if not candidates:
            return
        with get_db_session() as db:
            for c in candidates:
                db.add(
                    ResearchCandidateRecord(
                        candidate_record_id=f"CAND_{run_id}_{c.candidate_index:04d}",
                        experiment_id=experiment_id,
                        run_id=run_id,
                        candidate_index=c.candidate_index,
                        params_hash=c.params_hash,
                        candidate_status=c.status,
                        composite_score=c.composite_score,
                        params_json=json.dumps(c.params, sort_keys=True, default=str),
                        metrics_json=c.model_dump_json(),
                    )
                )
            db.flush()

    def load_candidates(self, experiment_id: str, run_id: Optional[str] = None) -> List[CandidateEvaluation]:
        with get_db_session() as db:
            q = db.query(ResearchCandidateRecord).filter(ResearchCandidateRecord.experiment_id == experiment_id)
            if run_id:
                q = q.filter(ResearchCandidateRecord.run_id == run_id)
            rows = q.order_by(ResearchCandidateRecord.candidate_index.asc()).all()
            return [CandidateEvaluation.model_validate_json(r.metrics_json) for r in rows]

    def save_walk_forward_folds(self, experiment_id: str, run_id: str, folds: List[WalkForwardFoldResult]) -> None:
        if not folds:
            return
        with get_db_session() as db:
            for f in folds:
                db.add(
                    WalkForwardFoldRecord(
                        fold_record_id=f"WFF_{run_id}_{f.fold_index:03d}",
                        experiment_id=experiment_id,
                        run_id=run_id,
                        fold_index=f.fold_index,
                        train_start=f.train_start,
                        train_end=f.train_end,
                        validation_start=f.validation_start,
                        validation_end=f.validation_end,
                        test_start=f.test_start,
                        test_end=f.test_end,
                        selected_config_hash=f.selected_config_hash,
                        test_contaminated=f.test_contaminated,
                        status=f.status,
                        fold_json=f.model_dump_json(),
                    )
                )
            db.flush()

    def save_robustness_result(self, res: RobustnessResult, created_at: str) -> None:
        with get_db_session() as db:
            db.add(
                RobustnessResultRecord(
                    robustness_id=res.robustness_id,
                    experiment_id=res.experiment_id,
                    run_id=res.run_id,
                    classification=res.classification.value,
                    created_at=created_at,
                    result_json=res.model_dump_json(),
                )
            )
            db.flush()

    def save_statistical_validation(self, val: StatisticalValidationResult, created_at: str) -> None:
        with get_db_session() as db:
            db.add(
                StatisticalValidationRecord(
                    validation_id=val.validation_id,
                    experiment_id=val.experiment_id,
                    run_id=val.run_id,
                    classification=val.classification.value,
                    bootstrap_seed=val.bootstrap_seed,
                    bootstrap_samples=val.bootstrap_samples,
                    created_at=created_at,
                    result_json=val.model_dump_json(),
                )
            )
            db.flush()

    def save_promotion(self, dec: PromotionDecision) -> None:
        with get_db_session() as db:
            db.add(
                StrategyPromotionRecord(
                    promotion_id=dec.promotion_id,
                    experiment_id=dec.experiment_id,
                    strategy_version_id=dec.strategy_version_id,
                    status=dec.status.value,
                    config_hash=dec.config_hash,
                    manual_review_approved=dec.manual_review_approved,
                    reviewer=dec.reviewer,
                    reviewed_at=dec.reviewed_at,
                    created_at=dec.created_at,
                    decision_json=dec.model_dump_json(),
                )
            )
            db.flush()

    def get_promotion(self, promotion_id: str) -> Optional[PromotionDecision]:
        with get_db_session() as db:
            row = db.query(StrategyPromotionRecord).filter_by(promotion_id=promotion_id).first()
            return PromotionDecision.model_validate_json(row.decision_json) if row else None

    def update_promotion_review(
        self,
        promotion_id: str,
        approved: bool,
        reviewer: str,
        reviewed_at: str,
        new_status: PromotionStatus,
    ) -> Optional[PromotionDecision]:
        with get_db_session() as db:
            row = db.query(StrategyPromotionRecord).filter_by(promotion_id=promotion_id).first()
            if row is None:
                return None
            dec = PromotionDecision.model_validate_json(row.decision_json)
            dec = dec.model_copy(
                update={
                    "manual_review_approved": approved,
                    "reviewer": reviewer,
                    "reviewed_at": reviewed_at,
                    "status": new_status,
                }
            )
            row.manual_review_approved = approved
            row.reviewer = reviewer
            row.reviewed_at = reviewed_at
            row.status = new_status.value
            row.decision_json = dec.model_dump_json()
            db.flush()
            return dec

    def save_paper_trial(self, trial: PaperTrialState) -> None:
        with get_db_session() as db:
            row = db.query(PaperTrialRecord).filter_by(trial_id=trial.trial_id).first()
            if row is None:
                row = PaperTrialRecord(
                    trial_id=trial.trial_id,
                    promotion_id=trial.promotion_id,
                    experiment_id=trial.experiment_id,
                    strategy_version_id=trial.strategy_version_id,
                    account_id=trial.account_id,
                    execution_mode=trial.execution_mode,
                    trial_status=trial.trial_status.value,
                    start_date=trial.start_date,
                    end_date=trial.end_date,
                    initial_capital=trial.initial_capital,
                    universe=trial.universe,
                    trial_json=trial.model_dump_json(),
                    created_at=trial.created_at,
                    updated_at=trial.updated_at,
                )
                db.add(row)
            else:
                row.trial_status = trial.trial_status.value
                row.end_date = trial.end_date
                row.trial_json = trial.model_dump_json()
                row.updated_at = trial.updated_at
            db.flush()

    def list_paper_trials(self) -> List[PaperTrialState]:
        with get_db_session() as db:
            rows = db.query(PaperTrialRecord).order_by(PaperTrialRecord.id.desc()).all()
            return [PaperTrialState.model_validate_json(r.trial_json) for r in rows]

