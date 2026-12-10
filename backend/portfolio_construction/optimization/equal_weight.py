"""
Method A: Equal Weight Baseline Allocator for PS-09.
"""

from typing import Dict, List, Optional

from backend.portfolio_construction.enums import CandidateEligibilityStatus, OptimizerType, SolverStatus
from backend.portfolio_construction.optimization.base import BasePortfolioOptimizer
from backend.portfolio_construction.schemas import (
    CovarianceMatrixResult,
    OptimizerResult,
    PortfolioCandidate,
)


class EqualWeightOptimizer(BasePortfolioOptimizer):
    optimizer_type = OptimizerType.EQUAL_WEIGHT

    def optimize(
        self,
        candidates: List[PortfolioCandidate],
        cov_res: Optional[CovarianceMatrixResult] = None,
        expected_returns: Optional[Dict[str, float]] = None,
        force_fail: bool = False,
    ) -> OptimizerResult:
        eligible = sorted(
            [c for c in candidates if c.eligibility_status != CandidateEligibilityStatus.REJECTED],
            key=lambda c: c.symbol,
        )[: self.config.constraints.max_holdings]

        if force_fail:
            return self._finalize_result({}, candidates, cov_res, SolverStatus.FAILED, False, warnings=["FORCED_FAILURE"])

        conflicts = self.constraint_engine.precheck_feasibility(eligible)
        if conflicts:
            return self._finalize_result({}, candidates, cov_res, SolverStatus.INFEASIBLE, False, warnings=conflicts)

        raw = {c.symbol.upper(): 1.0 / len(eligible) for c in eligible}
        proj, p_notes = self.constraint_engine.project_weights(raw, eligible)
        return self._finalize_result(
            proj,
            eligible,
            cov_res,
            SolverStatus.CONVERGED if proj else SolverStatus.INFEASIBLE,
            converged=bool(proj),
            expected_returns=expected_returns,
            warnings=p_notes,
        )

