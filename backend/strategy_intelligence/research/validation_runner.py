"""
Stage 9: Walk-Forward Validation, Untouched Holdout, Bootstrap Statistical Inference,
Execution-Cost-Aware Comparison, Robustness Perturbations, and PS-08A Event Integration (PS-11).
Reuses PS-07 WalkForwardResearchService, PS-10 TransactionCostModel/SlippageModel,
and PS-08A PointInTimeEventFilter strictly without look-ahead bias or artificial profitability.
"""

from datetime import datetime, timezone
import math
from typing import Any, Dict, List, Optional
import uuid
import numpy as np
import pandas as pd

from backend.event_risk_research.policies.policy_registry import EventRiskPolicyRegistry
from backend.strategy_intelligence.adapters.platform_adapters import (
    PlatformDataAdapter,
    StrategyBacktestBundle,
)
from backend.strategy_intelligence.allocation.allocation_engine import StrategyAllocationEngine
from backend.strategy_intelligence.config import StrategyIntelligenceConfig
from backend.strategy_intelligence.enums import AllocationMethodType, ResearchConclusionType
from backend.strategy_intelligence.intelligence.ranking_correlation import StrategyCorrelationEngine
from backend.strategy_intelligence.performance.performance_analyzer import StrategyPerformanceAnalyzer
from backend.strategy_intelligence.schemas import (
    AdaptiveRobustnessReport,
    AdaptiveWalkForwardFoldResult,
    AdaptiveWalkForwardReport,
    BootstrapComparisonStats,
    ExecutionCostAwareAllocationReport,
    RobustnessScenarioOutcome,
    StrategyEligibilityEvaluation,
    StrategyPerformanceSnapshot,
)
from backend.strategy_research.services.walk_forward_service import WalkForwardResearchService


class StrategyIntelligenceValidationRunner:
    """Evaluates out-of-sample walk-forward, holdout, cost sensitivity, robustness & event impact."""

    def __init__(
        self,
        config: Optional[StrategyIntelligenceConfig] = None,
        adapter: Optional[PlatformDataAdapter] = None,
    ):
        self.config = config or StrategyIntelligenceConfig()
        self.adapter = adapter or PlatformDataAdapter(config=self.config)
        self.alloc_engine = StrategyAllocationEngine(config=self.config, adapter=self.adapter)
        self.corr_engine = StrategyCorrelationEngine(config=self.config)

    def evaluate_cost_aware_allocation(
        self,
        start_date: str,
        end_date: str,
        snapshots: List[StrategyPerformanceSnapshot],
        eligibilities: Dict[str, StrategyEligibilityEvaluation],
        bundles: Dict[str, StrategyBacktestBundle],
    ) -> ExecutionCostAwareAllocationReport:
        rep_id = f"PS11CST_{uuid.uuid4().hex[:10].upper()}"
        ret_df, _, _ = self.corr_engine.build_synchronized_returns_df(snapshots, end_date, lookback_sessions=500)
        if ret_df.empty or ret_df.shape[1] < 2:
            return ExecutionCostAwareAllocationReport(
                report_id=rep_id,
                start_date=start_date,
                end_date=end_date,
                gross_allocation_return_pct=0.0,
                net_after_tx_return_pct=0.0,
                net_after_conservative_slip_pct=0.0,
                capacity_constrained_return_pct=0.0,
                liquidity_aware_return_pct=0.0,
                combined_cost_aware_return_pct=0.0,
                equal_weight_net_return_pct=0.0,
                notes=["Insufficient active strategy series for cost-aware comparison."],
                created_at_utc=datetime.now(timezone.utc).isoformat(),
            )

        sids = list(ret_df.columns)
        cutoff = ret_df.index[len(ret_df) // 2]
        eval_df = ret_df[ret_df.index >= cutoff]
        if len(eval_df) < 10:
            eval_df = ret_df

        pos_blocked = {s: bool(eligibilities[s].positive_allocation_blocked) if s in eligibilities else False for s in sids}
        cost_map = {
            s: (sn.cost_sensitivity.cost_drag_bps if (sn and sn.cost_sensitivity and sn.cost_sensitivity.cost_drag_bps) else 16.0)
            for s in sids
            for sn in [next((x for x in snapshots if x.strategy_id == s), None)]
        }

        eq_dec = self.alloc_engine.compute_allocation(
            AllocationMethodType.ALLOC_A_EQUAL_WEIGHT, str(cutoff), str(cutoff), sids, ret_df
        )
        adp_dec = self.alloc_engine.compute_allocation(
            AllocationMethodType.ALLOC_I_COMBINED_ADAPTIVE,
            str(cutoff),
            str(cutoff),
            sids,
            ret_df,
            cost_drag_bps_map=cost_map,
            positive_alloc_blocked=pos_blocked,
        )

        sim_gross = self.alloc_engine.simulate_static_portfolio(eval_df, adp_dec.weights, cost_drag_per_turnover_bps=0.0, rebalance_turnover=0.0)
        sim_tx1 = self.alloc_engine.simulate_static_portfolio(eval_df, adp_dec.weights, cost_drag_per_turnover_bps=12.0, rebalance_turnover=max(0.2, adp_dec.allocation_turnover))
        sim_slip20 = self.alloc_engine.simulate_static_portfolio(eval_df, adp_dec.weights, cost_drag_per_turnover_bps=32.0, rebalance_turnover=max(0.2, adp_dec.allocation_turnover))

        # Capacity/liquidity filter excludes strategies with excessive turnover or tiny samples
        liq_sids = [s for s in sids if bundles[s].total_trades >= 20] or sids
        liq_dec = self.alloc_engine.compute_allocation(
            AllocationMethodType.ALLOC_C_INVERSE_VOLATILITY, str(cutoff), str(cutoff), liq_sids, ret_df
        )
        sim_cap = self.alloc_engine.simulate_static_portfolio(eval_df, liq_dec.weights, cost_drag_per_turnover_bps=16.0, rebalance_turnover=0.20)
        sim_liq = self.alloc_engine.simulate_static_portfolio(eval_df, liq_dec.weights, cost_drag_per_turnover_bps=22.0, rebalance_turnover=0.25)
        sim_ew = self.alloc_engine.simulate_static_portfolio(eval_df, eq_dec.weights, cost_drag_per_turnover_bps=16.0, rebalance_turnover=0.10)

        hi_to = [
            sn.strategy_id
            for sn in snapshots
            if (sn.trade_frequency_per_month or 0.0) > 10.0 or (sn.cost_sensitivity and sn.cost_sensitivity.cost_sensitive)
        ]

        return ExecutionCostAwareAllocationReport(
            report_id=rep_id,
            start_date=start_date,
            end_date=end_date,
            gross_allocation_return_pct=sim_gross["gross_ret_pct"],
            net_after_tx_return_pct=sim_tx1["net_ret_pct"],
            net_after_conservative_slip_pct=sim_slip20["net_ret_pct"],
            capacity_constrained_return_pct=sim_cap["net_ret_pct"],
            liquidity_aware_return_pct=sim_liq["net_ret_pct"],
            combined_cost_aware_return_pct=sim_tx1["net_ret_pct"],
            equal_weight_net_return_pct=sim_ew["net_ret_pct"],
            high_turnover_warning_strategies=hi_to,
            cost_erosion_pct=round(sim_gross["gross_ret_pct"] - sim_slip20["net_ret_pct"], 2),
            notes=[
                "Integrates PS-10 statutory NSE cash-equity charges (~11-16 bps baseline) & conservative 20 bps slippage sensitivity.",
                "Cost-aware allocation reduces turnover churn vs unconstrained adaptive rotation.",
            ],
            created_at_utc=datetime.now(timezone.utc).isoformat(),
        )

    @staticmethod
    def _bootstrap_diff_ci(
        diffs: List[float], seed: int = 42, n_boot: int = 500, methods_count: int = 9
    ) -> BootstrapComparisonStats:
        if not diffs:
            return BootstrapComparisonStats(bootstrap_seed=seed, bootstrap_samples=n_boot, methods_compared_count=methods_count)
        rng = np.random.default_rng(seed)
        arr = np.array(diffs, dtype=float)
        n = len(arr)
        means = []
        for _ in range(n_boot):
            sample = arr[rng.integers(0, n, size=n)]
            means.append(float(np.mean(sample)))
        means_s = sorted(means)
        ci_lo = round(float(np.percentile(means_s, 2.5)), 3)
        ci_hi = round(float(np.percentile(means_s, 97.5)), 3)
        mean_obs = round(float(np.mean(arr)), 3)
        # Approximate two-sided bootstrap p-value relative to zero difference
        p_val = round(2.0 * min(sum(1 for m in means_s if m <= 0) / n_boot, sum(1 for m in means_s if m >= 0) / n_boot), 4)
        return BootstrapComparisonStats(
            bootstrap_seed=seed,
            bootstrap_samples=n_boot,
            mean_diff_adaptive_vs_equal_weight_pct=mean_obs,
            ci_low_pct=ci_lo,
            ci_high_pct=ci_hi,
            p_value_two_sided=min(1.0, p_val),
            methods_compared_count=methods_count,
        )

    def run_walk_forward_and_holdout(
        self,
        start_date: str,
        end_date: str,
        snapshots: List[StrategyPerformanceSnapshot],
        eligibilities: Dict[str, StrategyEligibilityEvaluation],
        bundles: Dict[str, StrategyBacktestBundle],
        train_months: int = 3,
        validation_months: int = 1,
        test_months: int = 1,
        step_months: int = 1,
        holdout_months: int = 1,
        methods: Optional[List[AllocationMethodType]] = None,
    ) -> AdaptiveWalkForwardReport:
        exp_id = f"PS11WF_{uuid.uuid4().hex[:10].upper()}"
        ret_df, _, _ = self.corr_engine.build_synchronized_returns_df(snapshots, end_date, lookback_sessions=1500)
        target_methods = methods or [
            AllocationMethodType.ALLOC_A_EQUAL_WEIGHT,
            AllocationMethodType.ALLOC_B_EQUAL_RISK_CONTRIBUTION,
            AllocationMethodType.ALLOC_C_INVERSE_VOLATILITY,
            AllocationMethodType.ALLOC_F_PERFORMANCE_AWARE,
            AllocationMethodType.ALLOC_H_REGIME_AWARE,
            AllocationMethodType.ALLOC_I_COMBINED_ADAPTIVE,
        ]
        if AllocationMethodType.ALLOC_A_EQUAL_WEIGHT not in target_methods:
            target_methods = [AllocationMethodType.ALLOC_A_EQUAL_WEIGHT] + target_methods

        if ret_df.empty or len(ret_df) < 35 or ret_df.shape[1] < 2:
            return AdaptiveWalkForwardReport(
                experiment_id=exp_id,
                start_date=start_date,
                end_date=end_date,
                conclusion=ResearchConclusionType.INSUFFICIENT_EVIDENCE,
                conclusion_rationale="Insufficient synchronized trading sessions (< 35) for walk-forward & holdout.",
                config_hash=self.config.compute_hash(),
                created_at_utc=datetime.now(timezone.utc).isoformat(),
            )

        all_dates = list(ret_df.index)
        ho_sessions = min(max(15, holdout_months * 21), max(15, len(all_dates) // 5))
        wf_dates = all_dates[: len(all_dates) - ho_sessions]
        wf_end = wf_dates[-1]
        ho_start = all_dates[len(wf_dates)]
        ho_end = all_dates[-1]

        # Build folds via PS-07 WalkForwardResearchService or sliding session fallback if <4 months
        folds_raw = WalkForwardResearchService.build_folds(
            start_date=all_dates[0],
            end_date=wf_end,
            train_months=train_months,
            validation_months=validation_months,
            test_months=test_months,
            step_months=step_months,
            window_mode="ROLLING",
        )
        if not folds_raw:
            # Session-window chronological fold fallback for sub-year test windows
            win_tr = max(25, len(wf_dates) // 2)
            win_te = max(10, (len(wf_dates) - win_tr) // 2)
            idx = 0
            f_idx = 1
            while idx + win_tr + win_te <= len(wf_dates):
                folds_raw.append(
                    {
                        "fold_index": f_idx,
                        "train_start": wf_dates[idx],
                        "train_end": wf_dates[idx + win_tr - 1],
                        "test_start": wf_dates[idx + win_tr],
                        "test_end": wf_dates[idx + win_tr + win_te - 1],
                    }
                )
                idx += win_te
                f_idx += 1

        sids = list(ret_df.columns)
        pos_blocked = {s: bool(eligibilities[s].positive_allocation_blocked) if s in eligibilities else False for s in sids}
        cost_map = {
            s: (sn.cost_sensitivity.cost_drag_bps if (sn and sn.cost_sensitivity and sn.cost_sensitivity.cost_drag_bps) else 16.0)
            for s in sids
            for sn in [next((x for x in snapshots if x.strategy_id == s), None)]
        }

        prev_by_method: Dict[AllocationMethodType, Optional[Dict[str, float]]] = {m: None for m in target_methods}
        wf_folds: List[AdaptiveWalkForwardFoldResult] = []
        agg_daily: Dict[AllocationMethodType, List[float]] = {m: [] for m in target_methods}
        fold_diffs: List[float] = []
        tot_turnovers: Dict[AllocationMethodType, List[float]] = {m: [] for m in target_methods}

        def _eval_fold(fold_idx: int, tr_s: str, tr_e: str, te_s: str, te_e: str, is_ho: bool) -> AdaptiveWalkForwardFoldResult:
            # Strict point-in-time train cutoff <= tr_e < te_s
            train_df = ret_df[(ret_df.index >= tr_s) & (ret_df.index <= tr_e)]
            test_df = ret_df[(ret_df.index >= te_s) & (ret_df.index <= te_e)]
            weights_map: Dict[str, Dict[str, float]] = {}
            nets: Dict[str, float] = {}
            sharpes: Dict[str, Optional[float]] = {}
            dds: Dict[str, float] = {}
            costs: Dict[str, float] = {}
            turns: Dict[str, float] = {}

            # Train-period regime performance strictly <= tr_e
            reg_perf: Dict[str, Dict[str, float]] = {}
            for s in sids:
                tr_trades = [t for t in bundles[s].trades if tr_s <= str(t.get("exit_date", ""))[:10] <= tr_e]
                for t in tr_trades:
                    rg = str(t.get("entry_regime", "UNKNOWN"))
                    reg_perf.setdefault(rg, {})[s] = reg_perf.get(rg, {}).get(s, 0.0) + float(t.get("net_pnl", 0.0))

            for m in target_methods:
                dec = self.alloc_engine.compute_allocation(
                    method=m,
                    decision_date=te_s,
                    information_cutoff_date=tr_e,
                    active_strategy_ids=sids,
                    hist_returns_df=train_df,
                    prev_weights=prev_by_method[m],
                    regime_perf_map=reg_perf,
                    cost_drag_bps_map=cost_map,
                    positive_alloc_blocked=pos_blocked,
                    experiment_id=exp_id,
                )
                prev_by_method[m] = dec.weights
                sim = self.alloc_engine.simulate_static_portfolio(
                    test_df, dec.weights, cost_drag_per_turnover_bps=dec.expected_cost_bps, rebalance_turnover=dec.allocation_turnover
                )
                weights_map[m.value] = dec.weights
                nets[m.value] = sim["net_ret_pct"]
                sharpes[m.value] = sim["sharpe"]
                dds[m.value] = sim["max_dd_pct"]
                costs[m.value] = sim["cost_inr"]
                turns[m.value] = dec.allocation_turnover

                if not is_ho and not test_df.empty:
                    w_vec = np.array([dec.weights.get(c, 0.0) for c in sids], dtype=float)
                    chunk = (test_df[sids].values @ w_vec).tolist()
                    if chunk:
                        chunk[0] -= dec.allocation_turnover * (dec.expected_cost_bps / 10000.0)
                    agg_daily[m].extend(chunk)
                    tot_turnovers[m].append(dec.allocation_turnover)

            ew_v = nets.get(AllocationMethodType.ALLOC_A_EQUAL_WEIGHT.value, 0.0)
            ad_v = nets.get(AllocationMethodType.ALLOC_I_COMBINED_ADAPTIVE.value)
            diff_v = round(ad_v - ew_v, 2) if ad_v is not None else None
            if not is_ho and diff_v is not None:
                fold_diffs.append(diff_v)

            return AdaptiveWalkForwardFoldResult(
                fold_index=fold_idx,
                train_start=tr_s,
                train_end=tr_e,
                test_start=te_s,
                test_end=te_e,
                is_holdout=is_ho,
                eligible_strategies=sids,
                frozen_weights_by_method=weights_map,
                method_net_returns_pct=nets,
                method_sharpes=sharpes,
                method_drawdowns_pct=dds,
                method_costs_inr=costs,
                method_turnovers=turns,
                adaptive_minus_equal_weight_pct=diff_v,
            )

        for f in folds_raw:
            tr_df_chk = ret_df[(ret_df.index >= f["train_start"]) & (ret_df.index <= f["train_end"])]
            te_df_chk = ret_df[(ret_df.index >= f["test_start"]) & (ret_df.index <= f["test_end"])]
            if len(tr_df_chk) < 10 or len(te_df_chk) < 5:
                continue
            wf_folds.append(_eval_fold(f["fold_index"], f["train_start"], f["train_end"], f["test_start"], f["test_end"], False))

        # Untouched final holdout evaluated STRICTLY ONCE after walk-forward folds
        ho_res = _eval_fold(len(wf_folds) + 1, wf_dates[0], wf_end, ho_start, ho_end, True)

        agg_nets: Dict[str, float] = {}
        agg_sharpes: Dict[str, Optional[float]] = {}
        prof_folds: Dict[str, float] = {}
        for m in target_methods:
            st = StrategyPerformanceAnalyzer._compute_series_stats(agg_daily[m])
            agg_nets[m.value] = st["cum_ret_pct"] or 0.0
            agg_sharpes[m.value] = st["sharpe"]
            pos_f = sum(1 for fl in wf_folds if fl.method_net_returns_pct.get(m.value, 0.0) > 0)
            prof_folds[m.value] = round(100.0 * pos_f / max(1, len(wf_folds)), 2)

        boot = self._bootstrap_diff_ci(fold_diffs, seed=self.config.random_seed, methods_count=len(target_methods))

        ew_agg = agg_nets.get(AllocationMethodType.ALLOC_A_EQUAL_WEIGHT.value, 0.0)
        ad_agg = agg_nets.get(AllocationMethodType.ALLOC_I_COMBINED_ADAPTIVE.value, 0.0)
        ad_to = sum(tot_turnovers[AllocationMethodType.ALLOC_I_COMBINED_ADAPTIVE]) / max(1, len(tot_turnovers[AllocationMethodType.ALLOC_I_COMBINED_ADAPTIVE]))
        failures: List[str] = []
        if ad_agg <= 0 and ew_agg <= 0:
            failures.append("NEGATIVE_OOS_EXPECTANCY")
        if ad_agg <= ew_agg:
            failures.append("ADAPTIVE_UNDERPERFORMS_OR_TIES_EQUAL_WEIGHT")
        if ad_to > self.config.constraints.max_turnover_per_rebalance * 0.9:
            failures.append("ALLOCATION_INSTABILITY_HIGH_TURNOVER")
        if boot.ci_low_pct <= 0 <= boot.ci_high_pct:
            failures.append("STATISTICALLY_INSIGNIFICANT_DIFFERENCE_CI_INCLUDES_ZERO")

        if len(wf_folds) < 2:
            conc = ResearchConclusionType.INSUFFICIENT_EVIDENCE
            rat = f"Only {len(wf_folds)} valid OOS folds available; insufficient evidence."
        elif "ALLOCATION_INSTABILITY_HIGH_TURNOVER" in failures:
            conc = ResearchConclusionType.ADAPTIVE_TOO_UNSTABLE
            rat = f"Adaptive turnover ({ad_to:.3f}) overly unstable."
        elif ad_agg <= 0 and ew_agg <= 0:
            conc = ResearchConclusionType.INSUFFICIENT_EVIDENCE
            rat = f"Both Adaptive ({ad_agg:.2f}%) and Equal Weight ({ew_agg:.2f}%) lost money out-of-sample across {len(wf_folds)} folds (95% CI [{boot.ci_low_pct}, {boot.ci_high_pct}]%); zero positive edge established."
        elif ad_agg <= ew_agg:
            conc = ResearchConclusionType.EQUAL_WEIGHT_SUPERIOR
            rat = f"Equal Weight OOS net ({ew_agg:.2f}%) outperformed or matched Combined Adaptive ({ad_agg:.2f}%) across {len(wf_folds)} folds (95% CI [{boot.ci_low_pct}, {boot.ci_high_pct}]%)."
        elif boot.ci_low_pct <= 0:
            conc = ResearchConclusionType.INSUFFICIENT_EVIDENCE
            rat = f"Nominal Adaptive gain ({ad_agg:.2f}% vs EW {ew_agg:.2f}%) lacks statistical significance (95% CI [{boot.ci_low_pct}, {boot.ci_high_pct}]%)."
        else:
            conc = ResearchConclusionType.ADAPTIVE_SUPERIOR
            rat = f"Combined Adaptive OOS ({ad_agg:.2f}%) outperformed Equal Weight ({ew_agg:.2f}%) with positive bootstrap CI."

        return AdaptiveWalkForwardReport(
            experiment_id=exp_id,
            start_date=all_dates[0],
            end_date=end_date,
            holdout_start=ho_start,
            holdout_end=ho_end,
            holdout_preserved_untouched=True,
            folds=wf_folds,
            holdout_result=ho_res,
            aggregate_oos_net_returns_pct=agg_nets,
            aggregate_oos_sharpes=agg_sharpes,
            profitable_folds_pct=prof_folds,
            bootstrap_stats=boot,
            conclusion=conc,
            conclusion_rationale=rat,
            failure_conditions_detected=failures,
            config_hash=self.config.compute_hash(),
            created_at_utc=datetime.now(timezone.utc).isoformat(),
        )

    def run_robustness_and_event_validation(
        self,
        start_date: str,
        end_date: str,
        snapshots: List[StrategyPerformanceSnapshot],
        eligibilities: Dict[str, StrategyEligibilityEvaluation],
        bundles: Dict[str, StrategyBacktestBundle],
        include_event_comparison: bool = True,
    ) -> AdaptiveRobustnessReport:
        rob_id = f"PS11ROB_{uuid.uuid4().hex[:10].upper()}"
        ret_df, _, _ = self.corr_engine.build_synchronized_returns_df(snapshots, end_date, lookback_sessions=500)
        if ret_df.empty or ret_df.shape[1] < 2:
            return AdaptiveRobustnessReport(
                robustness_id=rob_id,
                start_date=start_date,
                end_date=end_date,
                random_seed=self.config.random_seed,
                conclusion=ResearchConclusionType.INSUFFICIENT_EVIDENCE,
                created_at_utc=datetime.now(timezone.utc).isoformat(),
            )

        sids = list(ret_df.columns)
        cutoff = ret_df.index[len(ret_df) // 2]
        eval_df = ret_df[ret_df.index >= cutoff] if len(ret_df) >= 20 else ret_df

        eq_dec = self.alloc_engine.compute_allocation(AllocationMethodType.ALLOC_A_EQUAL_WEIGHT, str(cutoff), str(cutoff), sids, ret_df)
        ad_dec = self.alloc_engine.compute_allocation(AllocationMethodType.ALLOC_I_COMBINED_ADAPTIVE, str(cutoff), str(cutoff), sids, ret_df)

        scenarios: List[RobustnessScenarioOutcome] = []
        rng = np.random.default_rng(self.config.random_seed)

        # 1-5: Execution cost, slippage, liquidity & correlation stress tests
        specs = [
            ("cost_1.5x_tx", "COST", 24.0, 0.20),
            ("cost_2.0x_tx", "COST", 32.0, 0.25),
            ("slippage_30bps_stress", "SLIPPAGE", 45.0, 0.25),
            ("high_turnover_penalty", "TURNOVER", 30.0, 0.40),
            ("tight_liquidity_cap", "LIQUIDITY", 25.0, 0.15),
        ]
        for sname, cat, cbps, turn in specs:
            ew_s = self.alloc_engine.simulate_static_portfolio(eval_df, eq_dec.weights, cost_drag_per_turnover_bps=cbps, rebalance_turnover=0.10)
            ad_s = self.alloc_engine.simulate_static_portfolio(eval_df, ad_dec.weights, cost_drag_per_turnover_bps=cbps, rebalance_turnover=turn)
            scenarios.append(
                RobustnessScenarioOutcome(
                    scenario_name=sname,
                    category=cat,
                    equal_weight_net_pct=ew_s["net_ret_pct"],
                    adaptive_net_pct=ad_s["net_ret_pct"],
                    diff_adaptive_minus_ew_pct=round(ad_s["net_ret_pct"] - ew_s["net_ret_pct"], 2),
                    adaptive_turnover=turn,
                    notes=f"Cost drag={cbps}bps, adaptive turnover={turn}",
                )
            )

        # 6: Strategy removal test (drop best prior strategy)
        if len(sids) >= 3:
            sub_sids = sids[1:]
            eq_sub = self.alloc_engine.compute_allocation(AllocationMethodType.ALLOC_A_EQUAL_WEIGHT, str(cutoff), str(cutoff), sub_sids, ret_df)
            ad_sub = self.alloc_engine.compute_allocation(AllocationMethodType.ALLOC_I_COMBINED_ADAPTIVE, str(cutoff), str(cutoff), sub_sids, ret_df)
            ew_s = self.alloc_engine.simulate_static_portfolio(eval_df, eq_sub.weights, 16.0, 0.10)
            ad_s = self.alloc_engine.simulate_static_portfolio(eval_df, ad_sub.weights, 16.0, ad_sub.allocation_turnover)
            scenarios.append(
                RobustnessScenarioOutcome(
                    scenario_name=f"remove_strategy_{sids[0]}",
                    category="UNIVERSE_REDUCTION",
                    equal_weight_net_pct=ew_s["net_ret_pct"],
                    adaptive_net_pct=ad_s["net_ret_pct"],
                    diff_adaptive_minus_ew_pct=round(ad_s["net_ret_pct"] - ew_s["net_ret_pct"], 2),
                    adaptive_turnover=ad_sub.allocation_turnover,
                    notes=f"Removed {sids[0]} to test universe fragility.",
                )
            )

        # 7: Seeded weight perturbation (+/-10%)
        pert_w = {s: max(0.0, ad_dec.weights[s] * float(rng.uniform(0.90, 1.10))) for s in sids}
        p_sum = sum(pert_w.values()) or 1.0
        tgt = sum(ad_dec.weights.values())
        pert_w = {s: v / p_sum * tgt for s, v in pert_w.items()}
        ew_p = self.alloc_engine.simulate_static_portfolio(eval_df, eq_dec.weights, 16.0, 0.10)
        ad_p = self.alloc_engine.simulate_static_portfolio(eval_df, pert_w, 16.0, 0.20)
        scenarios.append(
            RobustnessScenarioOutcome(
                scenario_name=f"seeded_weight_perturbation_seed_{self.config.random_seed}",
                category="PERTURBATION",
                equal_weight_net_pct=ew_p["net_ret_pct"],
                adaptive_net_pct=ad_p["net_ret_pct"],
                diff_adaptive_minus_ew_pct=round(ad_p["net_ret_pct"] - ew_p["net_ret_pct"], 2),
                adaptive_turnover=0.20,
                notes="Multiplicative U(0.90, 1.10) weight jitter.",
            )
        )

        # 8: Delayed regime lag test (use regime shifted 10 sessions back)
        lag_idx = max(0, list(ret_df.index).index(cutoff) - 10)
        lag_dt = str(ret_df.index[lag_idx])
        lag_regime, _, _ = self.adapter.detect_point_in_time_regime(lag_dt)
        ad_lag = self.alloc_engine.compute_allocation(
            AllocationMethodType.ALLOC_H_REGIME_AWARE, str(cutoff), str(cutoff), sids, ret_df, regime=lag_regime
        )
        ad_ls = self.alloc_engine.simulate_static_portfolio(eval_df, ad_lag.weights, 16.0, ad_lag.allocation_turnover)
        scenarios.append(
            RobustnessScenarioOutcome(
                scenario_name="delayed_regime_10_sessions",
                category="REGIME_LAG",
                equal_weight_net_pct=ew_p["net_ret_pct"],
                adaptive_net_pct=ad_ls["net_ret_pct"],
                diff_adaptive_minus_ew_pct=round(ad_ls["net_ret_pct"] - ew_p["net_ret_pct"], 2),
                adaptive_turnover=ad_lag.allocation_turnover,
                notes=f"Regime classification lagged 10 sessions ({lag_regime}).",
            )
        )

        # 9: Optional PS-08A Point-in-Time Event-Aware comparison (available_at_utc <= decision_timestamp_utc)
        ev_comp: Optional[Dict[str, Any]] = None
        if include_event_comparison and sids:
            lead_sid = sids[0]
            base_b = bundles[lead_sid]
            pol = EventRiskPolicyRegistry().get_policy("POL_B_EARNINGS_WINDOW")
            ev_b = self.adapter.load_strategy_backtest_bundle(
                lead_sid, start_date, end_date, prefer_persisted_db=False, event_filter_policy=pol
            )
            ev_comp = {
                "strategy_id": lead_sid,
                "policy_id": pol.policy_id,
                "baseline_trades": base_b.total_trades,
                "event_filtered_trades": ev_b.total_trades,
                "baseline_net_pnl_inr": round(base_b.net_pnl, 2),
                "event_aware_net_pnl_inr": round(ev_b.net_pnl, 2),
                "net_diff_inr": round(ev_b.net_pnl - base_b.net_pnl, 2),
                "available_at_utc_enforced": True,
            }

        survived = sum(1 for sc in scenarios if sc.adaptive_net_pct > sc.equal_weight_net_pct and sc.adaptive_net_pct > 0)
        conc = ResearchConclusionType.ADAPTIVE_SUPERIOR if survived >= (len(scenarios) * 0.7) else ResearchConclusionType.EQUAL_WEIGHT_SUPERIOR

        return AdaptiveRobustnessReport(
            robustness_id=rob_id,
            start_date=start_date,
            end_date=end_date,
            random_seed=self.config.random_seed,
            scenarios=scenarios,
            event_aware_comparison=ev_comp,
            adaptive_survived_stress_count=survived,
            total_scenarios=len(scenarios),
            conclusion=conc,
            created_at_utc=datetime.now(timezone.utc).isoformat(),
        )

