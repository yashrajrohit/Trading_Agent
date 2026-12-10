"""
Atomic Idempotent SQLAlchemy Repository for PS-09 Portfolio Construction.
Manages all 10 `portfolio_*` database tables without mutating PS-02 through PS-08A.
"""

from datetime import datetime, timezone
import json
from typing import Dict, List, Optional
import uuid

from backend.database.connection import get_db_session
from backend.database.models import (
    PortfolioAllocationAuditRecord,
    PortfolioAllocationRecord,
    PortfolioCandidateRecord,
    PortfolioConstraintResultRecord,
    PortfolioConstructionRunRecord,
    PortfolioOptimizationResultRecord,
    PortfolioRebalanceRecord,
    PortfolioResearchExperimentRecord,
    PortfolioResearchFoldRecord,
    PortfolioRiskSnapshotRecord,
)
from backend.portfolio_construction.schemas import (
    CapitalAllocationPlan,
    CovarianceMatrixResult,
    OptimizerResult,
    PortfolioCandidate,
    PortfolioResearchComparison,
    PortfolioRobustnessResult,
    PortfolioWalkForwardResult,
    RankedCandidate,
    RebalanceResult,
)


class PortfolioConstructionRepository:
    """Thread-safe transactional persistence layer for PS-09."""

    def save_allocation_run(
        self,
        plan: CapitalAllocationPlan,
        opt_result: OptimizerResult,
        candidates: List[PortfolioCandidate],
        ranked: Optional[List[RankedCandidate]] = None,
        cov_res: Optional[CovarianceMatrixResult] = None,
    ) -> None:
        rank_map: Dict[str, RankedCandidate] = {r.symbol.upper(): r for r in (ranked or [])}
        now_utc = datetime.now(timezone.utc).isoformat()
        with get_db_session() as db:
            if db.query(PortfolioConstructionRunRecord).filter_by(allocation_run_id=plan.allocation_run_id).first():
                return

            db.add(
                PortfolioConstructionRunRecord(
                    allocation_run_id=plan.allocation_run_id,
                    decision_date=plan.decision_date,
                    operating_mode=plan.operating_mode.value,
                    optimizer_used=plan.optimizer_used.value,
                    solver_status=plan.solver_status.value,
                    fallback_used=plan.fallback_used,
                    total_capital_inr=plan.total_capital_inr,
                    invested_capital_inr=plan.invested_capital_inr,
                    cash_reserve_inr=plan.cash_reserve_inr,
                    config_hash=plan.config_hash,
                    dataset_hash=plan.dataset_hash,
                    created_at_utc=plan.created_at_utc or now_utc,
                    plan_json=plan.model_dump_json(),
                )
            )
            db.flush()

            for c in candidates:
                rk = rank_map.get(c.symbol.upper())
                db.add(
                    PortfolioCandidateRecord(
                        record_uid=f"{plan.allocation_run_id}_{c.candidate_id}",
                        allocation_run_id=plan.allocation_run_id,
                        candidate_id=c.candidate_id,
                        symbol=c.symbol,
                        strategy_id=c.strategy_id,
                        decision_date=c.decision_date,
                        eligibility_status=c.eligibility_status.value,
                        rank_position=rk.rank if rk else None,
                        total_score=rk.total_score if rk else None,
                        candidate_json=c.model_dump_json(),
                    )
                )

            db.add(
                PortfolioOptimizationResultRecord(
                    opt_result_id=f"OPT_{plan.allocation_run_id}",
                    allocation_run_id=plan.allocation_run_id,
                    optimizer_name=opt_result.optimizer_name.value,
                    optimizer_version=opt_result.optimizer_version,
                    solver_status=opt_result.solver_status.value,
                    converged=opt_result.converged,
                    fallback_used=opt_result.fallback_used,
                    estimated_volatility_pct=opt_result.estimated_volatility_annual_pct,
                    diversification_ratio=opt_result.diversification_ratio,
                    result_json=opt_result.model_dump_json(),
                )
            )

            for idx, chk in enumerate(plan.constraint_validation.checks):
                db.add(
                    PortfolioConstraintResultRecord(
                        check_uid=f"{plan.allocation_run_id}_CHK_{idx}_{chk.constraint_name[:24]}",
                        allocation_run_id=plan.allocation_run_id,
                        constraint_name=chk.constraint_name,
                        severity=chk.severity,
                        passed=chk.passed,
                        limit_value=chk.limit_value,
                        observed_value=chk.observed_value,
                        details=chk.details,
                    )
                )

            for alloc in plan.allocations:
                db.add(
                    PortfolioAllocationRecord(
                        alloc_uid=f"{plan.allocation_run_id}_{alloc.symbol}",
                        allocation_run_id=plan.allocation_run_id,
                        symbol=alloc.symbol,
                        strategy_id=alloc.strategy_id,
                        target_weight=alloc.target_weight,
                        actual_weight=alloc.actual_weight,
                        target_shares=alloc.target_shares,
                        allocated_capital_inr=alloc.allocated_capital_inr,
                        stop_loss_risk_inr=alloc.stop_loss_risk_inr,
                        risk_contribution_pct=alloc.risk_contribution_pct,
                        allocation_json=alloc.model_dump_json(),
                    )
                )
                db.add(
                    PortfolioAllocationAuditRecord(
                        audit_uid=f"{plan.allocation_run_id}_AUD_{alloc.symbol}",
                        allocation_run_id=plan.allocation_run_id,
                        symbol=alloc.symbol,
                        decision=alloc.risk_engine_decision,
                        event_risk_status="EVALUATED" if plan.event_risk_notes else "NOT_EVALUATED",
                        explanation=alloc.rationale,
                        created_at_utc=now_utc,
                    )
                )

            if cov_res is not None:
                db.add(
                    PortfolioRiskSnapshotRecord(
                        risk_snap_id=f"RSNP_{plan.allocation_run_id}",
                        allocation_run_id=plan.allocation_run_id,
                        estimation_date=cov_res.estimation_date,
                        covariance_method=cov_res.covariance_method.value,
                        portfolio_volatility_pct=(
                            plan.portfolio_risk.portfolio_volatility_annual_pct if plan.portfolio_risk else None
                        ),
                        diversification_ratio=(
                            plan.portfolio_risk.diversification_ratio if plan.portfolio_risk else None
                        ),
                        dataset_hash=cov_res.dataset_hash,
                        risk_json=json.dumps(
                            {
                                "covariance": cov_res.model_dump(mode="json"),
                                "portfolio_risk": plan.portfolio_risk.model_dump(mode="json") if plan.portfolio_risk else None,
                            }
                        ),
                    )
                )

    def get_allocation_run(self, run_id: str) -> Optional[CapitalAllocationPlan]:
        with get_db_session() as db:
            row = db.query(PortfolioConstructionRunRecord).filter_by(allocation_run_id=run_id).first()
            return CapitalAllocationPlan.model_validate_json(row.plan_json) if row else None

    def get_latest_allocation_run(self) -> Optional[CapitalAllocationPlan]:
        with get_db_session() as db:
            row = (
                db.query(PortfolioConstructionRunRecord)
                .order_by(PortfolioConstructionRunRecord.created_at_utc.desc())
                .first()
            )
            return CapitalAllocationPlan.model_validate_json(row.plan_json) if row else None

    def save_rebalance(self, reb: RebalanceResult) -> None:
        with get_db_session() as db:
            if db.query(PortfolioRebalanceRecord).filter_by(rebalance_id=reb.rebalance_id).first():
                return
            db.add(
                PortfolioRebalanceRecord(
                    rebalance_id=reb.rebalance_id,
                    decision_date=reb.decision_date,
                    rebalance_mode=reb.rebalance_mode.value,
                    should_rebalance=reb.should_rebalance,
                    estimated_turnover_pct=reb.estimated_turnover_pct,
                    estimated_total_costs_inr=reb.estimated_total_costs_inr,
                    post_rebalance_cash_inr=reb.post_rebalance_cash_inr,
                    paper_execution_performed=reb.paper_execution_performed,
                    config_hash=reb.config_hash,
                    created_at_utc=reb.created_at_utc,
                    rebalance_json=reb.model_dump_json(),
                )
            )

    def save_research_comparison(self, comp: PortfolioResearchComparison) -> None:
        with get_db_session() as db:
            if db.query(PortfolioResearchExperimentRecord).filter_by(experiment_id=comp.experiment_id).first():
                return
            db.add(
                PortfolioResearchExperimentRecord(
                    experiment_id=comp.experiment_id,
                    experiment_type="COMPARISON",
                    start_date=comp.start_date,
                    end_date=comp.end_date,
                    is_survivorship_bias_free=comp.is_survivorship_bias_free,
                    config_hash=comp.config_hash,
                    created_at_utc=comp.created_at_utc,
                    result_json=comp.model_dump_json(),
                )
            )

    def save_walk_forward(self, wf: PortfolioWalkForwardResult) -> None:
        with get_db_session() as db:
            if db.query(PortfolioResearchExperimentRecord).filter_by(experiment_id=wf.experiment_id).first():
                return
            db.add(
                PortfolioResearchExperimentRecord(
                    experiment_id=wf.experiment_id,
                    experiment_type="WALK_FORWARD",
                    start_date=wf.start_date,
                    end_date=wf.end_date,
                    is_survivorship_bias_free=False,
                    config_hash=wf.config_hash,
                    created_at_utc=wf.created_at_utc,
                    result_json=wf.model_dump_json(),
                )
            )
            db.flush()
            for f in wf.folds:
                db.add(
                    PortfolioResearchFoldRecord(
                        fold_uid=f"{wf.experiment_id}_F{f.fold_index}",
                        experiment_id=wf.experiment_id,
                        fold_index=f.fold_index,
                        train_start=f.train_start,
                        train_end=f.train_end,
                        test_start=f.test_start,
                        test_end=f.test_end,
                        is_holdout=f.is_holdout,
                        fold_json=f.model_dump_json(),
                    )
                )

    def save_robustness(self, rob: PortfolioRobustnessResult) -> None:
        with get_db_session() as db:
            if db.query(PortfolioResearchExperimentRecord).filter_by(experiment_id=rob.experiment_id).first():
                return
            db.add(
                PortfolioResearchExperimentRecord(
                    experiment_id=rob.experiment_id,
                    experiment_type="ROBUSTNESS",
                    start_date=rob.start_date,
                    end_date=rob.end_date,
                    is_survivorship_bias_free=False,
                    config_hash=f"ROB_{uuid.uuid4().hex[:8]}",
                    created_at_utc=rob.created_at_utc,
                    result_json=rob.model_dump_json(),
                )
            )

