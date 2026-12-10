"""
Parameter Neighborhood, Transaction-Cost Sensitivity & Execution Stress Service for PS-07.
Reuses PS-02 BacktestEngine with explicit SlippageConfig, TransactionCostConfig & ExecutionConfig
perturbations without altering base strategy or paper accounts.
"""

import statistics
import uuid
from typing import Any, Dict, List, Optional

from backend.backtesting.backtest_config import ExecutionConfig, SlippageConfig, TransactionCostConfig
from backend.strategy.strategy_config import StrategyConfig
from backend.strategy_research.config import StrategyResearchConfig
from backend.strategy_research.enums import ExperimentStatus, RobustnessClassification
from backend.strategy_research.optimization.search_space import (
    DEFAULT_SEARCH_SPACES,
    validate_candidate_params,
)
from backend.strategy_research.schemas import (
    ResearchExperiment,
    ResearchExperimentRun,
    RobustnessResult,
    SensitivityPoint,
)
from backend.strategy_research.services.experiment_service import ExperimentService
from backend.utils.helpers import get_current_ist_time


class StrategyRobustnessService:
    """Measures parameter neighborhood stability, cost stress survival, and execution sensitivity."""

    def __init__(
        self,
        config: Optional[StrategyResearchConfig] = None,
        experiment_service: Optional[ExperimentService] = None,
    ):
        self.config = config or StrategyResearchConfig()
        self.exp_service = experiment_service or ExperimentService(research_config=self.config)

    def _run_point(
        self,
        exp: ResearchExperiment,
        label: str,
        scenario_type: str,
        params: Dict[str, Any],
        s_cfg: StrategyConfig,
        exec_cfg: Optional[ExecutionConfig] = None,
        cost_cfg: Optional[TransactionCostConfig] = None,
        slip_cfg: Optional[SlippageConfig] = None,
        point_in_time_records: Optional[List[Dict[str, Optional[str]]]] = None,
    ) -> SensitivityPoint:
        bt_cfg = self.exp_service.build_backtest_config(
            strategy_id=exp.strategy_id,
            start_date=exp.start_date,
            end_date=exp.end_date,
            strategy_config=s_cfg,
            risk_profile=self.config.risk_profile,
            universe=exp.universe_id,
            benchmark=exp.benchmark_id,
            execution_config=exec_cfg,
            transaction_cost_config=cost_cfg,
            slippage_config=slip_cfg,
            warmup_period=200,
            tag=f"ROB_{label[:12]}",
        )
        res = self.exp_service.run_isolated_backtest(bt_cfg, point_in_time_records=point_in_time_records)
        m = self.exp_service.summarize_backtest(res)
        return SensitivityPoint(
            scenario_name=label,
            scenario_type=scenario_type,
            params_or_assumptions=params,
            net_pnl=m.net_pnl,
            total_return_pct=m.total_return_pct,
            total_trades=m.total_trades,
            maximum_drawdown_pct=m.maximum_drawdown_pct,
            expectancy_inr=m.expectancy_inr,
            profit_factor=m.profit_factor,
            total_costs=m.total_transaction_costs + m.total_slippage_cost,
        )

    def evaluate_robustness(
        self,
        exp: ResearchExperiment,
        center_params: Optional[Dict[str, Any]] = None,
        base_strategy_config: Optional[StrategyConfig] = None,
        slippage_stress_bps: Optional[List[float]] = None,
        point_in_time_records: Optional[List[Dict[str, Optional[str]]]] = None,
    ) -> RobustnessResult:
        self.exp_service.ensure_eligible(exp)
        started_iso = get_current_ist_time().isoformat()
        run_id = f"ROBRUN_{uuid.uuid4().hex[:10].upper()}"
        rob_id = f"ROB_{uuid.uuid4().hex[:10].upper()}"
        self.exp_service.repository.update_experiment_status(
            exp.experiment_id, ExperimentStatus.RUNNING, started_at=started_iso
        )

        center = dict(center_params or {})
        ok, err, center_cfg = validate_candidate_params(exp.strategy_id, center, base_config=base_strategy_config)
        if not ok or center_cfg is None:
            raise ValueError(f"Invalid center parameters for robustness check: {err}")

        # 1. Parameter Neighborhood (base + single-parameter +/- step neighbors)
        param_points: List[SensitivityPoint] = [
            self._run_point(exp, "CENTER_BASE", "PARAMETER_NEIGHBOR", center, center_cfg, point_in_time_records=point_in_time_records)
        ]
        space = DEFAULT_SEARCH_SPACES.get(exp.strategy_id, {})
        for k in sorted(space.keys())[:2]:  # Keep runtime crisp and deterministic
            vals = space[k]
            cur_val = getattr(center_cfg, k, None)
            if cur_val in vals:
                idx = vals.index(cur_val)
                neighbors = []
                if idx > 0:
                    neighbors.append(vals[idx - 1])
                if idx + 1 < len(vals):
                    neighbors.append(vals[idx + 1])
            else:
                neighbors = [vals[0]] if vals else []
            for nv in neighbors:
                n_params = dict(center)
                n_params[k] = nv
                n_ok, _, n_cfg = validate_candidate_params(exp.strategy_id, n_params, base_config=base_strategy_config)
                if n_ok and n_cfg is not None:
                    param_points.append(
                        self._run_point(
                            exp,
                            f"NEIGHBOR_{k}={nv}",
                            "PARAMETER_NEIGHBOR",
                            n_params,
                            n_cfg,
                            point_in_time_records=point_in_time_records,
                        )
                    )

        # 2. Cost & Slippage Stress Scenarios
        bps_list = slippage_stress_bps if slippage_stress_bps is not None else [0.0, 5.0, 20.0, 40.0]
        cost_points: List[SensitivityPoint] = []
        for bps in bps_list:
            cost_points.append(
                self._run_point(
                    exp,
                    f"SLIPPAGE_{bps:g}BPS",
                    "COST_STRESS",
                    {"slippage_bps": bps},
                    center_cfg,
                    slip_cfg=SlippageConfig(model_type="FIXED_BPS", fixed_bps=float(bps)),
                    point_in_time_records=point_in_time_records,
                )
            )

        # 3. Execution Stress Scenarios
        exec_points: List[SensitivityPoint] = [
            self._run_point(
                exp,
                "LIMIT_ORDERS_NO_MARKET_FILL",
                "EXECUTION_STRESS",
                {"default_entry_order_type": "LIMIT"},
                center_cfg,
                exec_cfg=ExecutionConfig(default_entry_order_type="LIMIT"),
                point_in_time_records=point_in_time_records,
            ),
            self._run_point(
                exp,
                "TIGHT_PARTICIPATION_1PCT",
                "EXECUTION_STRESS",
                {"max_volume_participation_rate": 0.01},
                center_cfg,
                exec_cfg=ExecutionConfig(max_volume_participation_rate=0.01),
                point_in_time_records=point_in_time_records,
            ),
        ]

        # Classify strictly without masking fragility
        findings: List[str] = []
        total_trades_base = param_points[0].total_trades
        pnls = [p.net_pnl for p in param_points]
        prof_frac = round(sum(1 for x in pnls if x > 0) / len(pnls), 3) if pnls else None
        dispersion = round(statistics.pstdev(pnls), 2) if len(pnls) > 1 else 0.0
        high_cost_pts = [c for c in cost_points if c.params_or_assumptions.get("slippage_bps", 0) >= 20.0]
        survives_cost = all(c.net_pnl > 0 for c in high_cost_pts) if high_cost_pts else False

        if total_trades_base < 10:
            cls = RobustnessClassification.INSUFFICIENT_EVIDENCE
            findings.append(f"Base configuration executed only {total_trades_base} trades (< 10); insufficient robustness evidence.")
        elif param_points[0].net_pnl <= 0:
            cls = RobustnessClassification.COST_FRAGILE if any(c.net_pnl > 0 for c in cost_points if c.params_or_assumptions.get("slippage_bps") == 0.0) else RobustnessClassification.PARAMETER_FRAGILE
            findings.append(f"Center configuration yielded net P&L ₹{param_points[0].net_pnl:,.2f} (<= 0).")
        elif not survives_cost:
            cls = RobustnessClassification.COST_FRAGILE
            findings.append("Strategy turns negative under >= 20 bps slippage stress.")
        elif prof_frac is not None and prof_frac < 0.5:
            cls = RobustnessClassification.PARAMETER_FRAGILE
            findings.append(f"Only {prof_frac * 100:.1f}% of nearby parameter neighbors stayed profitable.")
        elif prof_frac is not None and prof_frac >= 0.75 and survives_cost:
            cls = RobustnessClassification.ROBUSTNESS_SUPPORTED
            findings.append("Profitability persisted across >= 75% parameter neighbors and high slippage stress.")
        else:
            cls = RobustnessClassification.ROBUSTNESS_PARTIAL
            findings.append("Partial robustness; moderate dispersion across nearby parameter variations.")

        rob_res = RobustnessResult(
            robustness_id=rob_id,
            experiment_id=exp.experiment_id,
            run_id=run_id,
            strategy_id=exp.strategy_id,
            classification=cls,
            parameter_neighbors=param_points,
            cost_scenarios=cost_points,
            execution_scenarios=exec_points,
            profitable_neighbor_fraction=prof_frac,
            pnl_dispersion_std=dispersion,
            survives_high_cost_stress=survives_cost,
            findings=findings,
        )

        done_iso = get_current_ist_time().isoformat()
        self.exp_service.repository.save_robustness_result(rob_res, created_at=done_iso)
        self.exp_service.repository.save_run(
            ResearchExperimentRun(
                run_id=run_id,
                experiment_id=exp.experiment_id,
                status=ExperimentStatus.COMPLETED,
                config_hash=exp.experiment_config_hash,
                random_seed=exp.random_seed,
                started_at=started_iso,
                completed_at=done_iso,
                summary={"classification": cls.value, "profitable_neighbor_fraction": prof_frac, "survives_high_cost": survives_cost},
            )
        )
        self.exp_service.repository.update_experiment_status(
            exp.experiment_id, ExperimentStatus.COMPLETED, completed_at=done_iso
        )
        return rob_res

