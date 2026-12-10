"""
PS-09 Portfolio Execution Capacity & Rebalancing Cost Evaluator (PS-10 Phase 12).
Strictly read-only against PS-09 `PortfolioConstructionRepository` (never alters target weights).
"""

from datetime import datetime, timezone
import math
from typing import Dict, List, Optional
import uuid

from backend.backtesting.execution.slippage_model import SlippageModel
from backend.backtesting.execution.transaction_cost_model import TransactionCostModel
from backend.backtesting.schemas.execution_schema import OrderSide
from backend.data_engine.data_service import MarketDataService
from backend.execution_research.config import ExecutionResearchConfig
from backend.execution_research.enums import EvidenceSourceType
from backend.execution_research.liquidity.liquidity_analyzer import LiquidityAnalyzer
from backend.execution_research.market_impact.impact_models import MarketImpactEstimator
from backend.execution_research.schemas import PortfolioCapacityPosition, PortfolioCapacityReport
from backend.portfolio_construction.persistence.repository import PortfolioConstructionRepository
from backend.portfolio_construction.schemas import CapitalAllocationPlan


class PortfolioExecutionCapacityAnalyzer:
    """Evaluates liquidity bottlenecks, duration & all-in execution cost for PS-09 portfolios."""

    def __init__(
        self,
        config: Optional[ExecutionResearchConfig] = None,
        market_data_service: Optional[MarketDataService] = None,
        ps09_repository: Optional[PortfolioConstructionRepository] = None,
    ):
        self.config = config or ExecutionResearchConfig()
        self.mds = market_data_service or MarketDataService(active_universe=self.config.universe)
        self.ps09_repo = ps09_repository or PortfolioConstructionRepository()
        self.liq_analyzer = LiquidityAnalyzer(config=self.config, market_data_service=self.mds)
        self.impact_estimator = MarketImpactEstimator(config=self.config)
        self.cost_model = TransactionCostModel(self.config.transaction_cost)
        self.slippage_model = SlippageModel(self.config.slippage)

    def analyze_plan(
        self,
        plan: Optional[CapitalAllocationPlan] = None,
        ps09_run_id: Optional[str] = None,
    ) -> PortfolioCapacityReport:
        target_plan = plan or (
            self.ps09_repo.get_allocation_run(ps09_run_id)
            if ps09_run_id
            else self.ps09_repo.get_latest_allocation_run()
        )
        if target_plan is None:
            raise ValueError("No PS-09 CapitalAllocationPlan found to evaluate portfolio execution capacity.")

        dec_dt = target_plan.decision_date
        cap_rate = self.config.liquidity.default_safe_participation_pct / 100.0
        positions: List[PortfolioCapacityPosition] = []
        bottlenecks: List[str] = []
        tot_tx = tot_slip = tot_imp = 0.0
        max_days = 0.0
        portfolio_cap_candidates: List[float] = []

        for alloc in target_plan.allocations:
            liq = self.liq_analyzer.evaluate_symbol(alloc.symbol, dec_dt)
            adv_sh = liq.adv_shares
            adv_val = liq.adv_value_inr
            daily_vol_pct = (liq.annualized_price_vol_pct / 15.8745) if liq.annualized_price_vol_pct else 1.5

            q = alloc.target_shares
            px = alloc.entry_price
            _, _, sl, _ = self.slippage_model.apply_slippage(px, OrderSide.BUY, q, session_volume=adv_sh)
            cb = self.cost_model.calculate_costs(px, q, OrderSide.BUY, slippage_cost=sl)
            tx = cb.total_transaction_cost
            imp = self.impact_estimator.estimate(alloc.symbol, q, px, adv_sh, daily_vol_pct).estimated_impact_cost_inr or 0.0

            part_pct = round(100.0 * q / adv_sh, 4) if (adv_sh and adv_sh > 0) else None
            max_1d_sh = int(math.floor(adv_sh * cap_rate)) if (adv_sh and adv_sh > 0) else None
            days = round(q / max(1, max_1d_sh), 3) if max_1d_sh is not None else None
            is_bn = (part_pct is not None and part_pct > self.config.liquidity.default_safe_participation_pct) or (adv_sh is None)
            if is_bn:
                bottlenecks.append(alloc.symbol)
            if days is not None:
                max_days = max(max_days, days)
            if adv_val and alloc.actual_weight > 0:
                # Implied total portfolio scale at 5% ADV cap for this holding weight!
                portfolio_cap_candidates.append((adv_val * cap_rate) / alloc.actual_weight)

            all_in = round(tx + sl + imp, 2)
            tot_tx += tx
            tot_slip += sl
            tot_imp += imp

            positions.append(
                PortfolioCapacityPosition(
                    symbol=alloc.symbol,
                    target_shares=q,
                    allocated_capital_inr=alloc.allocated_capital_inr,
                    adv_shares=adv_sh,
                    adv_value_inr=adv_val,
                    participation_pct=part_pct,
                    estimated_days_to_complete=days,
                    estimated_tx_cost_inr=round(tx, 2),
                    estimated_slippage_inr=round(sl, 2),
                    estimated_impact_inr=round(imp, 2),
                    total_all_in_cost_inr=all_in,
                    is_bottleneck=is_bn,
                    recommended_max_1d_shares=max_1d_sh,
                )
            )

        all_in_tot = round(tot_tx + tot_slip + tot_imp, 2)
        inv_cap = max(1.0, target_plan.invested_capital_inr)
        bps_tot = round((all_in_tot / inv_cap) * 10000.0, 2)
        port_cap = round(min(portfolio_cap_candidates), 2) if portfolio_cap_candidates else None

        return PortfolioCapacityReport(
            analysis_id=f"PS10CAP_{uuid.uuid4().hex[:10].upper()}",
            ps09_allocation_run_id=target_plan.allocation_run_id,
            decision_date=dec_dt,
            portfolio_capital_inr=target_plan.total_capital_inr,
            invested_capital_inr=target_plan.invested_capital_inr,
            estimated_tx_cost_inr=round(tot_tx, 2),
            estimated_slippage_inr=round(tot_slip, 2),
            estimated_impact_inr=round(tot_imp, 2),
            total_all_in_cost_inr=all_in_tot,
            total_cost_bps_of_invested=bps_tot,
            max_days_to_liquidate=round(max_days, 3) if positions else None,
            bottleneck_symbols=bottlenecks,
            portfolio_capacity_5pct_adv_inr=port_cap,
            positions=positions,
            ps09_allocations_mutated=False,
            provenance=EvidenceSourceType.EOD_ESTIMATE,
            notes=[
                "PS-09 target weights and share quantities were read strictly read-only (`ps09_allocations_mutated=False`)."
            ],
            created_at_utc=datetime.now(timezone.utc).isoformat(),
        )

