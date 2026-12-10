"""
Method C: Risk Parity Portfolio Optimizer for PS-09.
Minimizes sum_{i,j} (RC_i - RC_j)^2 subject to portfolio constraints.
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


class RiskParityOptimizer(BasePortfolioOptimizer):
    optimizer_type = OptimizerType.RISK_PARITY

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

        def _obj(w: np.ndarray) -> float:
            var = float(w.T @ sub_cov @ w)
            if var <= 1e-16:
                return 1e6
            sig = np.sqrt(var)
            rc = w * ((sub_cov @ w) / sig)
            target = sig / len(syms)
            return float(np.sum((rc - target) ** 2)) * 1e4

        w_arr, ok, msg, obj_val = self._solve_slsqp(syms, eligible, _obj)
        raw = {s: float(w_arr[i]) for i, s in enumerate(syms)}
        proj, p_notes = self.constraint_engine.project_weights(raw, eligible)
        warns = list(p_notes)
        status = SolverStatus.CONVERGED if ok else SolverStatus.FEASIBLE_APPROXIMATE
        if not ok:
            warns.append(f"SLSQP_NON_CONVERGENT:{msg}")

        res = self._finalize_result(
            proj,
            eligible,
            cov_res,
            status,
            converged=ok,
            objective_value=obj_val,
            expected_returns=expected_returns,
            warnings=warns,
        )
        # Do not claim exact risk parity if caps forced uneven risk shares
        if res.risk_contributions:
            shares = [r.pct_of_total_risk for r in res.risk_contributions]
            if shares and (max(shares) - min(shares)) > 8.0:
                res.warnings.append("APPROXIMATE_RISK_PARITY_DUE_TO_CAPS")
        return res

