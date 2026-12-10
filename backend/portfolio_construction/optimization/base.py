"""
Base Contract and Shared SciPy Constrained Solver Utilities for PS-09 Optimizers.
"""

from abc import ABC, abstractmethod
from typing import Dict, List, Optional, Tuple
import numpy as np
from scipy.optimize import minimize

from backend.portfolio_construction.config import PortfolioConstructionConfig
from backend.portfolio_construction.constraints.portfolio_constraints import PortfolioConstraintEngine
from backend.portfolio_construction.enums import OptimizerType, SolverStatus
from backend.portfolio_construction.risk.risk_contribution import compute_risk_contributions
from backend.portfolio_construction.schemas import (
    CovarianceMatrixResult,
    OptimizerResult,
    PortfolioCandidate,
)


class BasePortfolioOptimizer(ABC):
    optimizer_type: OptimizerType

    def __init__(self, config: Optional[PortfolioConstructionConfig] = None):
        self.config = config or PortfolioConstructionConfig()
        self.constraint_engine = PortfolioConstraintEngine(self.config)

    @abstractmethod
    def optimize(
        self,
        candidates: List[PortfolioCandidate],
        cov_res: Optional[CovarianceMatrixResult] = None,
        expected_returns: Optional[Dict[str, float]] = None,
        force_fail: bool = False,
    ) -> OptimizerResult:
        """Compute validated portfolio weights for eligible candidates."""

    def _finalize_result(
        self,
        weights: Dict[str, float],
        candidates: List[PortfolioCandidate],
        cov_res: Optional[CovarianceMatrixResult],
        solver_status: SolverStatus,
        converged: bool,
        objective_value: Optional[float] = None,
        expected_returns: Optional[Dict[str, float]] = None,
        warnings: Optional[List[str]] = None,
    ) -> OptimizerResult:
        warns = list(warnings or [])
        val_report = self.constraint_engine.validate(weights, candidates, cov_res=cov_res)
        if not val_report.is_feasible and solver_status == SolverStatus.CONVERGED:
            solver_status = SolverStatus.INFEASIBLE
            converged = False

        inv_w = sum(max(0.0, v) for v in weights.values())
        cash_w = round(max(0.0, 1.0 - inv_w), 6)

        port_vol = dr = None
        risk_contribs = []
        if cov_res is not None and cov_res.symbols and inv_w > 0:
            port_vol, dr, risk_contribs, rc_w = compute_risk_contributions(weights, cov_res)
            warns.extend(rc_w)

        exp_ret_pct = None
        if expected_returns and weights:
            exp_ret_pct = round(sum(weights.get(s, 0.0) * expected_returns.get(s, 0.0) for s in weights) * 100.0, 4)

        return OptimizerResult(
            optimizer_name=self.optimizer_type,
            optimizer_version=self.config.optimizer.optimizer_version,
            solver_status=solver_status,
            converged=converged,
            objective_value=round(float(objective_value), 8) if objective_value is not None else None,
            weights={k: round(float(v), 6) for k, v in weights.items() if v > 1e-7},
            cash_weight=cash_w,
            expected_return_annual_pct=exp_ret_pct,
            estimated_volatility_annual_pct=port_vol,
            diversification_ratio=dr,
            risk_contributions=risk_contribs,
            constraint_validation=val_report,
            warnings=list(dict.fromkeys(warns)),
        )

    def _solve_slsqp(
        self,
        symbols: List[str],
        candidates: List[PortfolioCandidate],
        objective_fn,
    ) -> Tuple[np.ndarray, bool, str, float]:
        """Solve long-only portfolio optimization subject to linear invested/stock/industry/sector caps."""
        n = len(symbols)
        c_cfg = self.config.constraints
        o_cfg = self.config.optimizer
        cand_map = {c.symbol.upper(): c for c in candidates}

        max_inv = min(c_cfg.max_invested_capital_pct / 100.0, 1.0 - c_cfg.min_cash_reserve_pct / 100.0)
        max_pos = c_cfg.max_single_stock_weight_pct / 100.0
        # Target invested mass equals min(max_inv, theoretical max without industry/stock breach)
        target_cap = min(max_inv, n * max_pos)
        bounds = [(0.0, max_pos) for _ in range(n)]

        ineq_cons = [{"type": "ineq", "fun": lambda w, cap=max_inv: cap - float(np.sum(w))}]
        # Prefer investing up to achievable constrained capacity when unconstrained
        # Industry caps
        ind_groups: Dict[str, List[int]] = {}
        sec_groups: Dict[str, List[int]] = {}
        for i, sym in enumerate(symbols):
            c = cand_map.get(sym.upper())
            if c and c.industry and not c.industry_is_missing:
                ind_groups.setdefault(c.industry, []).append(i)
            sec = self.constraint_engine._resolve_sector(c) if c else None
            if sec:
                sec_groups.setdefault(sec, []).append(i)

        max_ind = c_cfg.max_industry_weight_pct / 100.0
        max_sec = c_cfg.max_sector_weight_pct / 100.0
        for idxs in ind_groups.values():
            if len(idxs) * max_pos > max_ind:
                ineq_cons.append({"type": "ineq", "fun": lambda w, idx=idxs, cap=max_ind: cap - float(np.sum(w[idx]))})
        for idxs in sec_groups.values():
            if len(idxs) * max_pos > max_sec:
                ineq_cons.append({"type": "ineq", "fun": lambda w, idx=idxs, cap=max_sec: cap - float(np.sum(w[idx]))})

        # Seeded/deterministic feasible starting vector via projection
        init_raw = {s: max_inv / n for s in symbols}
        proj_init, _ = self.constraint_engine.project_weights(init_raw, candidates)
        x0 = np.array([proj_init.get(s, 0.0) for s in symbols], dtype=float)
        if x0.sum() <= 0:
            x0 = np.full(n, target_cap / n, dtype=float)

        # Require sum(w) == x0.sum() or <= max_inv? Use exact feasible achievable sum or allow cash!
        # Setting minimum invested >= 0.80 * x0.sum() prevents trivial w=0 zero-variance optimum
        min_invest_floor = float(x0.sum()) * 0.999
        ineq_cons.append({"type": "ineq", "fun": lambda w, fl=min_invest_floor: float(np.sum(w)) - fl})

        res = minimize(
            objective_fn,
            x0,
            method="SLSQP",
            bounds=bounds,
            constraints=ineq_cons,
            options={"maxiter": o_cfg.max_iterations, "ftol": o_cfg.tolerance, "disp": False},
        )
        return np.maximum(0.0, res.x), bool(res.success), str(res.message), float(res.fun)

