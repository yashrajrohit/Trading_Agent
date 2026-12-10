"""
Optimizer Registry & Safe Fallback Coordinator for PS-09 (Phase 5).
Never silently presents fallback weights as optimized weights: preserves
`fallback_used=True`, `fallback_from`, and `original_failure_reason`.
"""

from typing import Dict, List, Optional, Type

from backend.portfolio_construction.config import PortfolioConstructionConfig
from backend.portfolio_construction.enums import OptimizerType, SolverStatus
from backend.portfolio_construction.optimization.base import BasePortfolioOptimizer
from backend.portfolio_construction.optimization.equal_weight import EqualWeightOptimizer
from backend.portfolio_construction.optimization.maximum_diversification import MaximumDiversificationOptimizer
from backend.portfolio_construction.optimization.mean_variance import MeanVarianceOptimizer
from backend.portfolio_construction.optimization.risk_budgeting import ConstrainedRiskBudgetingOptimizer
from backend.portfolio_construction.optimization.risk_parity import RiskParityOptimizer
from backend.portfolio_construction.optimization.volatility_adjusted import VolatilityAdjustedOptimizer
from backend.portfolio_construction.schemas import (
    CovarianceMatrixResult,
    OptimizerResult,
    PortfolioCandidate,
)


class OptimizerRegistry:
    """Dispatches registered optimizers cleanly with explicit constraint & fallback handling."""

    _REGISTRY: Dict[OptimizerType, Type[BasePortfolioOptimizer]] = {
        OptimizerType.EQUAL_WEIGHT: EqualWeightOptimizer,
        OptimizerType.VOLATILITY_ADJUSTED: VolatilityAdjustedOptimizer,
        OptimizerType.RISK_PARITY: RiskParityOptimizer,
        OptimizerType.MEAN_VARIANCE: MeanVarianceOptimizer,
        OptimizerType.MAXIMUM_DIVERSIFICATION: MaximumDiversificationOptimizer,
        OptimizerType.CONSTRAINED_RISK_BUDGETING: ConstrainedRiskBudgetingOptimizer,
    }

    def __init__(self, config: Optional[PortfolioConstructionConfig] = None):
        self.config = config or PortfolioConstructionConfig()

    def list_optimizers(self) -> List[str]:
        return [opt.value for opt in self._REGISTRY]

    def run_optimizer(
        self,
        optimizer_type: OptimizerType,
        candidates: List[PortfolioCandidate],
        cov_res: Optional[CovarianceMatrixResult] = None,
        expected_returns: Optional[Dict[str, float]] = None,
        allow_fallback: bool = True,
        force_fail: bool = False,
    ) -> OptimizerResult:
        cls = self._REGISTRY.get(optimizer_type)
        if cls is None:
            raise ValueError(f"Unknown optimizer '{optimizer_type}'. Available: {self.list_optimizers()}")

        opt = cls(config=self.config)
        res = opt.optimize(candidates, cov_res=cov_res, expected_returns=expected_returns, force_fail=force_fail)

        if (
            res.solver_status in {SolverStatus.FAILED, SolverStatus.INFEASIBLE}
            or not res.constraint_validation.is_feasible
        ):
            fb_type = self.config.optimizer.fallback_optimizer
            if allow_fallback and optimizer_type != fb_type:
                reason = "; ".join(res.warnings or res.constraint_validation.conflicting_constraints or [res.solver_status.value])
                fb_cls = self._REGISTRY[fb_type]
                fb_res = fb_cls(config=self.config).optimize(candidates, cov_res=cov_res, expected_returns=expected_returns)
                if fb_res.constraint_validation.is_feasible and fb_res.weights:
                    fb_res.fallback_used = True
                    fb_res.fallback_from = optimizer_type
                    fb_res.original_failure_reason = reason
                    fb_res.solver_status = SolverStatus.FALLBACK_USED
                    fb_res.warnings.append(f"FALLBACK_USED_FROM_{optimizer_type.value}:{reason}")
                    return fb_res
                res.warnings.append(f"FALLBACK_{fb_type.value}_ALSO_INFEASIBLE")
        return res

