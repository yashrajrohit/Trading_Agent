"""
Portfolio Risk Contribution, Volatility & Diversification Analyzer for PS-09.
Implements:
  sigma_p = sqrt(w^T Sigma w)
  MRC_i = (Sigma w)_i / sigma_p
  RC_i = w_i * MRC_i
with zero-volatility & degenerate-covariance guards.
"""

from typing import Dict, List, Optional
import numpy as np

from backend.portfolio_construction.schemas import (
    CovarianceMatrixResult,
    PortfolioCandidate,
    PortfolioRiskReport,
    PositionRiskContribution,
)


def compute_risk_contributions(
    weights: Dict[str, float],
    cov_res: CovarianceMatrixResult,
) -> tuple[float, Optional[float], List[PositionRiskContribution], List[str]]:
    warnings: List[str] = []
    if not weights or not cov_res.symbols:
        return 0.0, None, [], ["NO_POSITIONS_OR_COVARIANCE"]

    syms = cov_res.symbols
    cov = np.array(cov_res.covariance_matrix, dtype=float)
    w = np.array([max(0.0, float(weights.get(s, 0.0))) for s in syms], dtype=float)
    w_sum = float(w.sum())
    if w_sum <= 1e-12:
        return 0.0, None, [], ["ZERO_PORTFOLIO_WEIGHTS"]

    port_var = float(w.T @ cov @ w)
    if port_var <= 1e-14:
        warnings.append("ZERO_OR_DEGENERATE_PORTFOLIO_VARIANCE")
        items = [
            PositionRiskContribution(
                symbol=s,
                weight=round(float(w[i]), 6),
                volatility_annual_pct=cov_res.annualized_volatility_by_symbol.get(s),
            )
            for i, s in enumerate(syms)
            if w[i] > 0
        ]
        return 0.0, None, items, warnings

    sigma_p = float(np.sqrt(port_var))
    marginal = (cov @ w) / sigma_p
    component = w * marginal

    # Diversification Ratio DR(w) = (w^T sigma_vec) / sqrt(w^T Sigma w)
    indiv_vols = np.sqrt(np.maximum(np.diag(cov), 0.0))
    dr = round(float((w @ indiv_vols) / sigma_p), 4) if sigma_p > 0 else None

    items: List[PositionRiskContribution] = []
    for i, s in enumerate(syms):
        if w[i] <= 0:
            continue
        pct_risk = round(100.0 * float(component[i]) / sigma_p, 2) if sigma_p > 0 else 0.0
        items.append(
            PositionRiskContribution(
                symbol=s,
                weight=round(float(w[i]), 6),
                volatility_annual_pct=cov_res.annualized_volatility_by_symbol.get(s),
                marginal_risk_contribution=round(float(marginal[i]) * 100.0, 4),
                component_risk_contribution=round(float(component[i]) * 100.0, 4),
                pct_of_total_risk=pct_risk,
            )
        )
    items.sort(key=lambda x: x.pct_of_total_risk, reverse=True)
    return round(sigma_p * 100.0, 4), dr, items, warnings


def build_portfolio_risk_report(
    weights: Dict[str, float],
    cov_res: CovarianceMatrixResult,
    candidates: List[PortfolioCandidate],
) -> PortfolioRiskReport:
    vol_pct, dr, items, warnings = compute_risk_contributions(weights, cov_res)
    cand_map = {c.symbol.upper(): c for c in candidates}

    sec_w: Dict[str, float] = {}
    ind_w: Dict[str, float] = {}
    strat_w: Dict[str, float] = {}
    w_sq_sum = 0.0
    w_invested = sum(max(0.0, float(v)) for v in weights.values())

    for sym, w in weights.items():
        if w <= 0:
            continue
        norm_w = (w / w_invested) if w_invested > 0 else 0.0
        w_sq_sum += norm_w * norm_w
        c = cand_map.get(sym.upper())
        sec_k = (c.sector if (c and c.sector and not c.sector_is_missing) else "MISSING_SECTOR")
        ind_k = (c.industry if (c and c.industry and not c.industry_is_missing) else "MISSING_INDUSTRY")
        st_k = c.strategy_id if c else "UNKNOWN"
        sec_w[sec_k] = round(sec_w.get(sec_k, 0.0) + w * 100.0, 2)
        ind_w[ind_k] = round(ind_w.get(ind_k, 0.0) + w * 100.0, 2)
        strat_w[st_k] = round(strat_w.get(st_k, 0.0) + w * 100.0, 2)

    eff_n = round(1.0 / w_sq_sum, 2) if w_sq_sum > 0 else 0.0
    top_sym = items[0].symbol if items else None
    return PortfolioRiskReport(
        estimation_date=cov_res.estimation_date,
        portfolio_volatility_annual_pct=vol_pct,
        diversification_ratio=dr,
        effective_n_positions=eff_n,
        top_risk_contributor_symbol=top_sym,
        sector_weights_pct=sec_w,
        industry_weights_pct=ind_w,
        strategy_weights_pct=strat_w,
        position_risks=items,
        warnings=warnings,
    )

