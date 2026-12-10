"""
Atomic Idempotent SQLAlchemy Repository for PS-10 Execution Quality Research.
Persists to 10 `execution_*` tables without modifying PS-02 through PS-09 records.
"""

from datetime import datetime, timezone
from typing import List, Optional

from backend.database.connection import get_db_session
from backend.database.models import (
    ExecutionCapacityAnalysisRecord,
    ExecutionCostAnalysisRecord,
    ExecutionLiquiditySnapshotRecord,
    ExecutionPolicyRecord,
    ExecutionPolicyResultRecord,
    ExecutionQualityAuditRecord,
    ExecutionResearchExperimentRecord,
    ExecutionResearchFoldRecord,
    ExecutionSimulationRecord,
    MarketImpactEstimateRecord,
)
from backend.execution_research.config import ExecutionPolicyConfig
from backend.execution_research.schemas import (
    ExecutionDataQualityReport,
    ExecutionRobustnessResult,
    ExecutionSimulationOutput,
    ExecutionWalkForwardResult,
    LiquidityAnalysisReport,
    MarketImpactReport,
    PortfolioCapacityReport,
    StrategyExecutionResearchReport,
    TransactionCostAnalysisReport,
)


class ExecutionResearchRepository:
    """Thread-safe transactional repository for PS-10."""

    def sync_policies(self, policies: List[ExecutionPolicyConfig]) -> None:
        now_utc = datetime.now(timezone.utc).isoformat()
        with get_db_session() as db:
            for p in policies:
                if not db.query(ExecutionPolicyRecord).filter_by(policy_id=p.policy_id).first():
                    db.add(
                        ExecutionPolicyRecord(
                            policy_id=p.policy_id,
                            policy_name=p.policy_name,
                            policy_type=p.policy_type.value,
                            policy_version=p.policy_version,
                            config_hash=p.compute_hash(),
                            policy_json=p.model_dump_json(),
                            created_at_utc=now_utc,
                        )
                    )

    def save_quality_audit(self, audit: ExecutionDataQualityReport) -> None:
        with get_db_session() as db:
            if db.query(ExecutionQualityAuditRecord).filter_by(audit_id=audit.audit_id).first():
                return
            db.add(
                ExecutionQualityAuditRecord(
                    audit_id=audit.audit_id,
                    source_scope=audit.source_scope,
                    total_orders_inspected=audit.total_orders_inspected,
                    observed_paper_orders_count=audit.observed_paper_orders_count,
                    simulated_backtest_orders_count=audit.simulated_backtest_orders_count,
                    created_at_utc=audit.created_at_utc,
                    audit_json=audit.model_dump_json(),
                )
            )

    def save_cost_analysis(self, tca: TransactionCostAnalysisReport) -> None:
        with get_db_session() as db:
            if db.query(ExecutionCostAnalysisRecord).filter_by(analysis_id=tca.analysis_id).first():
                return
            db.add(
                ExecutionCostAnalysisRecord(
                    analysis_id=tca.analysis_id,
                    total_orders_analyzed=tca.total_orders_analyzed,
                    total_notional_inr=tca.total_notional_inr,
                    total_execution_cost_inr=tca.total_execution_cost_inr,
                    mean_cost_bps=tca.mean_cost_bps,
                    created_at_utc=tca.created_at_utc,
                    report_json=tca.model_dump_json(),
                )
            )

    def save_liquidity_analysis(self, liq: LiquidityAnalysisReport) -> None:
        with get_db_session() as db:
            if db.query(ExecutionLiquiditySnapshotRecord).filter_by(analysis_id=liq.analysis_id).first():
                return
            db.add(
                ExecutionLiquiditySnapshotRecord(
                    analysis_id=liq.analysis_id,
                    as_of_date=liq.as_of_date,
                    lookback_sessions=liq.lookback_sessions,
                    symbols_evaluated=liq.symbols_evaluated,
                    created_at_utc=liq.created_at_utc,
                    liquidity_json=liq.model_dump_json(),
                )
            )

    def save_market_impact(self, imp: MarketImpactReport) -> None:
        with get_db_session() as db:
            if db.query(MarketImpactEstimateRecord).filter_by(report_id=imp.report_id).first():
                return
            db.add(
                MarketImpactEstimateRecord(
                    report_id=imp.report_id,
                    as_of_date=imp.as_of_date,
                    calibration_eligible=imp.calibration_eligible,
                    observed_calibration_samples=imp.observed_calibration_samples,
                    created_at_utc=imp.created_at_utc,
                    impact_json=imp.model_dump_json(),
                )
            )

    def save_simulation(self, sim: ExecutionSimulationOutput) -> None:
        with get_db_session() as db:
            if db.query(ExecutionSimulationRecord).filter_by(simulation_id=sim.simulation_id).first():
                return
            db.add(
                ExecutionSimulationRecord(
                    simulation_id=sim.simulation_id,
                    symbol=sim.symbol,
                    order_style=sim.order_style.value,
                    requested_quantity=sim.requested_quantity,
                    filled_quantity=sim.filled_quantity,
                    provenance=sim.provenance.value,
                    seed=sim.seed,
                    sim_json=sim.model_dump_json(),
                )
            )

    def save_strategy_experiment(self, rep: StrategyExecutionResearchReport) -> None:
        with get_db_session() as db:
            if db.query(ExecutionResearchExperimentRecord).filter_by(experiment_id=rep.experiment_id).first():
                return
            db.add(
                ExecutionResearchExperimentRecord(
                    experiment_id=rep.experiment_id,
                    experiment_type="STRATEGY_RESEARCH",
                    strategy_id=rep.strategy_id,
                    start_date=rep.start_date,
                    end_date=rep.end_date,
                    config_hash=rep.config_hash,
                    dataset_hash=rep.dataset_hash,
                    created_at_utc=rep.created_at_utc,
                    result_json=rep.model_dump_json(),
                )
            )
            db.flush()
            for r in rep.rows:
                db.add(
                    ExecutionPolicyResultRecord(
                        row_uid=f"{rep.experiment_id}_{r.policy_id}",
                        experiment_id=rep.experiment_id,
                        policy_id=r.policy_id,
                        strategy_id=r.strategy_id,
                        net_pnl_inr=r.net_pnl_inr,
                        gross_pnl_inr=r.gross_pnl_inr,
                        total_all_in_cost_inr=r.total_all_in_cost_inr,
                        viability_status=r.viability_status.value,
                        row_json=r.model_dump_json(),
                    )
                )

    def save_walk_forward(self, wf: ExecutionWalkForwardResult) -> None:
        with get_db_session() as db:
            if db.query(ExecutionResearchExperimentRecord).filter_by(experiment_id=wf.experiment_id).first():
                return
            db.add(
                ExecutionResearchExperimentRecord(
                    experiment_id=wf.experiment_id,
                    experiment_type="WALK_FORWARD",
                    strategy_id=wf.strategy_id,
                    start_date=wf.start_date,
                    end_date=wf.end_date,
                    config_hash=wf.config_hash,
                    dataset_hash="WF",
                    created_at_utc=wf.created_at_utc,
                    result_json=wf.model_dump_json(),
                )
            )
            db.flush()
            for f in wf.folds:
                db.add(
                    ExecutionResearchFoldRecord(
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

    def save_robustness(self, rob: ExecutionRobustnessResult) -> None:
        with get_db_session() as db:
            if db.query(ExecutionResearchExperimentRecord).filter_by(experiment_id=rob.experiment_id).first():
                return
            db.add(
                ExecutionResearchExperimentRecord(
                    experiment_id=rob.experiment_id,
                    experiment_type="ROBUSTNESS",
                    strategy_id=rob.strategy_id,
                    start_date=rob.start_date,
                    end_date=rob.end_date,
                    config_hash="ROBUST",
                    dataset_hash="ROBUST",
                    created_at_utc=rob.created_at_utc,
                    result_json=rob.model_dump_json(),
                )
            )

    def save_portfolio_capacity(self, cap: PortfolioCapacityReport) -> None:
        with get_db_session() as db:
            if db.query(ExecutionCapacityAnalysisRecord).filter_by(analysis_id=cap.analysis_id).first():
                return
            db.add(
                ExecutionCapacityAnalysisRecord(
                    analysis_id=cap.analysis_id,
                    ps09_allocation_run_id=cap.ps09_allocation_run_id,
                    decision_date=cap.decision_date,
                    total_all_in_cost_inr=cap.total_all_in_cost_inr,
                    portfolio_capacity_5pct_adv_inr=cap.portfolio_capacity_5pct_adv_inr,
                    created_at_utc=cap.created_at_utc,
                    capacity_json=cap.model_dump_json(),
                )
            )

    def get_latest_strategy_experiment(self) -> Optional[StrategyExecutionResearchReport]:
        with get_db_session() as db:
            row = (
                db.query(ExecutionResearchExperimentRecord)
                .filter_by(experiment_type="STRATEGY_RESEARCH")
                .order_by(ExecutionResearchExperimentRecord.created_at_utc.desc())
                .first()
            )
            return StrategyExecutionResearchReport.model_validate_json(row.result_json) if row else None

