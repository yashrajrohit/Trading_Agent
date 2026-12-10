"""
Transaction Cost Analysis (TCA) & Implementation Shortfall Engine (PS-10 Phase 3).
Directly reuses PS-02/PS-03 cost structures with zero double-counting, explicit provenance,
and strict sign conventions for BUY vs SELL Implementation Shortfall.
"""

from datetime import datetime, timezone
from typing import Dict, List, Optional
import uuid

from backend.backtesting.execution.transaction_cost_model import TransactionCostModel
from backend.backtesting.schemas.execution_schema import OrderSide
from backend.execution_research.config import ExecutionResearchConfig
from backend.execution_research.enums import CostBenchmarkType, EvidenceSourceType
from backend.execution_research.market_impact.impact_models import MarketImpactEstimator
from backend.execution_research.schemas import (
    CostDecompositionItem,
    ImplementationShortfallResult,
    NormalizedExecutionOrder,
    TransactionCostAnalysisReport,
)


class TransactionCostAnalyzer:
    """Computes itemized execution costs and benchmark Implementation Shortfall."""

    def __init__(self, config: Optional[ExecutionResearchConfig] = None):
        self.config = config or ExecutionResearchConfig()
        self.cost_model = TransactionCostModel(self.config.transaction_cost)
        self.impact_estimator = MarketImpactEstimator(self.config)

    @staticmethod
    def compute_implementation_shortfall(
        order: NormalizedExecutionOrder,
        benchmark_type: CostBenchmarkType = CostBenchmarkType.DECISION_PRICE,
        benchmark_price: Optional[float] = None,
        terminal_price: Optional[float] = None,
    ) -> ImplementationShortfallResult:
        warns: List[str] = []
        if benchmark_type == CostBenchmarkType.VWAP:
            return ImplementationShortfallResult(
                order_id=order.order_id,
                symbol=order.symbol,
                side=order.side,
                benchmark_type=benchmark_type,
                requested_quantity=order.requested_quantity,
                filled_quantity=order.filled_quantity,
                provenance=EvidenceSourceType.UNAVAILABLE,
                warnings=["VWAP_BENCHMARK_UNAVAILABLE: Genuine intraday tick/bar data is missing."],
            )

        ref = benchmark_price if (benchmark_price and benchmark_price > 0) else order.reference_price
        exec_px = order.average_fill_price
        if not ref or ref <= 0 or not exec_px or exec_px <= 0 or order.filled_quantity <= 0:
            warns.append("MISSING_BENCHMARK_OR_EXECUTION_PRICE")
            return ImplementationShortfallResult(
                order_id=order.order_id,
                symbol=order.symbol,
                side=order.side,
                benchmark_type=benchmark_type,
                benchmark_price=ref,
                execution_price=exec_px,
                requested_quantity=order.requested_quantity,
                filled_quantity=order.filled_quantity,
                provenance=order.provenance,
                warnings=warns,
            )

        # Adverse execution cost expressed positively for BOTH BUY & SELL!
        sign = 1.0 if order.side.upper() == "BUY" else -1.0
        is_bps = round(sign * ((exec_px - ref) / ref) * 10000.0, 2)
        mon_is = round(sign * order.filled_quantity * (exec_px - ref), 2)

        unfilled_q = max(0, order.requested_quantity - order.filled_quantity)
        opp_cost = None
        if unfilled_q > 0 and terminal_price and terminal_price > 0:
            opp_cost = round(sign * unfilled_q * (terminal_price - ref), 2)

        return ImplementationShortfallResult(
            order_id=order.order_id,
            symbol=order.symbol,
            side=order.side,
            benchmark_type=benchmark_type,
            benchmark_price=round(ref, 4),
            execution_price=round(exec_px, 4),
            requested_quantity=order.requested_quantity,
            filled_quantity=order.filled_quantity,
            is_bps=is_bps,
            monetary_shortfall_inr=mon_is,
            unfilled_opportunity_cost_inr=opp_cost,
            provenance=order.provenance,
            warnings=warns,
        )

    def analyze_orders(
        self,
        orders: List[NormalizedExecutionOrder],
        adv_by_symbol: Optional[Dict[str, float]] = None,
        vol_by_symbol: Optional[Dict[str, float]] = None,
        gross_pnl_inr: Optional[float] = None,
    ) -> tuple[TransactionCostAnalysisReport, List[CostDecompositionItem]]:
        items: List[CostDecompositionItem] = []
        shortfalls: List[ImplementationShortfallResult] = []
        by_strat: Dict[str, Dict[str, float]] = {}

        tot_notional = tot_brok = tot_stat = tot_slip = tot_imp = 0.0
        cost_bps_weighted: List[tuple[float, float]] = []

        for o in orders:
            if o.filled_quantity <= 0 or not o.average_fill_price:
                continue
            notional = round(o.filled_quantity * o.average_fill_price, 2)
            brok = sum(f.brokerage for f in o.fills)
            statutory = sum(f.stt + f.exchange_charges + f.sebi_charges + f.stamp_duty + f.gst for f in o.fills)
            if o.fills and abs(brok + statutory - o.total_transaction_cost) > 0.5:
                # Preserve exact source total if itemized breakdown absent on serialized fill
                statutory = max(0.0, o.total_transaction_cost - brok)

            slip = o.total_slippage_cost
            # Optional non-fabricated market impact estimate strictly marked MODEL_ESTIMATE
            adv = (adv_by_symbol or {}).get(o.symbol)
            vol = (vol_by_symbol or {}).get(o.symbol)
            imp_inr = 0.0
            if adv and adv > 0 and vol and vol > 0:
                imp_est = self.impact_estimator.estimate(
                    symbol=o.symbol,
                    order_quantity=o.filled_quantity,
                    price=o.average_fill_price,
                    adv_shares=adv,
                    daily_vol_pct=vol,
                )
                imp_inr = imp_est.estimated_impact_cost_inr or 0.0

            realized_cost = round(brok + statutory + slip, 2)
            cost_bps = round((realized_cost / notional) * 10000.0, 2) if notional > 0 else 0.0
            items.append(
                CostDecompositionItem(
                    order_id=o.order_id,
                    symbol=o.symbol,
                    side=o.side,
                    strategy_id=o.strategy_id,
                    notional_inr=notional,
                    brokerage_inr=round(brok, 2),
                    statutory_charges_inr=round(statutory, 2),
                    slippage_cost_inr=round(slip, 2),
                    spread_cost_inr=None,  # UNAVAILABLE without L1 bid/ask quotes
                    market_impact_estimate_inr=round(imp_inr, 2),
                    total_execution_cost_inr=realized_cost,
                    total_cost_bps=cost_bps,
                    cost_accounting_status=(
                        "RECONSTRUCTED_FROM_SOURCE" if o.provenance == EvidenceSourceType.OBSERVED_PAPER_EXECUTION
                        else "ALREADY_IN_NET_PNL"
                    ),
                    provenance=o.provenance,
                )
            )
            tot_notional += notional
            tot_brok += brok
            tot_stat += statutory
            tot_slip += slip
            tot_imp += imp_inr
            cost_bps_weighted.append((cost_bps, notional))

            st_bucket = by_strat.setdefault(o.strategy_id, {"orders": 0.0, "notional_inr": 0.0, "tx_cost_inr": 0.0, "slippage_inr": 0.0, "impact_est_inr": 0.0})
            st_bucket["orders"] += 1
            st_bucket["notional_inr"] = round(st_bucket["notional_inr"] + notional, 2)
            st_bucket["tx_cost_inr"] = round(st_bucket["tx_cost_inr"] + brok + statutory, 2)
            st_bucket["slippage_inr"] = round(st_bucket["slippage_inr"] + slip, 2)
            st_bucket["impact_est_inr"] = round(st_bucket["impact_est_inr"] + imp_inr, 2)

            if len(shortfalls) < 100:
                shortfalls.append(self.compute_implementation_shortfall(o, CostBenchmarkType.DECISION_PRICE))

        tot_exec = round(tot_brok + tot_stat + tot_slip, 2)
        mean_bps = round(sum(b * n for b, n in cost_bps_weighted) / tot_notional, 2) if tot_notional > 0 else None
        net_after = round(gross_pnl_inr - tot_exec, 2) if gross_pnl_inr is not None else None

        notes = [
            "Bid-ask spread cost is UNAVAILABLE (no L1 quote stream); not fabricated.",
            "Statutory schedule follows TransactionCostConfig (NSE_CASH_DELIVERY_2025_EST, effective 2024-10-01).",
        ]
        rep = TransactionCostAnalysisReport(
            analysis_id=f"PS10TCA_{uuid.uuid4().hex[:10].upper()}",
            total_orders_analyzed=len(items),
            total_notional_inr=round(tot_notional, 2),
            gross_pnl_inr=round(gross_pnl_inr, 2) if gross_pnl_inr is not None else None,
            total_brokerage_inr=round(tot_brok, 2),
            total_statutory_charges_inr=round(tot_stat, 2),
            total_slippage_inr=round(tot_slip, 2),
            total_market_impact_estimate_inr=round(tot_imp, 2),
            total_execution_cost_inr=tot_exec,
            mean_cost_bps=mean_bps,
            net_pnl_after_costs_inr=net_after,
            spread_provenance=EvidenceSourceType.UNAVAILABLE,
            shortfall_samples=shortfalls,
            by_strategy=by_strat,
            notes=notes,
            created_at_utc=datetime.now(timezone.utc).isoformat(),
        )
        return rep, items

