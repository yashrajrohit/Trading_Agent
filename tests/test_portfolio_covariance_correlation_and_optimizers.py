"""
PS-09 Tests: Return Calculation, Sample/EWMA/Ledoit-Wolf Covariance, Missing/Constant/Near-Singular
Guards, Pairwise Correlation Clusters, Risk Contribution (sigma_p, MRC, RC) & All 6 Optimizers + Fallback.
"""

import numpy as np
import pandas as pd
import pytest

from backend.portfolio_construction import (
    CovarianceMethod,
    OptimizerType,
    PortfolioCandidate,
    PortfolioConstructionConfig,
    ReturnMethod,
    SolverStatus,
)
from backend.portfolio_construction.optimization.optimizer_registry import OptimizerRegistry
from backend.portfolio_construction.risk.correlation import CorrelationAnalyzer
from backend.portfolio_construction.risk.covariance import PortfolioRiskEstimator
from backend.portfolio_construction.risk.risk_contribution import compute_risk_contributions


def _make_corr_prices():
    rng = np.random.default_rng(7)
    dates = pd.bdate_range("2026-01-01", periods=90)
    f1 = rng.normal(0.0005, 0.015, len(dates))
    # SYM_A and SYM_B nearly identical (~0.97 corr -> VERY_HIGH_CORRELATION_WARNING + cluster!)
    r_a = f1 + rng.normal(0.0, 0.002, len(dates))
    r_b = f1 + rng.normal(0.0, 0.002, len(dates))
    # SYM_C lower vol independent
    r_c = rng.normal(0.0003, 0.006, len(dates))
    # SYM_D higher vol independent
    r_d = rng.normal(0.0004, 0.025, len(dates))
    # SYM_CONST flat prices (zero variance!)
    r_const = np.zeros(len(dates))

    out = {}
    for name, rets in [("SYM_A.NS", r_a), ("SYM_B.NS", r_b), ("SYM_C.NS", r_c), ("SYM_D.NS", r_d), ("CONST.NS", r_const)]:
        px = 1000.0 * np.cumprod(1.0 + rets)
        out[name] = pd.DataFrame({
            "date": [d.strftime("%Y-%m-%d") for d in dates],
            "open": px, "high": px * 1.005, "low": px * 0.995, "close": px, "volume": [400_000] * len(dates),
        })
    return out, dates[-1].strftime("%Y-%m-%d")


def test_covariance_estimators_constant_series_and_correlation_clusters():
    pmap, est_dt = _make_corr_prices()
    cfg = PortfolioConstructionConfig()
    est = PortfolioRiskEstimator(config=cfg)

    syms = ["SYM_A.NS", "SYM_B.NS", "SYM_C.NS", "SYM_D.NS", "CONST.NS"]
    cov_lw = est.estimate_covariance(syms, est_dt, price_map=pmap, covariance_method=CovarianceMethod.LEDOIT_WOLF)
    cov_ew = est.estimate_covariance(syms, est_dt, price_map=pmap, covariance_method=CovarianceMethod.EWMA, return_method=ReturnMethod.LOG)
    cov_sp = est.estimate_covariance(syms, est_dt, price_map=pmap, covariance_method=CovarianceMethod.SAMPLE)

    assert cov_lw.is_positive_semidefinite is True
    assert cov_ew.is_positive_semidefinite is True
    assert cov_sp.is_positive_semidefinite is True
    assert any("CONSTANT_PRICE_SERIES_DETECTED" in w for w in cov_lw.warnings)

    # Determinism check
    cov_lw2 = est.estimate_covariance(syms, est_dt, price_map=pmap, covariance_method=CovarianceMethod.LEDOIT_WOLF)
    assert cov_lw.dataset_hash == cov_lw2.dataset_hash

    corr_rep = CorrelationAnalyzer(cfg).analyze(cov_lw)
    assert any(p.severity == "VERY_HIGH_CORRELATION_WARNING" and {p.symbol_a, p.symbol_b} == {"SYM_A.NS", "SYM_B.NS"} for p in corr_rep.highest_correlated_pairs)
    assert ["SYM_A.NS", "SYM_B.NS"] in corr_rep.highly_correlated_clusters


def test_all_six_optimizers_risk_contributions_and_explicit_fallback():
    pmap, est_dt = _make_corr_prices()
    syms = ["SYM_A.NS", "SYM_B.NS", "SYM_C.NS", "SYM_D.NS"]
    inds = ["Finance", "Finance", "IT", "Energy"]
    cands = [
        PortfolioCandidate(
            candidate_id=f"C_{i}", symbol=s, nse_symbol=s.replace(".NS", ""),
            strategy_id="trend_following", signal_id=f"S_{i}", decision_date=est_dt,
            decision_timestamp_utc=f"{est_dt}T10:30:00+00:00",
            entry_price=float(pmap[s]["close"].iloc[-1]), stop_loss=float(pmap[s]["close"].iloc[-1]) * 0.94,
            industry=inds[i], industry_is_missing=False, sector=None, sector_is_missing=True,
        )
        for i, s in enumerate(syms)
    ]

    cfg = PortfolioConstructionConfig()
    # Relax single-stock/industry caps slightly so 4 stocks can reach high invested weight for clean parity test
    cfg.constraints.max_single_stock_weight_pct = 40.0
    cfg.constraints.max_industry_weight_pct = 60.0
    cfg.optimizer.risk_budgets_by_symbol = {"SYM_A.NS": 0.25, "SYM_B.NS": 0.25, "SYM_C.NS": 0.25, "SYM_D.NS": 0.25}

    cov_res = PortfolioRiskEstimator(cfg).estimate_covariance(syms, est_dt, price_map=pmap)
    reg = OptimizerRegistry(cfg)
    mu = {"SYM_A.NS": 0.12, "SYM_B.NS": 0.12, "SYM_C.NS": 0.08, "SYM_D.NS": 0.15}

    for opt_t in OptimizerType:
        res = reg.run_optimizer(opt_t, cands, cov_res=cov_res, expected_returns=mu)
        assert res.constraint_validation.is_feasible, f"{opt_t} failed constraints: {res.constraint_validation.conflicting_constraints}"
        assert res.solver_status in {SolverStatus.CONVERGED, SolverStatus.FEASIBLE_APPROXIMATE}
        assert sum(res.weights.values()) <= 0.9501
        assert abs(sum(r.pct_of_total_risk for r in res.risk_contributions) - 100.0) < 0.5

    # Volatility adjusted gives higher weight to lowest-vol SYM_C vs highest-vol SYM_D
    va_res = reg.run_optimizer(OptimizerType.VOLATILITY_ADJUSTED, cands, cov_res=cov_res)
    assert va_res.weights["SYM_C.NS"] > va_res.weights["SYM_D.NS"]

    # Invalid NaN expected returns triggers fallback cleanly without hiding failure!
    bad_mu_res = reg.run_optimizer(OptimizerType.MEAN_VARIANCE, cands, cov_res=cov_res, expected_returns={"SYM_A.NS": float("nan")})
    assert bad_mu_res.fallback_used is True
    assert bad_mu_res.fallback_from == OptimizerType.MEAN_VARIANCE
    assert bad_mu_res.solver_status == SolverStatus.FALLBACK_USED
    assert "INVALID_EXPECTED_RETURN" in (bad_mu_res.original_failure_reason or "")
    assert bad_mu_res.constraint_validation.is_feasible

    # Explicit force_fail triggers EqualWeight fallback with full audit metadata
    forced = reg.run_optimizer(OptimizerType.RISK_PARITY, cands, cov_res=cov_res, force_fail=True)
    assert forced.fallback_used is True
    assert forced.optimizer_name == OptimizerType.EQUAL_WEIGHT
    assert "FORCED_FAILURE" in (forced.original_failure_reason or "")

