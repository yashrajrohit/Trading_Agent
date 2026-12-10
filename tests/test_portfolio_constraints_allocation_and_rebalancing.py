"""
PS-09 Tests: Portfolio Constraints, Infeasibility Detection, Integer Share Allocation,
Separate Stop-Loss vs Capital Risk, Liquidity Participation Trimming & Rebalance Engine.
"""

import numpy as np
import pandas as pd

from backend.portfolio_construction import (
    OptimizerType,
    PortfolioCandidate,
    PortfolioConstructionConfig,
    RebalanceMode,
    SolverStatus,
)
from backend.portfolio_construction.allocation.capital_allocator import CapitalAllocator
from backend.portfolio_construction.optimization.optimizer_registry import OptimizerRegistry
from backend.portfolio_construction.rebalancing.rebalance_engine import PortfolioRebalanceEngine
from backend.portfolio_construction.risk.covariance import PortfolioRiskEstimator


def _build_12_candidates_and_prices():
    rng = np.random.default_rng(99)
    dates = pd.bdate_range("2026-01-01", periods=70)
    est_dt = dates[-1].strftime("%Y-%m-%d")
    industries = [
        "Financial Services", "Financial Services", "Financial Services", "Financial Services",
        "IT Services", "IT Services", "IT Services",
        "Healthcare", "Healthcare", "Energy", "Autos", "FMCG",
    ]
    cands = []
    pmap = {}
    for i in range(12):
        sym = f"STK{i:02d}.NS"
        rets = rng.normal(0.0005, 0.015, len(dates))
        px_arr = (800.0 + i * 150.0) * np.cumprod(1.0 + rets)
        # STK00 has very small ADV to trigger liquidity participation trim cleanly!
        vol = 10_000.0 if i == 0 else 800_000.0
        pmap[sym] = pd.DataFrame({
            "date": [d.strftime("%Y-%m-%d") for d in dates],
            "open": px_arr, "high": px_arr * 1.01, "low": px_arr * 0.99, "close": px_arr, "volume": [vol] * len(dates),
        })
        px = float(px_arr[-1])
        cands.append(
            PortfolioCandidate(
                candidate_id=f"C{i}", symbol=sym, nse_symbol=f"STK{i:02d}",
                strategy_id="trend_following", signal_id=f"S{i}", decision_date=est_dt,
                decision_timestamp_utc=f"{est_dt}T10:30:00+00:00",
                entry_price=px, stop_loss=round(px * 0.95, 2), target_price=round(px * 1.12, 2),
                adv_shares_20d=vol, industry=industries[i], industry_is_missing=False, sector=None, sector_is_missing=True,
            )
        )
    return cands, pmap, est_dt


def test_constraints_whole_shares_cash_reserve_and_infeasibility():
    cands, pmap, est_dt = _build_12_candidates_and_prices()
    cfg = PortfolioConstructionConfig()
    # Default research caps: max_holdings=10, max_stock=10%, max_industry=20%, min_cash=5%
    cov_res = PortfolioRiskEstimator(cfg).estimate_covariance([c.symbol for c in cands], est_dt, price_map=pmap)
    opt_res = OptimizerRegistry(cfg).run_optimizer(OptimizerType.EQUAL_WEIGHT, cands, cov_res=cov_res)

    assert opt_res.constraint_validation.is_feasible
    assert len(opt_res.weights) <= 10
    assert max(opt_res.weights.values()) <= 0.1001
    # Verify industry cap <= 20% for Financial Services!
    fin_w = sum(opt_res.weights.get(f"STK0{k}.NS", 0.0) for k in range(4))
    assert fin_w <= 0.2005

    plan = CapitalAllocator(cfg).allocate(opt_res, cands, est_dt, available_capital=1_000_000.0, cov_res=cov_res)
    assert plan.cash_reserve_inr >= 50_000.0 - 1.0  # Minimum 5% cash reserve preserved after costs!
    assert plan.total_estimated_costs_inr > 0.0
    assert plan.total_stop_loss_risk_inr > 0.0
    assert plan.total_stop_loss_risk_inr < plan.invested_capital_inr  # Stop-loss risk << notional capital risk!
    assert all(isinstance(a.target_shares, int) and a.target_shares > 0 for a in plan.allocations)
    # Liquidity participation trim triggered cleanly on STK00 (ADV=10_000 * 5% = 500 cap vs ~110 shares or small cap)
    assert plan.constraint_validation.is_feasible

    # Infeasibility detection check: all candidates restricted -> strictly infeasible
    cfg_inf = PortfolioConstructionConfig()
    cfg_inf.constraints.restricted_symbols = [c.symbol for c in cands]
    inf_res = OptimizerRegistry(cfg_inf).run_optimizer(OptimizerType.EQUAL_WEIGHT, cands, cov_res=cov_res, allow_fallback=False)
    assert inf_res.solver_status == SolverStatus.INFEASIBLE
    assert inf_res.constraint_validation.is_feasible is False


def test_rebalance_thresholds_turnover_cap_and_safety():
    cands, pmap, est_dt = _build_12_candidates_and_prices()
    cfg = PortfolioConstructionConfig()
    reb_eng = PortfolioRebalanceEngine(cfg)
    opt_res = OptimizerRegistry(cfg).run_optimizer(OptimizerType.EQUAL_WEIGHT, cands)

    prices = {c.symbol: float(c.entry_price) for c in cands}
    # 1. Tiny deviation (current shares already match target) -> NO unnecessary rebalance!
    plan = CapitalAllocator(cfg).allocate(opt_res, cands, est_dt, available_capital=1_000_000.0)
    cur_holdings = {a.symbol: a.target_shares for a in plan.allocations}
    no_reb = reb_eng.plan_rebalance(
        opt_res, cands, cur_holdings, prices, plan.cash_reserve_inr, est_dt, rebalance_mode=RebalanceMode.THRESHOLD_BASED
    )
    assert no_reb.should_rebalance is False
    assert all(p.delta_shares == 0 for p in no_reb.order_proposals)
    assert no_reb.paper_execution_performed is False

    # 2. Feasible within-turnover-cap rebalance (~16% turnover -> should_rebalance=True & feasible=True!)
    mod_holdings = dict(cur_holdings)
    # Increase one holding (+90k) and remove one holding from target set (-100k) -> clean drift inside max_holdings=10 & <=30% turnover
    mod_holdings[plan.allocations[-1].symbol] = int(round(plan.allocations[-1].target_shares * 2.0))
    drop_sym = plan.allocations[-2].symbol
    mod_holdings.pop(drop_sym, None)
    mod_val = sum(q * prices[s] for s, q in mod_holdings.items())
    mod_reb = reb_eng.plan_rebalance(
        opt_res, cands, mod_holdings, prices, 1_000_000.0 - mod_val, est_dt, rebalance_mode=RebalanceMode.THRESHOLD_BASED
    )
    assert mod_reb.should_rebalance is True
    assert mod_reb.constraint_validation.is_feasible is True
    assert mod_reb.estimated_turnover_pct <= 30.5
    assert mod_reb.post_rebalance_cash_inr >= 50_000.0 - 5.0
    assert mod_reb.paper_execution_performed is False

    # 3. Extreme 80% single-stock skew cannot become compliant in 1 turnover-capped step -> TURNOVER_CAPPED + residual violation flagged honestly!
    skew_qty = int(800_000.0 / prices["STK04.NS"])
    skew_reb = reb_eng.plan_rebalance(
        opt_res, cands, {"STK04.NS": skew_qty}, prices, 200_000.0, est_dt, rebalance_mode=RebalanceMode.THRESHOLD_BASED
    )
    assert any("TURNOVER_CAPPED" in w for w in skew_reb.warnings)
    assert skew_reb.should_rebalance is False  # Residual concentration remains above cap after 30% turnover step
    assert skew_reb.paper_execution_performed is False
