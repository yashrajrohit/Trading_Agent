"""
Stage 8: Strategy Capital Budgeting & Cost-Aware Capacity Engine (PS-11).
Tracks capital utilization, risk contribution, cost drag, drawdown attribution,
PS-10 execution capacity utilization, and explicit risk/evidence warnings.
"""

from datetime import datetime, timezone
from typing import Dict, List, Optional
import uuid

from backend.strategy_intelligence.adapters.platform_adapters import (
    PlatformDataAdapter,
    StrategyBacktestBundle,
)
from backend.strategy_intelligence.config import StrategyIntelligenceConfig
from backend.strategy_intelligence.schemas import (
    StrategyCapitalBudgetReport,
    StrategyCapitalBudgetRow,
    StrategyCorrelationReport,
    StrategyEligibilityEvaluation,
    StrategyPerformanceSnapshot,
)


class StrategyCapitalBudgetingEngine:
    """Evaluates per-strategy capital, risk, cost & liquidity budgets."""

    def __init__(
        self,
        config: Optional[StrategyIntelligenceConfig] = None,
        adapter: Optional[PlatformDataAdapter] = None,
    ):
        self.config = config or StrategyIntelligenceConfig()
        self.adapter = adapter or PlatformDataAdapter(config=self.config)

    def build_budget(
        self,
        as_of_date: str,
        strategy_weights: Dict[str, float],
        snapshots: List[StrategyPerformanceSnapshot],
        bundles: Dict[str, StrategyBacktestBundle],
        eligibilities: Dict[str, StrategyEligibilityEvaluation],
        corr_report: StrategyCorrelationReport,
        total_capital_inr: Optional[float] = None,
    ) -> StrategyCapitalBudgetReport:
        budget_id = f"PS11BUD_{uuid.uuid4().hex[:10].upper()}"
        cap = float(total_capital_inr or self.config.initial_capital_inr)
        snap_map = {s.strategy_id: s for s in snapshots}

        # Estimate baseline universe 5% ADV median capacity once via PS-10 liquidity analyzer
        trade_syms = sorted({t["symbol"] for b in bundles.values() for t in b.trades if t.get("symbol")})[:15]
        liq_rep = (
            self.adapter.ps10_service.liquidity_analyzer.analyze_universe(as_of_date, symbols=trade_syms)
            if trade_syms
            else self.adapter.ps10_service.liquidity_analyzer.analyze_universe(as_of_date)
        )
        cap_1d_vals = [
            float(item.max_1d_capacity_inr_at_cap)
            for item in liq_rep.items
            if item.max_1d_capacity_inr_at_cap and item.max_1d_capacity_inr_at_cap > 0
        ]
        # Top-10-stock portfolio sleeve scale proxy
        universe_sleeve_cap = (sorted(cap_1d_vals)[len(cap_1d_vals) // 2] * 5.0) if cap_1d_vals else None

        rows: List[StrategyCapitalBudgetRow] = []
        sys_warns: List[str] = []
        for sid in sorted(set(strategy_weights.keys()) | set(snap_map.keys())):
            wt = max(0.0, float(strategy_weights.get(sid, 0.0)))
            alloc_inr = round(wt * cap, 2)
            sn = snap_map.get(sid)
            b = bundles.get(sid)
            ev = eligibilities.get(sid)

            util_pct = round(sn.avg_exposure_pct, 2) if (sn and sn.avg_exposure_pct is not None) else 0.0
            roac = sn.net_return_pct if sn else None
            cost_inr = round(wt * ((b.total_transaction_costs + b.total_slippage_cost) if b else 0.0), 2)
            to_contrib = round(wt * (sn.turnover_ratio if (sn and sn.turnover_ratio) else 0.0), 3)
            rc_pct = corr_report.marginal_risk_contributions.get(sid)
            dd_contrib = round(wt * (sn.max_drawdown_pct if (sn and sn.max_drawdown_pct) else 0.0), 2)

            cap_util = round(100.0 * alloc_inr / universe_sleeve_cap, 4) if (universe_sleeve_cap and universe_sleeve_cap > 0) else None
            # Diversification benefit relative to risk contribution vs weight
            div_contrib = round(wt * 100.0 - rc_pct, 2) if rc_pct is not None else None

            warns: List[str] = []
            if wt > 0.35:
                warns.append(f"HIGH_CAPITAL_CONCENTRATION:{wt*100:.1f}%")
            if ev and ev.negative_expectancy_flagged:
                warns.append("NEGATIVE_EXPECTANCY_STRATEGY")
            if sn and sn.total_trades == 0:
                warns.append("INACTIVE_ZERO_UTILIZATION")
            if sn and sn.total_trades < 30:
                warns.append(f"INSUFFICIENT_SAMPLE_TRADES:{sn.total_trades}")
            if sn and sn.cost_sensitivity and sn.cost_sensitivity.cost_sensitive:
                warns.append("HIGH_EXECUTION_COST_DRAG")
            if corr_report.diversification_breakdown_detected:
                warns.append("CORRELATION_INSTABILITY_DETECTED")
            if cap_util is not None and cap_util > 80.0:
                warns.append("CAPACITY_LIMIT_WARNING")

            if warns and wt > 0:
                sys_warns.append(f"{sid}: {', '.join(warns)}")

            rows.append(
                StrategyCapitalBudgetRow(
                    strategy_id=sid,
                    allocated_weight=round(wt, 6),
                    allocated_capital_inr=alloc_inr,
                    utilization_pct=util_pct,
                    return_on_allocated_capital_pct=roac,
                    risk_contribution_pct=rc_pct,
                    cost_contribution_inr=cost_inr,
                    turnover_contribution=to_contrib,
                    drawdown_contribution_pct=dd_contrib,
                    capacity_5pct_adv_inr=round(universe_sleeve_cap, 2) if universe_sleeve_cap else None,
                    capacity_utilization_pct=cap_util,
                    diversification_contribution=div_contrib,
                    warnings=warns,
                )
            )

        return StrategyCapitalBudgetReport(
            budget_id=budget_id,
            as_of_date=as_of_date,
            total_capital_inr=round(cap, 2),
            rows=rows,
            system_warnings=sys_warns + ["RESEARCH_ONLY: Capital budgets are advisory simulations and never auto-modify live accounts."],
            created_at_utc=datetime.now(timezone.utc).isoformat(),
        )

