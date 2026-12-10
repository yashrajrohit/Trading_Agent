"""
Method B: Inverse-Volatility Weighted Allocator (w_i proportional to 1 / sigma_i) for PS-09.
"""

from typing import Dict, List, Optional

from backend.portfolio_construction.enums import CandidateEligibilityStatus, OptimizerType, SolverStatus
from backend.portfolio_construction.optimization.base import BasePortfolioOptimizer
from backend.portfolio_construction.schemas import (
    CovarianceMatrixResult,
    OptimizerResult,
    PortfolioCandidate,
)


class VolatilityAdjustedOptimizer(BasePortfolioOptimizer):
    optimizer_type = OptimizerType.VOLATILITY_ADJUSTED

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
            return self._finalize_result({}, candidates, cov_res, SolverStatus.INFEASIBLE, False, warnings=conflicts)

        if cov_res is None or not cov_res.annualized_volatility_by_symbol:
            return self._finalize_result({}, eligible, cov_res, SolverStatus.FAILED, False, warnings=["MISSING_VOLATILITY_ESTIMATES"])

        inv_vols: Dict[str, float] = {}
        warns: List[str] = []
        for c in eligible:
            sym = c.symbol.upper()
            v = cov_res.annualized_volatility_by_symbol.get(sym)
            if v is None or v <= 1e-6:
                warns.append(f"MISSING_OR_ZERO_VOL:{sym}")
                continue
            inv_vols[sym] = 1.0 / (v / 100.0)

        if not inv_vols:
            return self._finalize_result({}, eligible, cov_res, SolverStatus.FAILED, False, warnings=warns + ["NO_VALID_VOLATILITY_SERIES"])

        tot = sum(inv_vols.values())
        raw = {s: val / tot for s, val in inv_vols.items()}
        proj, p_notes = self.constraint_engine.project_weights(raw, eligible)
        return self._finalize_result(
            proj,
            eligible,
            cov_res,
            SolverStatus.CONVERGED if proj else SolverStatus.INFEASIBLE,
            converged=bool(proj),
            expected_returns=expected_returns,
            warnings=warns + p_notes,
        )

