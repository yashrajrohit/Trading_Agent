"""
Method E: Maximum Diversification Ratio Optimizer for PS-09.
Objective: max DR(w) = (w^T sigma) / sqrt(w^T Sigma w)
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


class MaximumDiversificationOptimizer(BasePortfolioOptimizer):
    optimizer_type = OptimizerType.MAXIMUM_DIVERSIFICATION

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
        sigmas = np.sqrt(np.maximum(np.diag(sub_cov), 1e-12))

        def _obj(w: np.ndarray) -> float:
            denom = np.sqrt(max(1e-16, float(w.T @ sub_cov @ w)))
            dr = float(w @ sigmas) / denom
            return -dr

        w_arr, ok, msg, obj_val = self._solve_slsqp(syms, eligible, _obj)
        raw = {s: float(w_arr[i]) for i, s in enumerate(syms)}
        proj, p_notes = self.constraint_engine.project_weights(raw, eligible)
        warns = list(p_notes)
        if not ok:
            warns.append(f"SLSQP_NON_CONVERGENT:{msg}")

        return self._finalize_result(
            proj,
            eligible,
            cov_res,
            SolverStatus.CONVERGED if ok else SolverStatus.FEASIBLE_APPROXIMATE,
            converged=ok,
            objective_value=-obj_val,
            expected_returns=expected_returns,
            warnings=warns,
        )

