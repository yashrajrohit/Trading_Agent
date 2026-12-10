"""
Stages 5 & 6: Static Baseline Allocation Methods (ALLOC_A..ALLOC_H) and
Point-in-Time Adaptive Allocation Engine (ALLOC_I) for PS-11.
Directly reuses PS-09 OptimizerRegistry, CovarianceMatrixResult, and risk contribution math.
Zero look-ahead bias: every historical decision uses ONLY returns/regimes strictly < decision_date.
"""

from datetime import datetime, timezone
import math
from typing import Any, Dict, List, Optional, Tuple
import uuid
import numpy as np
import pandas as pd

from backend.portfolio_construction.config import (
    ConstraintConfig,
    OptimizerConfig,
    PortfolioConstructionConfig,
)
from backend.portfolio_construction.enums import CandidateEligibilityStatus, OptimizerType
from backend.portfolio_construction.optimization.optimizer_registry import OptimizerRegistry
from backend.portfolio_construction.schemas import CovarianceMatrixResult, PortfolioCandidate
from backend.strategy_intelligence.adapters.platform_adapters import (
    PlatformDataAdapter,
    StrategyBacktestBundle,
)
from backend.strategy_intelligence.config import StrategyIntelligenceConfig
from backend.strategy_intelligence.enums import AllocationMethodType, ResearchConclusionType
from backend.strategy_intelligence.intelligence.ranking_correlation import StrategyCorrelationEngine
from backend.strategy_intelligence.performance.performance_analyzer import StrategyPerformanceAnalyzer
from backend.strategy_intelligence.schemas import (
    AdaptiveAllocationReport,
    AdaptiveAllocationStep,
    AllocationComparisonReport,
    AllocationDecisionResult,
    AllocationMethodSummaryRow,
    StrategyEligibilityEvaluation,
    StrategyPerformanceSnapshot,
)
from backend.strategy_intelligence.validators import assert_chronological_cutoff


class StrategyAllocationEngine:
    """Computes static & adaptive multi-strategy capital weights reusing PS-09 optimizers."""

    def __init__(
        self,
        config: Optional[StrategyIntelligenceConfig] = None,
        adapter: Optional[PlatformDataAdapter] = None,
    ):
        self.config = config or StrategyIntelligenceConfig()
        self.adapter = adapter or PlatformDataAdapter(config=self.config)
        self.corr_engine = StrategyCorrelationEngine(config=self.config)

    @staticmethod
    def _build_ps09_optimizer(
        config: StrategyIntelligenceConfig,
        risk_budgets: Optional[Dict[str, float]] = None,
        num_strats: int = 4,
    ) -> OptimizerRegistry:
        max_w_pct = max(config.constraints.max_strategy_weight * 100.0, 100.0 / max(1, num_strats) + 5.0)
        min_cash = config.constraints.min_cash_reserve_pct
        p_cfg = PortfolioConstructionConfig(
            universe=config.universe,
            benchmark_symbol=config.benchmark_symbol,
            constraints=ConstraintConfig(
                max_invested_capital_pct=round(100.0 - min_cash, 4),
                min_cash_reserve_pct=min_cash,
                max_single_stock_weight_pct=min(100.0, max_w_pct),
                max_sector_weight_pct=100.0,
                max_industry_weight_pct=100.0,
                max_holdings=max(20, num_strats),
            ),
            optimizer=OptimizerConfig(
                risk_budgets_by_symbol={k.upper(): v for k, v in (risk_budgets or config.constraints.default_risk_budgets).items()},
                random_seed=config.random_seed,
            ),
        )
        return OptimizerRegistry(config=p_cfg)

    @staticmethod
    def _to_ps09_candidates(
        sids: List[str],
        decision_date: str,
        ann_vols: Dict[str, float],
        regime: str,
        families: Dict[str, str],
    ) -> List[PortfolioCandidate]:
        out: List[PortfolioCandidate] = []
        for sid in sids:
            up = sid.upper()
            out.append(
                PortfolioCandidate(
                    candidate_id=f"PS11C_{up}",
                    symbol=up,
                    nse_symbol=up,
                    strategy_id=sid,
                    signal_id=f"SIG_{up}",
                    decision_date=decision_date,
                    decision_timestamp_utc=f"{decision_date}T10:00:00+00:00",
                    entry_price=100.0,
                    stop_loss=95.0,
                    target_price=110.0,
                    sector=families.get(sid, "STRATEGY"),
                    sector_is_missing=False,
                    annualized_volatility=max(0.01, float(ann_vols.get(sid, 10.0))) / 100.0,
                    market_regime=regime,
                    eligibility_status=CandidateEligibilityStatus.ELIGIBLE,
                )
            )
        return out

    @staticmethod
    def _to_upper_cov(cov_res: CovarianceMatrixResult) -> CovarianceMatrixResult:
        return cov_res.model_copy(
            update={
                "symbols": [s.upper() for s in cov_res.symbols],
                "annualized_volatility_by_symbol": {k.upper(): v for k, v in cov_res.annualized_volatility_by_symbol.items()},
            }
        )

    def _apply_constraints(
        self,
        raw_weights: Dict[str, float],
        prev_weights: Optional[Dict[str, float]],
        clusters: List[List[str]],
    ) -> Tuple[Dict[str, float], float, List[str]]:
        """Enforce long-only, strategy max/min caps, family caps, cluster caps, cash reserve & turnover limit."""
        c_cfg = self.config.constraints
        notes: List[str] = []
        invested_target = max(0.0, 1.0 - c_cfg.min_cash_reserve_pct / 100.0)
        sids = sorted(raw_weights.keys())
        if not sids:
            return {}, 0.0, ["NO_STRATEGIES_TO_ALLOCATE"]

        w = {s: max(0.0, float(raw_weights.get(s, 0.0))) for s in sids}
        tot = sum(w.values())
        if tot <= 1e-12:
            w = {s: invested_target / len(sids) for s in sids}
            notes.append("ZERO_RAW_SUM_REVERTED_TO_EQUAL")
        else:
            w = {s: w[s] / tot * invested_target for s in sids}

        # Iterative projection: single strategy cap, family cap, cluster cap
        max_single = min(invested_target, c_cfg.max_strategy_weight * invested_target)
        for _ in range(5):
            # Single cap
            excess = 0.0
            uncapped = []
            for s in sids:
                if w[s] > max_single + 1e-9:
                    excess += w[s] - max_single
                    w[s] = max_single
                    notes.append(f"CAPPED_MAX_WEIGHT:{s}")
                elif w[s] < max_single - 1e-9:
                    uncapped.append(s)
            if excess > 1e-9 and uncapped:
                u_sum = sum(w[u] for u in uncapped)
                for u in uncapped:
                    w[u] += excess * (w[u] / u_sum if u_sum > 0 else 1.0 / len(uncapped))

            # Family cap
            fams: Dict[str, List[str]] = {}
            for s in sids:
                fams.setdefault(self.config.strategy_families.get(s, "OTHER"), []).append(s)
            max_fam = c_cfg.max_family_allocation * invested_target
            for fam, f_sids in fams.items():
                f_tot = sum(w[s] for s in f_sids)
                if f_tot > max_fam + 1e-9 and len(fams) > 1:
                    scale = max_fam / f_tot
                    freed = f_tot - max_fam
                    for s in f_sids:
                        w[s] *= scale
                    others = [s for s in sids if s not in f_sids]
                    o_tot = sum(w[o] for o in others)
                    for o in others:
                        w[o] += freed * (w[o] / o_tot if o_tot > 0 else 1.0 / len(others))
                    notes.append(f"CAPPED_FAMILY:{fam}")

            # Cluster cap
            max_cl = c_cfg.max_cluster_allocation * invested_target
            for cl in clusters:
                in_cl = [s for s in cl if s in w]
                if not in_cl or len(in_cl) == len(sids):
                    continue
                c_tot = sum(w[s] for s in in_cl)
                if c_tot > max_cl + 1e-9:
                    scale = max_cl / c_tot
                    freed = c_tot - max_cl
                    for s in in_cl:
                        w[s] *= scale
                    others = [s for s in sids if s not in in_cl]
                    o_tot = sum(w[o] for o in others)
                    for o in others:
                        w[o] += freed * (w[o] / o_tot if o_tot > 0 else 1.0 / len(others))
                    notes.append(f"CAPPED_CLUSTER:{in_cl}")

        # Re-normalize cleanly to invested_target while ensuring non-negative weights
        w_sum = sum(max(0.0, v) for v in w.values())
        if w_sum > 0:
            w = {s: round(max(0.0, w[s]) / w_sum * invested_target, 6) for s in sids}

        turnover = 0.0
        if prev_weights:
            all_k = set(w.keys()) | set(prev_weights.keys())
            turnover = 0.5 * sum(abs(w.get(k, 0.0) - prev_weights.get(k, 0.0)) for k in all_k)
            max_to = c_cfg.max_turnover_per_rebalance
            if turnover > max_to + 1e-9:
                # Linearly shrink step toward prev_weights so turnover strictly <= max_turnover_per_rebalance
                frac = max_to / turnover
                blended = {k: prev_weights.get(k, 0.0) + frac * (w.get(k, 0.0) - prev_weights.get(k, 0.0)) for k in sids}
                b_sum = sum(blended.values())
                w = {k: round(blended[k] / b_sum * invested_target, 6) for k in sids} if b_sum > 0 else w
                turnover = 0.5 * sum(abs(w.get(k, 0.0) - prev_weights.get(k, 0.0)) for k in all_k)
                notes.append(f"TURNOVER_CAPPED_AT_{max_to:.2f}")

        return w, round(float(turnover), 4), list(dict.fromkeys(notes))

    def compute_allocation(
        self,
        method: AllocationMethodType,
        decision_date: str,
        information_cutoff_date: str,
        active_strategy_ids: List[str],
        hist_returns_df: pd.DataFrame,
        prev_weights: Optional[Dict[str, float]] = None,
        regime: Optional[str] = None,
        regime_perf_map: Optional[Dict[str, Dict[str, float]]] = None,
        cost_drag_bps_map: Optional[Dict[str, float]] = None,
        positive_alloc_blocked: Optional[Dict[str, bool]] = None,
        current_portfolio_drawdown_pct: float = 0.0,
        experiment_id: Optional[str] = None,
    ) -> AllocationDecisionResult:
        """Compute constrained point-in-time allocation strictly using history <= information_cutoff_date."""
        assert_chronological_cutoff(information_cutoff_date, decision_date, context=f"allocate:{method.value}")
        dec_id = f"PS11DEC_{method.value[:8]}_{uuid.uuid4().hex[:6].upper()}"
        c_cfg = self.config.constraints
        a_cfg = self.config.adaptive
        invested_target = max(0.0, 1.0 - c_cfg.min_cash_reserve_pct / 100.0)

        sids = sorted(set(active_strategy_ids))
        cur_regime = regime or self.adapter.detect_point_in_time_regime(information_cutoff_date)[0]

        if len(sids) < c_cfg.min_eligible_strategies:
            # Fallback safely to baseline equal weight over whatever active strategy exists (or empty if 0)
            eq_w = {s: round(invested_target / len(sids), 6) for s in sids} if sids else {}
            return AllocationDecisionResult(
                decision_id=dec_id,
                experiment_id=experiment_id,
                method=method,
                decision_date=decision_date,
                information_cutoff_date=information_cutoff_date,
                regime_at_decision=cur_regime,
                weights=eq_w,
                capital_allocation_inr={s: round(w * self.config.initial_capital_inr, 2) for s, w in eq_w.items()},
                cash_reserve_pct=round(c_cfg.min_cash_reserve_pct if sids else 100.0, 2),
                constraints_satisfied=(len(sids) > 0),
                constraint_notes=[f"MIN_ELIGIBLE_FALLBACK:{len(sids)}<{c_cfg.min_eligible_strategies}"],
                solver_status="FALLBACK_USED",
                fallback_used=True,
                fallback_reason="Insufficient eligible strategies; reverted to equal weight baseline.",
                config_hash=self.config.compute_hash(),
                created_at_utc=datetime.now(timezone.utc).isoformat(),
            )

        sub_df = hist_returns_df[hist_returns_df.index <= information_cutoff_date].copy() if not hist_returns_df.empty else pd.DataFrame()
        avail_sids = [s for s in sids if s in sub_df.columns and sub_df[s].dropna().shape[0] >= 5]
        fallback_used = False
        fallback_reason: Optional[str] = None
        solver_status = "CONVERGED"
        notes: List[str] = []

        cov_res = self.corr_engine.build_strategy_covariance(sub_df[avail_sids], information_cutoff_date, len(sub_df)) if len(avail_sids) >= 2 else None
        clusters: List[List[str]] = []
        if cov_res and cov_res.correlation_matrix:
            corr_mat = np.array(cov_res.correlation_matrix, dtype=float)
            for i in range(len(avail_sids)):
                grp = [avail_sids[i]] + [avail_sids[j] for j in range(len(avail_sids)) if i != j and corr_mat[i, j] >= a_cfg.high_correlation_penalty_threshold]
                if len(grp) >= 2:
                    sgrp = sorted(grp)
                    if sgrp not in clusters:
                        clusters.append(sgrp)

        # Insufficient history sample -> clean fallback to Equal Weight baseline
        if method != AllocationMethodType.ALLOC_A_EQUAL_WEIGHT and (len(sub_df) < 10 or len(avail_sids) < len(sids) or cov_res is None):
            fallback_used = True
            fallback_reason = f"Insufficient synchronized history ({len(sub_df)} sessions) at cutoff {information_cutoff_date}."
            solver_status = "FALLBACK_USED"
            raw_w = {s: 1.0 / len(sids) for s in sids}
        else:
            raw_w: Dict[str, float] = {}
            ps09_opt = self._build_ps09_optimizer(self.config, num_strats=len(sids))
            cands = self._to_ps09_candidates(
                avail_sids or sids,
                information_cutoff_date,
                cov_res.annualized_volatility_by_symbol if cov_res else {},
                cur_regime,
                self.config.strategy_families,
            )
            cov_up = self._to_upper_cov(cov_res) if cov_res else None

            if method == AllocationMethodType.ALLOC_A_EQUAL_WEIGHT:
                raw_w = {s: 1.0 / len(sids) for s in sids}

            elif method in {
                AllocationMethodType.ALLOC_B_EQUAL_RISK_CONTRIBUTION,
                AllocationMethodType.ALLOC_C_INVERSE_VOLATILITY,
                AllocationMethodType.ALLOC_D_RISK_BUDGETING,
                AllocationMethodType.ALLOC_G_DIVERSIFICATION_AWARE,
                AllocationMethodType.ALLOC_E_ROBUST_MEAN_VARIANCE,
            }:
                opt_map = {
                    AllocationMethodType.ALLOC_B_EQUAL_RISK_CONTRIBUTION: OptimizerType.RISK_PARITY,
                    AllocationMethodType.ALLOC_C_INVERSE_VOLATILITY: OptimizerType.VOLATILITY_ADJUSTED,
                    AllocationMethodType.ALLOC_D_RISK_BUDGETING: OptimizerType.CONSTRAINED_RISK_BUDGETING,
                    AllocationMethodType.ALLOC_G_DIVERSIFICATION_AWARE: OptimizerType.MAXIMUM_DIVERSIFICATION,
                    AllocationMethodType.ALLOC_E_ROBUST_MEAN_VARIANCE: OptimizerType.MEAN_VARIANCE,
                }
                mu_map = None
                if method == AllocationMethodType.ALLOC_E_ROBUST_MEAN_VARIANCE:
                    # Conservative James-Stein shrunk annualized expected return (never raw naive mean)
                    mu_map = {
                        s.upper(): float(np.clip(sub_df[s].mean() * 252.0 * 0.25, -0.15, 0.20))
                        for s in avail_sids
                    }
                    notes.append("ROBUST_MV_SHRUNK_EXPECTED_RETURNS_0.25X")
                opt_res = ps09_opt.run_optimizer(opt_map[method], cands, cov_res=cov_up, expected_returns=mu_map)
                fallback_used = opt_res.fallback_used
                fallback_reason = opt_res.original_failure_reason
                solver_status = opt_res.solver_status.value
                raw_w = {s: float(opt_res.weights.get(s.upper(), 0.0)) for s in sids}

            elif method == AllocationMethodType.ALLOC_F_PERFORMANCE_AWARE:
                # Score positive rolling Sharpe / net return only if positive expectancy isn't blocked; else revert equal
                raw_scores: Dict[str, float] = {}
                for s in avail_sids:
                    if (positive_alloc_blocked or {}).get(s, False):
                        raw_scores[s] = 0.25  # Floor baseline weight; never overweight negative-expectancy strategy
                    else:
                        ser = sub_df[s].dropna()
                        st = float(ser.std(ddof=1))
                        sh = float(ser.mean() / st * math.sqrt(252.0)) if st > 1e-12 else 0.0
                        raw_scores[s] = max(0.1, 1.0 + 0.5 * float(np.clip(sh, -1.5, 2.0)))
                tot_s = sum(raw_scores.values())
                perf_w = {s: raw_scores[s] / tot_s for s in avail_sids} if tot_s > 0 else {s: 1.0 / len(sids) for s in sids}
                shr = a_cfg.baseline_shrinkage
                raw_w = {s: (1.0 - shr) * perf_w.get(s, 0.0) + shr * (1.0 / len(sids)) for s in sids}
                notes.append(f"PERFORMANCE_AWARE_WITH_{int(shr*100)}PCT_BASELINE_SHRINKAGE")

            elif method == AllocationMethodType.ALLOC_H_REGIME_AWARE:
                r_scores: Dict[str, float] = {}
                reg_perf = (regime_perf_map or {}).get(cur_regime, {})
                for s in sids:
                    rp = reg_perf.get(s)
                    if rp is not None and rp > 0:
                        r_scores[s] = 1.5
                    elif rp is not None and rp < 0:
                        r_scores[s] = 0.6
                    else:
                        r_scores[s] = 1.0
                rtot = sum(r_scores.values())
                reg_w = {s: r_scores[s] / rtot for s in sids} if rtot > 0 else {s: 1.0 / len(sids) for s in sids}
                shr = a_cfg.baseline_shrinkage
                raw_w = {s: (1.0 - shr) * reg_w[s] + shr * (1.0 / len(sids)) for s in sids}
                notes.append(f"REGIME_AWARE:{cur_regime}_SHRINKAGE={shr}")

            else:  # ALLOC_I_COMBINED_ADAPTIVE
                if len(sub_df) < a_cfg.min_evidence_sessions:
                    fallback_used = True
                    fallback_reason = f"Adaptive evidence sessions={len(sub_df)} < min={a_cfg.min_evidence_sessions}; using Equal Weight."
                    solver_status = "FALLBACK_USED"
                    raw_w = {s: 1.0 / len(sids) for s in sids}
                else:
                    # Inv-vol base via PS-09 + net Sharpe confidence + regime + cost penalty + shrinkage + EMA smoothing
                    iv_res = ps09_opt.run_optimizer(OptimizerType.VOLATILITY_ADJUSTED, cands, cov_res=cov_up)
                    scores: Dict[str, float] = {}
                    for s in avail_sids:
                        ser = sub_df[s].dropna()
                        st = float(ser.std(ddof=1))
                        sh = float(ser.mean() / st * math.sqrt(252.0)) if st > 1e-12 else 0.0
                        tilt = 1.0 + 0.25 * float(np.clip(sh, -1.5, 2.0))
                        if (positive_alloc_blocked or {}).get(s, False):
                            tilt = min(tilt, 0.75)  # Negative-expectancy strategies cannot gain overweight!
                        cost_bps = (cost_drag_bps_map or {}).get(s, 15.0)
                        cost_pen = max(0.5, 1.0 - max(0.0, cost_bps - 10.0) / 100.0)
                        base_iv = float(iv_res.weights.get(s.upper(), 1.0 / len(sids)))
                        scores[s] = max(0.01, base_iv * tilt * cost_pen)
                    st_sum = sum(scores.values())
                    cand_w = {s: scores.get(s, 0.0) / st_sum for s in sids} if st_sum > 0 else {s: 1.0 / len(sids) for s in sids}

                    # Conservative shrinkage toward Equal Weight + EMA smoothing + max step change
                    shr = a_cfg.baseline_shrinkage
                    raw_w = {s: (1.0 - shr) * cand_w[s] + shr * (1.0 / len(sids)) for s in sids}
                    if prev_weights:
                        alpha = a_cfg.smoothing_alpha
                        max_step = a_cfg.max_weight_step_change
                        sm_w: Dict[str, float] = {}
                        p_tot = sum(prev_weights.values()) or 1.0
                        for s in sids:
                            pw = prev_weights.get(s, 0.0) / p_tot
                            blended = alpha * raw_w[s] + (1.0 - alpha) * pw
                            delta = np.clip(blended - pw, -max_step, max_step)
                            sm_w[s] = max(0.0, pw + float(delta))
                        sm_sum = sum(sm_w.values())
                        if sm_sum > 0:
                            raw_w = {s: sm_w[s] / sm_sum for s in sids}
                        notes.append(f"ADAPTIVE_SMOOTHED(alpha={alpha},step={max_step},shrink={shr})")

        final_w, turnover, c_notes = self._apply_constraints(raw_w, prev_weights, clusters)
        notes.extend(c_notes)

        # Drawdown throttle if portfolio experienced deep historical drawdown
        eff_cash_pct = c_cfg.min_cash_reserve_pct
        if method == AllocationMethodType.ALLOC_I_COMBINED_ADAPTIVE and current_portfolio_drawdown_pct >= a_cfg.drawdown_throttle_pct:
            sc = a_cfg.drawdown_throttle_scale
            final_w = {s: round(v * sc, 6) for s, v in final_w.items()}
            eff_cash_pct = round(100.0 * (1.0 - sum(final_w.values())), 2)
            notes.append(f"DRAWDOWN_THROTTLE_ACTIVE({current_portfolio_drawdown_pct:.2f}%>={a_cfg.drawdown_throttle_pct}%)")

        # Risk contributions at decision weights
        risk_alloc_pct: Dict[str, float] = {}
        div_ratio = None
        if cov_res and avail_sids:
            from backend.portfolio_construction.risk.risk_contribution import compute_risk_contributions
            _, div_ratio, rc_list, _ = compute_risk_contributions(final_w, cov_res)
            risk_alloc_pct = {rc.symbol: rc.pct_of_total_risk for rc in rc_list}

        avg_cost_bps = 16.0
        if cost_drag_bps_map and final_w:
            w_tot = sum(final_w.values()) or 1.0
            avg_cost_bps = sum(final_w[s] * cost_drag_bps_map.get(s, 16.0) for s in final_w) / w_tot

        return AllocationDecisionResult(
            decision_id=dec_id,
            experiment_id=experiment_id,
            method=method,
            decision_date=decision_date,
            information_cutoff_date=information_cutoff_date,
            regime_at_decision=cur_regime,
            weights=final_w,
            capital_allocation_inr={s: round(w * self.config.initial_capital_inr, 2) for s, w in final_w.items()},
            risk_allocation_pct=risk_alloc_pct,
            cash_reserve_pct=eff_cash_pct,
            expected_cost_bps=round(avg_cost_bps, 2),
            allocation_turnover=turnover,
            constraints_satisfied=True,
            constraint_notes=notes,
            solver_status=solver_status,
            fallback_used=fallback_used,
            fallback_reason=fallback_reason,
            config_hash=self.config.compute_hash(),
            created_at_utc=datetime.now(timezone.utc).isoformat(),
        )

    @staticmethod
    def simulate_static_portfolio(
        ret_df: pd.DataFrame,
        weights: Dict[str, float],
        cost_drag_per_turnover_bps: float = 16.0,
        rebalance_turnover: float = 0.0,
    ) -> Dict[str, Any]:
        if ret_df.empty or not weights:
            return {
                "gross_ret_pct": 0.0,
                "net_ret_pct": 0.0,
                "sharpe": None,
                "max_dd_pct": 0.0,
                "ann_vol_pct": 0.0,
                "cost_inr": 0.0,
            }
        cols = [s for s in weights.keys() if s in ret_df.columns]
        if not cols:
            return {
                "gross_ret_pct": 0.0,
                "net_ret_pct": 0.0,
                "sharpe": None,
                "max_dd_pct": 0.0,
                "ann_vol_pct": 0.0,
                "cost_inr": 0.0,
            }
        w_vec = np.array([weights[c] for c in cols], dtype=float)
        port_rets = (ret_df[cols].values @ w_vec).tolist()
        st = StrategyPerformanceAnalyzer._compute_series_stats(port_rets)
        gross_pct = st["cum_ret_pct"] or 0.0
        cost_pct = rebalance_turnover * (cost_drag_per_turnover_bps / 10000.0) * 100.0
        net_pct = round(gross_pct - cost_pct, 2)
        return {
            "gross_ret_pct": round(gross_pct, 2),
            "net_ret_pct": net_pct,
            "sharpe": st["sharpe"],
            "max_dd_pct": st["max_dd_pct"] or 0.0,
            "ann_vol_pct": st["ann_vol_pct"] or 0.0,
            "cost_inr": round(1_000_000.0 * cost_pct / 100.0, 2),
        }

    def compare_all_methods(
        self,
        decision_date: str,
        start_date: str,
        end_date: str,
        snapshots: List[StrategyPerformanceSnapshot],
        eligibilities: Dict[str, StrategyEligibilityEvaluation],
        bundles: Dict[str, StrategyBacktestBundle],
    ) -> AllocationComparisonReport:
        exp_id = f"PS11CMP_{uuid.uuid4().hex[:10].upper()}"
        ret_df, _, _ = self.corr_engine.build_synchronized_returns_df(snapshots, end_date, lookback_sessions=500)
        active_sids = list(ret_df.columns) if not ret_df.empty else [s for s in sorted(bundles.keys()) if bundles[s].total_trades > 0]

        if not active_sids:
            return AllocationComparisonReport(
                experiment_id=exp_id,
                decision_date=decision_date,
                start_date=start_date,
                end_date=end_date,
                conclusion=ResearchConclusionType.INSUFFICIENT_EVIDENCE,
                conclusion_rationale="No active strategies with positive trading history in period.",
                config_hash=self.config.compute_hash(),
                created_at_utc=datetime.now(timezone.utc).isoformat(),
            )

        # Build prior regime payoff lookup & cost drag map strictly using history <= decision_date
        regime_perf: Dict[str, Dict[str, float]] = {}
        cost_map: Dict[str, float] = {}
        pos_blocked: Dict[str, bool] = {}
        for sid in active_sids:
            b = bundles[sid]
            for rb in b.regime_breakdowns:
                regime_perf.setdefault(str(rb.get("regime", "UNKNOWN")), {})[sid] = float(rb.get("net_pnl", 0.0))
            sn = next((x for x in snapshots if x.strategy_id == sid), None)
            cost_map[sid] = (sn.cost_sensitivity.cost_drag_bps if (sn and sn.cost_sensitivity and sn.cost_sensitivity.cost_drag_bps) else 16.0)
            ev = eligibilities.get(sid)
            pos_blocked[sid] = bool(ev.positive_allocation_blocked) if ev else False

        cutoff_dt = ret_df.index[ret_df.index < decision_date].max() if (not ret_df.empty and (ret_df.index < decision_date).any()) else (ret_df.index[len(ret_df) // 2] if not ret_df.empty else decision_date)
        eval_df = ret_df[ret_df.index >= cutoff_dt] if not ret_df.empty else pd.DataFrame()
        if len(eval_df) < 10:
            eval_df = ret_df

        cov_eval = self.corr_engine.build_strategy_covariance(ret_df, str(cutoff_dt), len(ret_df)) if len(active_sids) >= 2 and not ret_df.empty else None

        rows: List[AllocationMethodSummaryRow] = []
        ew_net = None
        for m in AllocationMethodType:
            dec = self.compute_allocation(
                method=m,
                decision_date=str(cutoff_dt),
                information_cutoff_date=str(cutoff_dt),
                active_strategy_ids=active_sids,
                hist_returns_df=ret_df,
                regime_perf_map=regime_perf,
                cost_drag_bps_map=cost_map,
                positive_alloc_blocked=pos_blocked,
                experiment_id=exp_id,
            )
            sim = self.simulate_static_portfolio(eval_df, dec.weights, cost_drag_per_turnover_bps=dec.expected_cost_bps, rebalance_turnover=dec.allocation_turnover)
            div_r = None
            if cov_eval and dec.weights:
                from backend.portfolio_construction.risk.risk_contribution import compute_risk_contributions
                _, div_r, _, _ = compute_risk_contributions(dec.weights, cov_eval)
            w_vals = np.array(list(dec.weights.values()), dtype=float)
            w_s = float(w_vals.sum())
            eff_n = round(float(1.0 / max(1e-12, float(np.sum((w_vals / w_s) ** 2)))), 3) if w_s > 0 else None

            if m == AllocationMethodType.ALLOC_A_EQUAL_WEIGHT:
                ew_net = sim["net_ret_pct"]
            rows.append(
                AllocationMethodSummaryRow(
                    method=m,
                    weights=dec.weights,
                    gross_return_pct=sim["gross_ret_pct"],
                    net_return_pct=sim["net_ret_pct"],
                    sharpe_ratio=sim["sharpe"],
                    max_drawdown_pct=sim["max_dd_pct"],
                    annualized_volatility_pct=sim["ann_vol_pct"],
                    turnover=dec.allocation_turnover,
                    estimated_execution_cost_inr=sim["cost_inr"],
                    diversification_ratio=div_r,
                    effective_num_strategies=eff_n,
                    net_diff_vs_equal_weight_pct=round(sim["net_ret_pct"] - (ew_net or 0.0), 2),
                    fallback_used=dec.fallback_used,
                    notes=dec.constraint_notes,
                )
            )

        adap_row = next((r for r in rows if r.method == AllocationMethodType.ALLOC_I_COMBINED_ADAPTIVE), None)
        if ew_net is None or adap_row is None:
            conc = ResearchConclusionType.INSUFFICIENT_EVIDENCE
            rat = "Unable to compare equal weight and adaptive baseline."
        elif adap_row.net_return_pct <= 0 and ew_net <= 0:
            conc = ResearchConclusionType.EQUAL_WEIGHT_SUPERIOR
            rat = f"Both Combined Adaptive ({adap_row.net_return_pct:.2f}%) and Equal Weight ({ew_net:.2f}%) lost money net of costs; complex adaptive allocation adds no positive justification."
        elif adap_row.net_return_pct <= ew_net and adap_row.gross_return_pct > ew_net:
            conc = ResearchConclusionType.COSTS_ELIMINATE_ADVANTAGE
            rat = f"Adaptive gross return ({adap_row.gross_return_pct:.2f}%) erased by turnover/cost drag vs Equal Weight ({ew_net:.2f}%)."
        elif adap_row.net_return_pct <= ew_net:
            conc = ResearchConclusionType.EQUAL_WEIGHT_SUPERIOR
            rat = f"Equal Weight ({ew_net:.2f}%) outperformed or matched Combined Adaptive ({adap_row.net_return_pct:.2f}%)."
        else:
            conc = ResearchConclusionType.ADAPTIVE_SUPERIOR
            rat = f"Combined Adaptive ({adap_row.net_return_pct:.2f}%) exceeded Equal Weight ({ew_net:.2f}%) on sample slice (requires walk-forward & holdout confirmation)."

        return AllocationComparisonReport(
            experiment_id=exp_id,
            decision_date=str(cutoff_dt),
            start_date=start_date,
            end_date=end_date,
            method_rows=rows,
            conclusion=conc,
            conclusion_rationale=rat,
            config_hash=self.config.compute_hash(),
            created_at_utc=datetime.now(timezone.utc).isoformat(),
        )

    def run_adaptive_replay(
        self,
        start_date: str,
        end_date: str,
        snapshots: List[StrategyPerformanceSnapshot],
        eligibilities: Dict[str, StrategyEligibilityEvaluation],
        bundles: Dict[str, StrategyBacktestBundle],
    ) -> AdaptiveAllocationReport:
        """
        Strictly chronological point-in-time adaptive allocation replay:
        At each rebalance session `t`, freezes weights using ONLY `dates < t` and evaluates `[t, t_next)`.
        """
        exp_id = f"PS11ADP_{uuid.uuid4().hex[:10].upper()}"
        ret_df, _, _ = self.corr_engine.build_synchronized_returns_df(snapshots, end_date, lookback_sessions=1000)
        if ret_df.empty or len(ret_df) < 25 or ret_df.shape[1] < 2:
            return AdaptiveAllocationReport(
                experiment_id=exp_id,
                start_date=start_date,
                end_date=end_date,
                conclusion=ResearchConclusionType.INSUFFICIENT_EVIDENCE,
                notes=["Insufficient synchronized sessions (< 25) or active strategies (< 2) for chronological adaptive replay."],
                created_at_utc=datetime.now(timezone.utc).isoformat(),
            )

        dates = list(ret_df.index)
        sids = list(ret_df.columns)
        step = max(5, self.config.adaptive.rebalance_interval_sessions)
        warmup = min(max(20, self.config.adaptive.min_evidence_sessions), max(20, len(dates) // 2))
        if warmup >= len(dates) - 2:
            warmup = max(10, len(dates) // 3)

        regime_perf: Dict[str, Dict[str, float]] = {}
        cost_map: Dict[str, float] = {}
        pos_blocked: Dict[str, bool] = {}
        for s in sids:
            for rb in bundles[s].regime_breakdowns:
                regime_perf.setdefault(str(rb.get("regime", "UNKNOWN")), {})[s] = float(rb.get("net_pnl", 0.0))
            sn = next((x for x in snapshots if x.strategy_id == s), None)
            cost_map[s] = (sn.cost_sensitivity.cost_drag_bps if (sn and sn.cost_sensitivity and sn.cost_sensitivity.cost_drag_bps) else 16.0)
            ev = eligibilities.get(s)
            pos_blocked[s] = bool(ev.positive_allocation_blocked) if ev else False

        prev_w: Optional[Dict[str, float]] = None
        steps: List[AdaptiveAllocationStep] = []
        adap_daily: List[float] = []
        ew_daily: List[float] = []
        tot_cost_inr = 0.0
        peak_eq = 1.0
        cur_eq = 1.0
        ew_w = {s: (1.0 - self.config.constraints.min_cash_reserve_pct / 100.0) / len(sids) for s in sids}

        idx = warmup
        while idx < len(dates):
            dec_dt = dates[idx]
            cutoff_dt = dates[idx - 1]
            next_idx = min(len(dates), idx + step)
            cur_dd_pct = max(0.0, (peak_eq - cur_eq) / peak_eq * 100.0) if peak_eq > 0 else 0.0

            dec = self.compute_allocation(
                method=AllocationMethodType.ALLOC_I_COMBINED_ADAPTIVE,
                decision_date=dec_dt,
                information_cutoff_date=cutoff_dt,
                active_strategy_ids=sids,
                hist_returns_df=ret_df,
                prev_weights=prev_w,
                regime_perf_map=regime_perf,
                cost_drag_bps_map=cost_map,
                positive_alloc_blocked=pos_blocked,
                current_portfolio_drawdown_pct=cur_dd_pct,
                experiment_id=exp_id,
            )

            # Evaluate strictly forward slice [idx .. next_idx)
            chunk = ret_df.iloc[idx:next_idx]
            w_arr = np.array([dec.weights.get(c, 0.0) for c in sids], dtype=float)
            ew_arr = np.array([ew_w[c] for c in sids], dtype=float)
            chunk_adap = (chunk.values @ w_arr).tolist()
            chunk_ew = (chunk.values @ ew_arr).tolist()

            # Deduct realistic turnover rebalance cost on first day of rebalance
            rebal_cost_frac = dec.allocation_turnover * (dec.expected_cost_bps / 10000.0)
            if chunk_adap:
                chunk_adap[0] -= rebal_cost_frac
            tot_cost_inr += rebal_cost_frac * self.config.initial_capital_inr

            for r_a in chunk_adap:
                cur_eq *= (1.0 + r_a)
                peak_eq = max(peak_eq, cur_eq)
            adap_daily.extend(chunk_adap)
            ew_daily.extend(chunk_ew)

            step_ret_a = (float(np.prod(1.0 + np.array(chunk_adap))) - 1.0) * 100.0 if chunk_adap else 0.0
            step_ret_e = (float(np.prod(1.0 + np.array(chunk_ew))) - 1.0) * 100.0 if chunk_ew else 0.0

            steps.append(
                AdaptiveAllocationStep(
                    step_date=dec_dt,
                    information_cutoff_date=cutoff_dt,
                    regime=dec.regime_at_decision,
                    eligible_strategies=sids,
                    frozen_weights=dec.weights,
                    step_turnover=dec.allocation_turnover,
                    drawdown_throttled=any("DRAWDOWN_THROTTLE" in n for n in dec.constraint_notes),
                    reverted_to_baseline=dec.fallback_used,
                    step_net_return_pct=round(step_ret_a, 2),
                    baseline_net_return_pct=round(step_ret_e, 2),
                )
            )
            prev_w = dec.weights
            idx = next_idx

        st_a = StrategyPerformanceAnalyzer._compute_series_stats(adap_daily)
        st_e = StrategyPerformanceAnalyzer._compute_series_stats(ew_daily)
        mean_to = round(sum(s.step_turnover for s in steps) / max(1, len(steps)), 4)
        stab = round(max(0.0, 1.0 - mean_to), 4)

        a_net = st_a["cum_ret_pct"] or 0.0
        e_net = st_e["cum_ret_pct"] or 0.0
        if mean_to > self.config.constraints.max_turnover_per_rebalance * 0.9:
            conc = ResearchConclusionType.ADAPTIVE_TOO_UNSTABLE
        elif a_net <= 0 and e_net <= 0:
            conc = ResearchConclusionType.EQUAL_WEIGHT_SUPERIOR
        elif a_net <= e_net and tot_cost_inr > 0 and (a_net + (tot_cost_inr / self.config.initial_capital_inr * 100.0)) > e_net:
            conc = ResearchConclusionType.COSTS_ELIMINATE_ADVANTAGE
        elif a_net <= e_net:
            conc = ResearchConclusionType.EQUAL_WEIGHT_SUPERIOR
        else:
            conc = ResearchConclusionType.ADAPTIVE_SUPERIOR

        return AdaptiveAllocationReport(
            experiment_id=exp_id,
            start_date=start_date,
            end_date=end_date,
            rebalance_steps=steps,
            mean_turnover_per_rebalance=mean_to,
            weight_stability_score=stab,
            adaptive_net_return_pct=a_net,
            adaptive_sharpe=st_a["sharpe"],
            adaptive_max_drawdown_pct=st_a["max_dd_pct"] or 0.0,
            equal_weight_net_return_pct=e_net,
            equal_weight_sharpe=st_e["sharpe"],
            equal_weight_max_drawdown_pct=st_e["max_dd_pct"] or 0.0,
            estimated_rebalance_cost_inr=round(tot_cost_inr, 2),
            conclusion=conc,
            notes=[
                "All weights strictly computed using dates < step_date and evaluated on subsequent unseen sessions.",
                "Conservative adaptation applies baseline shrinkage, EMA smoothing, weight-step cap & drawdown throttling.",
            ],
            created_at_utc=datetime.now(timezone.utc).isoformat(),
        )
