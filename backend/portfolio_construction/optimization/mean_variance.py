"""
Method D: Constrained Regularized Mean-Variance Optimizer for PS-09.
Objective: max (mu^T w - 0.5 * lambda * w^T Sigma w - gamma * ||w||^2)
"""

import math
from typing import Dict, List, Optional
import numpy as np

from backend.portfolio_construction.enums import CandidateEligibilityStatus, OptimizerType, SolverStatus
from backend.portfolio_construction.optimization.base import BasePortfolioOptimizer
from backend.portfolio_construction.schemas import (
    CovarianceMatrixResult,
    OptimizerResult,
    PortfolioCandidate,
)


class MeanVarianceOptimizer(BasePortfolioOptimizer):
    optimizer_type = OptimizerType.MEAN_VARIANCE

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

        warns: List[str] = ["EXPECTED_RETURN_ESTIMATES_ARE_UNCERTAIN"]
        if expected_returns:
            for k, val in expected_returns.items():
                if val is None or not math.isfinite(float(val)):
                    return self._finalize_result(
                        {}, eligible, cov_res, SolverStatus.FAILED, False, warnings=[f"INVALID_EXPECTED_RETURN:{k}"]
                    )
            mu_vec = np.array([float(expected_returns.get(s, 0.0)) for s in syms], dtype=float)
        else:
            # Neutral fallback mu when point-in-time return forecast is absent -> reduces cleanly to Min-Variance + Reg!
            mu_vec = np.zeros(len(syms), dtype=float)
            warns.append("NO_POINT_IN_TIME_MU_SUPPLIED_USING_ZERO_MIN_VARIANCE")

        idxs = [cov_sym_idx[s] for s in syms]
        sub_cov = np.array(cov_res.covariance_matrix, dtype=float)[np.ix_(idxs, idxs)]
        lam = self.config.optimizer.risk_aversion
        l2_reg = self.config.optimizer.l2_regularization

        def _obj(w: np.ndarray) -> float:
            ret_term = float(mu_vec @ w)
            risk_term = 0.5 * lam * float(w.T @ sub_cov @ w)
            reg_term = l2_reg * float(np.sum(w ** 2))
            return risk_term + reg_term - ret_term

        w_arr, ok, msg, obj_val = self._solve_slsqp(syms, eligible, _obj)
        raw = {s: float(w_arr[i]) for i, s in enumerate(syms)}
        proj, p_notes = self.constraint_engine.project_weights(raw, eligible)
        warns.extend(p_notes)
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

