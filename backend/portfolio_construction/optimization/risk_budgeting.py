"""
Method F: Constrained Risk Budgeting Optimizer for PS-09.
Supports custom target risk budgets by symbol, sector/industry, or strategy,
falling back cleanly to equal budgets if unspecified, and validates budget normalization.
"""

from typing import Dict, List, Optional
import numpy as np

from backend.portfolio_construction.enums import CandidateEligibilityStatus, OptimizerType, SolverStatus
from backend.portfolio_construction.optimization.base import BasePortfolioOptimizer
from backend.portfolio_construction.schemas import (
    CovarianceMatrixResult,
    OptimizerResult,
    PortfolioCandidate,
)


class ConstrainedRiskBudgetingOptimizer(BasePortfolioOptimizer):
    optimizer_type = OptimizerType.CONSTRAINED_RISK_BUDGETING

    def _resolve_target_budgets(self, syms: List[str], candidates: List[PortfolioCandidate]) -> tuple[np.ndarray, List[str]]:
        o_cfg = self.config.optimizer
        cand_map = {c.symbol.upper(): c for c in candidates}
        warns: List[str] = []

        if o_cfg.risk_budgets_by_symbol:
            raw = np.array([max(0.0, float(o_cfg.risk_budgets_by_symbol.get(s, 0.0))) for s in syms], dtype=float)
            if raw.sum() <= 0:
                warns.append("INVALID_OR_ZERO_SYMBOL_RISK_BUDGETS_DEFAULTED_EQUAL")
                return np.full(len(syms), 1.0 / len(syms), dtype=float), warns
            return raw / raw.sum(), warns

        if o_cfg.risk_budgets_by_strategy:
            raw_list = []
            for s in syms:
                c = cand_map[s]
                raw_list.append(max(0.0, float(o_cfg.risk_budgets_by_strategy.get(c.strategy_id, 1.0))))
            raw = np.array(raw_list, dtype=float)
            if raw.sum() > 0:
                return raw / raw.sum(), warns

        if o_cfg.risk_budgets_by_sector:
            raw_list = []
            for s in syms:
                c = cand_map[s]
                gk = c.sector if (c.sector and not c.sector_is_missing) else (c.industry or "UNKNOWN")
                raw_list.append(max(0.0, float(o_cfg.risk_budgets_by_sector.get(gk, 1.0))))
            raw = np.array(raw_list, dtype=float)
            if raw.sum() > 0:
                return raw / raw.sum(), warns

        return np.full(len(syms), 1.0 / len(syms), dtype=float), warns

    def optimize(
        self,
        candidates: List[PortfolioCandidate],
        cov_res: Optional[CovarianceMatrixResult] = None,
        expected_returns: Optional[Dict[str, float]] = None,
        force_fail: bool = False,
    ) -> OptimizerResult:
        if force_fail:
            return self._finalize_result({}, candidates, cov_res, SolverStatus.FAILED, False, warnings=["FORCED_FAILURE"])

        eligible = sorted(
            [c for c in candidates if c.eligibility_status != CandidateEligibilityStatus.REJECTED],
            key=lambda c: c.symbol,
        )[: self.config.constraints.max_holdings]
        conflicts = self.constraint_engine.precheck_feasibility(eligible)
        if conflicts:
            return self._finalize_result({}, eligible, cov_res, SolverStatus.INFEASIBLE, False, warnings=conflicts)

        if cov_res is None or not cov_res.symbols or not cov_res.covariance_matrix:
            return self._finalize_result({}, eligible, cov_res, SolverStatus.FAILED, False, warnings=["MISSING_COVARIANCE_MATRIX"])

        cov_sym_idx = {s: i for i, s in enumerate(cov_res.symbols)}
        syms = [c.symbol.upper() for c in eligible if c.symbol.upper() in cov_sym_idx]
        if not syms:
            return self._finalize_result({}, eligible, cov_res, SolverStatus.FAILED, False, warnings=["NO_CANDIDATE_IN_COVARIANCE"])

        idxs = [cov_sym_idx[s] for s in syms]
        sub_cov = np.array(cov_res.covariance_matrix, dtype=float)[np.ix_(idxs, idxs)]
        budgets, b_warns = self._resolve_target_budgets(syms, eligible)

        def _obj(w: np.ndarray) -> float:
            var = float(w.T @ sub_cov @ w)
            if var <= 1e-16:
                return 1e6
            sig = np.sqrt(var)
            rc_share = (w * ((sub_cov @ w) / sig)) / sig
            return float(np.sum((rc_share - budgets) ** 2)) * 1e4

        w_arr, ok, msg, obj_val = self._solve_slsqp(syms, eligible, _obj)
        raw = {s: float(w_arr[i]) for i, s in enumerate(syms)}
        proj, p_notes = self.constraint_engine.project_weights(raw, eligible)
        warns = b_warns + p_notes
        if not ok:
            warns.append(f"SLSQP_NON_CONVERGENT:{msg}")

        return self._finalize_result(
            proj,
            eligible,
            cov_res,
            SolverStatus.CONVERGED if ok else SolverStatus.FEASIBLE_APPROXIMATE,
            converged=ok,
            objective_value=obj_val,
            expected_returns=expected_returns,
            warnings=warns,
        )

