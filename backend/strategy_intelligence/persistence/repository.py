"""
Stage 10: Transactional SQLite Repository for PS-11 Strategy Intelligence & Adaptive Allocation.
Writes strictly to the 12 `strategy_intelligence_*` tables; zero mutation to PS-02..PS-10.
"""

from datetime import datetime, timezone
import json
from typing import Any, Dict, List, Optional
import uuid

from backend.database.connection import get_db_session
from backend.database.models import (
    AdaptiveAllocationFoldRecord,
    AdaptiveAllocationRobustnessRecord,
    MultiStrategyPortfolioRunRecord,
    StrategyAllocationDecisionRecord,
    StrategyAllocationExperimentRecord,
    StrategyCapitalBudgetRecord,
    StrategyCorrelationSnapshotRecord,
    StrategyEligibilityRecord,
    StrategyIntelligenceAuditRecord,
    StrategyIntelligenceExperimentRecord,
    StrategyPerformanceSnapshotRecord,
    StrategyRankingRecord,
)
from backend.strategy_intelligence.schemas import (
    AdaptiveRobustnessReport,
    AdaptiveWalkForwardReport,
    AllocationComparisonReport,
    AllocationDecisionResult,
    MultiStrategyPortfolioReport,
    StrategyCapitalBudgetReport,
    StrategyCorrelationReport,
    StrategyEligibilityReport,
    StrategyIntelligenceMasterResult,
    StrategyPerformanceReport,
    StrategyRankingReport,
)


class StrategyIntelligenceRepository:
    """Idempotent persistence layer for PS-11 research outputs."""

    def save_eligibility_report(self, rep: StrategyEligibilityReport) -> None:
        with get_db_session() as db:
            for ev in rep.evaluations:
                if db.query(StrategyEligibilityRecord).filter_by(evaluation_id=ev.evaluation_id).first():
                    continue
                db.add(
                    StrategyEligibilityRecord(
                        evaluation_id=ev.evaluation_id,
                        strategy_id=ev.strategy_id,
                        strategy_version=ev.strategy_version,
                        as_of_date=ev.as_of_date,
                        eligibility_status=ev.eligibility_status.value,
                        config_hash=ev.config_hash,
                        created_at_utc=ev.created_at_utc,
                        eligibility_json=ev.model_dump_json(),
                    )
                )
            db.flush()

    def save_ranking_report(self, rep: StrategyRankingReport) -> None:
        with get_db_session() as db:
            if db.query(StrategyRankingRecord).filter_by(ranking_id=rep.ranking_id).first():
                return
            db.add(
                StrategyRankingRecord(
                    ranking_id=rep.ranking_id,
                    as_of_date=rep.as_of_date,
                    weights_version=rep.weights_version,
                    config_hash=rep.config_hash,
                    created_at_utc=rep.created_at_utc,
                    ranking_json=rep.model_dump_json(),
                )
            )
            db.flush()

    def save_performance_report(self, rep: StrategyPerformanceReport) -> None:
        with get_db_session() as db:
            for sn in rep.snapshots:
                if db.query(StrategyPerformanceSnapshotRecord).filter_by(snapshot_id=sn.snapshot_id).first():
                    continue
                db.add(
                    StrategyPerformanceSnapshotRecord(
                        snapshot_id=sn.snapshot_id,
                        strategy_id=sn.strategy_id,
                        start_date=sn.start_date,
                        end_date=sn.end_date,
                        net_return_pct=sn.net_return_pct,
                        sharpe_ratio=sn.sharpe_ratio,
                        provenance=sn.provenance.value,
                        created_at_utc=sn.created_at_utc,
                        performance_json=sn.model_dump_json(),
                    )
                )
            db.flush()

    def save_correlation_report(self, rep: StrategyCorrelationReport) -> None:
        with get_db_session() as db:
            if db.query(StrategyCorrelationSnapshotRecord).filter_by(correlation_id=rep.correlation_id).first():
                return
            db.add(
                StrategyCorrelationSnapshotRecord(
                    correlation_id=rep.correlation_id,
                    as_of_date=rep.as_of_date,
                    lookback_sessions=rep.lookback_sessions,
                    effective_num_strategies=rep.effective_num_strategies,
                    created_at_utc=rep.created_at_utc,
                    correlation_json=rep.model_dump_json(),
                )
            )
            db.flush()

    def save_allocation_decision(self, dec: AllocationDecisionResult) -> None:
        with get_db_session() as db:
            if db.query(StrategyAllocationDecisionRecord).filter_by(decision_id=dec.decision_id).first():
                return
            db.add(
                StrategyAllocationDecisionRecord(
                    decision_id=dec.decision_id,
                    experiment_id=dec.experiment_id,
                    method=dec.method.value,
                    decision_date=dec.decision_date,
                    information_cutoff_date=dec.information_cutoff_date,
                    turnover=dec.allocation_turnover,
                    fallback_used=dec.fallback_used,
                    config_hash=dec.config_hash,
                    created_at_utc=dec.created_at_utc,
                    decision_json=dec.model_dump_json(),
                )
            )
            db.flush()

    def save_allocation_comparison(self, rep: AllocationComparisonReport) -> None:
        with get_db_session() as db:
            if db.query(StrategyAllocationExperimentRecord).filter_by(experiment_id=rep.experiment_id).first():
                return
            db.add(
                StrategyAllocationExperimentRecord(
                    experiment_id=rep.experiment_id,
                    decision_date=rep.decision_date,
                    baseline_method=rep.baseline_method.value,
                    candidate_method="ALLOC_I_COMBINED_ADAPTIVE",
                    conclusion=rep.conclusion.value,
                    config_hash=rep.config_hash,
                    created_at_utc=rep.created_at_utc,
                    experiment_json=rep.model_dump_json(),
                )
            )
            db.flush()

    def save_portfolio_run(self, rep: MultiStrategyPortfolioReport) -> None:
        with get_db_session() as db:
            if db.query(MultiStrategyPortfolioRunRecord).filter_by(portfolio_run_id=rep.portfolio_run_id).first():
                return
            db.add(
                MultiStrategyPortfolioRunRecord(
                    portfolio_run_id=rep.portfolio_run_id,
                    as_of_date=rep.as_of_date,
                    conflict_policy=rep.conflict_policy.value,
                    total_allocated_capital_inr=rep.allocated_capital_inr,
                    estimated_execution_cost_inr=rep.estimated_execution_cost_inr,
                    config_hash=rep.config_hash,
                    created_at_utc=rep.created_at_utc,
                    portfolio_json=rep.model_dump_json(),
                )
            )
            db.flush()

    def save_capital_budget(self, rep: StrategyCapitalBudgetReport) -> None:
        with get_db_session() as db:
            if db.query(StrategyCapitalBudgetRecord).filter_by(budget_id=rep.budget_id).first():
                return
            db.add(
                StrategyCapitalBudgetRecord(
                    budget_id=rep.budget_id,
                    as_of_date=rep.as_of_date,
                    total_capital_inr=rep.total_capital_inr,
                    created_at_utc=rep.created_at_utc,
                    budget_json=rep.model_dump_json(),
                )
            )
            db.flush()

    def save_walk_forward_report(self, rep: AdaptiveWalkForwardReport) -> None:
        with get_db_session() as db:
            all_folds = list(rep.folds) + ([rep.holdout_result] if rep.holdout_result else [])
            for f in all_folds:
                f_uid = f"{rep.experiment_id}_F{f.fold_index:03d}_{'HO' if f.is_holdout else 'CV'}"
                if db.query(AdaptiveAllocationFoldRecord).filter_by(fold_uid=f_uid).first():
                    continue
                db.add(
                    AdaptiveAllocationFoldRecord(
                        fold_uid=f_uid,
                        experiment_id=rep.experiment_id,
                        fold_index=f.fold_index,
                        train_start=f.train_start,
                        train_end=f.train_end,
                        test_start=f.test_start,
                        test_end=f.test_end,
                        is_holdout=f.is_holdout,
                        fold_json=f.model_dump_json(),
                    )
                )
            if not db.query(StrategyIntelligenceExperimentRecord).filter_by(experiment_id=rep.experiment_id).first():
                db.add(
                    StrategyIntelligenceExperimentRecord(
                        experiment_id=rep.experiment_id,
                        experiment_type="WALK_FORWARD",
                        start_date=rep.start_date,
                        end_date=rep.end_date,
                        decision_date=rep.holdout_start or rep.end_date,
                        config_hash=rep.config_hash,
                        dataset_hash=rep.experiment_id,
                        conclusion=rep.conclusion.value,
                        created_at_utc=rep.created_at_utc,
                        result_json=rep.model_dump_json(),
                    )
                )
            db.flush()

    def save_robustness_report(self, rep: AdaptiveRobustnessReport) -> None:
        with get_db_session() as db:
            if db.query(AdaptiveAllocationRobustnessRecord).filter_by(robustness_id=rep.robustness_id).first():
                return
            db.add(
                AdaptiveAllocationRobustnessRecord(
                    robustness_id=rep.robustness_id,
                    start_date=rep.start_date,
                    end_date=rep.end_date,
                    random_seed=rep.random_seed,
                    created_at_utc=rep.created_at_utc,
                    robustness_json=rep.model_dump_json(),
                )
            )
            db.flush()

    def save_master_experiment(self, res: StrategyIntelligenceMasterResult) -> None:
        self.save_eligibility_report(res.eligibility_report)
        self.save_ranking_report(res.ranking_report)
        self.save_performance_report(res.performance_report)
        self.save_correlation_report(res.correlation_report)
        self.save_allocation_comparison(res.allocation_comparison)
        self.save_portfolio_run(res.portfolio_report)
        self.save_capital_budget(res.capital_budget_report)
        if res.walk_forward_report:
            self.save_walk_forward_report(res.walk_forward_report)
        if res.robustness_report:
            self.save_robustness_report(res.robustness_report)

        with get_db_session() as db:
            if not db.query(StrategyIntelligenceExperimentRecord).filter_by(experiment_id=res.experiment_id).first():
                db.add(
                    StrategyIntelligenceExperimentRecord(
                        experiment_id=res.experiment_id,
                        experiment_type="FULL_STRATEGY_INTELLIGENCE",
                        start_date=res.start_date,
                        end_date=res.end_date,
                        decision_date=res.as_of_date,
                        config_hash=res.config_hash,
                        dataset_hash=res.dataset_hash,
                        conclusion=res.overall_conclusion.value,
                        created_at_utc=res.created_at_utc,
                        result_json=res.model_dump_json(),
                    )
                )
            db.add(
                StrategyIntelligenceAuditRecord(
                    audit_id=f"PS11AUD_{uuid.uuid4().hex[:10].upper()}",
                    action="FULL_PIPELINE_RUN",
                    operating_mode="RESEARCH_ONLY",
                    details_json=json.dumps({"experiment_id": res.experiment_id, "conclusion": res.overall_conclusion.value}),
                    created_at_utc=datetime.now(timezone.utc).isoformat(),
                )
            )
            db.flush()

    def get_latest_master_experiment(self) -> Optional[StrategyIntelligenceMasterResult]:
        with get_db_session() as db:
            row = (
                db.query(StrategyIntelligenceExperimentRecord)
                .filter_by(experiment_type="FULL_STRATEGY_INTELLIGENCE")
                .order_by(StrategyIntelligenceExperimentRecord.id.desc())
                .first()
            )
            if not row:
                return None
            return StrategyIntelligenceMasterResult.model_validate_json(row.result_json)

