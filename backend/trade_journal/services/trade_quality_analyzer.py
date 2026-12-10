"""
Trade Quality Analyzer for PS-06 Trade Journal Engine.
Evaluates adherence to plan and execution/data quality across 10 transparent dimensions.
Never uses trade profitability alone to classify trade execution quality.
"""

from typing import Dict, List, Optional

from backend.trade_journal.config import TradeJournalConfig
from backend.trade_journal.enums import (
    AttributionStatus,
    TradeLifecycleStatus,
    TradeQualityClassification,
)
from backend.trade_journal.schemas import (
    OriginalTradePlanSnapshot,
    SignalAttribution,
    TradeExecutionAnalytics,
    TradePnLSummary,
    TradeQualityReport,
    TradeRiskRewardAnalytics,
)


class TradeQualityAnalyzer:
    """Transparent multi-dimension trade-plan adherence & execution quality analyzer."""

    def __init__(self, config: Optional[TradeJournalConfig] = None):
        self.config = config or TradeJournalConfig()

    def evaluate(
        self,
        trade_id: str,
        trade_status: TradeLifecycleStatus,
        attribution: SignalAttribution,
        plan: OriginalTradePlanSnapshot,
        execution: TradeExecutionAnalytics,
        pnl: TradePnLSummary,
        risk_reward: TradeRiskRewardAnalytics,
        data_quality_status: str = "VALID",
    ) -> TradeQualityReport:
        dims: Dict[str, str] = {}
        deviations: List[str] = []
        issues: List[str] = []
        notes: List[str] = []

        # 1. Signal quality & attribution completeness
        dims["signal_metadata"] = "PRESENT" if attribution.signal_id else "MISSING"
        dims["attribution_completeness"] = attribution.attribution_status.value

        # 2. Risk approval compliance
        if attribution.risk_approval_id and attribution.risk_decision in {"APPROVED", "APPROVED_WITH_RESTRICTIONS"}:
            dims["risk_compliance"] = "COMPLIANT"
        elif attribution.risk_approval_id:
            dims["risk_compliance"] = attribution.risk_decision or "UNKNOWN"
        else:
            dims["risk_compliance"] = "UNVERIFIED"

        # 3. Entry execution
        if not execution.orders_count or execution.avg_entry_price is None:
            dims["entry_execution"] = "NOT_EXECUTED"
        elif risk_reward.entry_price_deviation_pct is not None and abs(risk_reward.entry_price_deviation_pct) > self.config.quality.entry_deviation_warning_pct:
            dims["entry_execution"] = "DEVIATED"
            deviations.append(f"Actual entry deviated by {risk_reward.entry_price_deviation_pct:+.2f}% from planned entry.")
        elif execution.avg_entry_slippage_bps is not None and execution.avg_entry_slippage_bps > self.config.execution_analytics.high_slippage_warning_bps:
            dims["entry_execution"] = "HIGH_SLIPPAGE"
            issues.append(f"Entry slippage {execution.avg_entry_slippage_bps:.1f} bps exceeded warning threshold.")
        else:
            dims["entry_execution"] = "WITHIN_TOLERANCE"

        # 4. Position sizing adherence
        if risk_reward.quantity_deviation is not None and risk_reward.quantity_deviation != 0:
            dims["position_sizing"] = "DEVIATED"
            deviations.append(f"Executed qty differed from planned qty by {risk_reward.quantity_deviation:+d} shares.")
        elif plan.planned_quantity is not None:
            dims["position_sizing"] = "ADHERED"
        else:
            dims["position_sizing"] = "INSUFFICIENT_INFO"

        # 5. Stop-loss adherence
        if risk_reward.stop_modified_count > 0:
            dims["stop_adherence"] = "MODIFIED"
            deviations.append(f"Stop/order modified {risk_reward.stop_modified_count} time(s).")
        elif "RISK_EXCEEDED" in risk_reward.classifications:
            dims["stop_adherence"] = "RISK_EXCEEDED"
            deviations.append("Net realized loss exceeded initial planned monetary risk (>1.05x R).")
        elif plan.planned_stop is not None:
            dims["stop_adherence"] = "ADHERED"
        else:
            dims["stop_adherence"] = "MISSING_PLAN_STOP"

        # 6. Target adherence
        if risk_reward.target_modified_count > 0:
            dims["target_adherence"] = "MODIFIED"
        elif "TARGET_REACHED_OR_EXCEEDED" in risk_reward.classifications:
            dims["target_adherence"] = "TARGET_ACHIEVED"
        elif plan.planned_target is not None:
            dims["target_adherence"] = "MONITORED"
        else:
            dims["target_adherence"] = "MISSING_PLAN_TARGET"

        # 7. Exit execution
        if trade_status == TradeLifecycleStatus.CLOSED:
            if execution.avg_exit_slippage_bps is not None and execution.avg_exit_slippage_bps > self.config.execution_analytics.high_slippage_warning_bps:
                dims["exit_execution"] = "HIGH_SLIPPAGE"
                issues.append(f"Exit slippage {execution.avg_exit_slippage_bps:.1f} bps exceeded warning threshold.")
            else:
                dims["exit_execution"] = "CLEAN"
        else:
            dims["exit_execution"] = "NOT_APPLICABLE"

        # 8. Transaction cost impact
        if trade_status == TradeLifecycleStatus.CLOSED and abs(pnl.gross_realized_pnl) > 0:
            cost_ratio = (pnl.total_costs / abs(pnl.gross_realized_pnl)) * 100.0
            if cost_ratio > self.config.quality.high_cost_to_gross_pct:
                dims["cost_impact"] = "HIGH_COST_DRAG"
                issues.append(f"Transaction costs consumed {cost_ratio:.1f}% of gross move.")
            else:
                dims["cost_impact"] = "NORMAL"
        else:
            dims["cost_impact"] = "NORMAL" if pnl.total_costs >= 0 else "UNKNOWN"

        # 9. Data quality at execution
        if data_quality_status != "VALID" or pnl.open_mark_is_stale:
            dims["data_quality"] = data_quality_status if data_quality_status != "VALID" else "STALE_MARK"
            issues.append("Market observation quality degraded or stale during lifecycle.")
        else:
            dims["data_quality"] = "VALID"

        # 10. Overall factual classification (profitability NEVER dictates classification)
        if execution.rejected_orders_count > 0 and execution.fills_count == 0:
            overall = TradeQualityClassification.EXECUTION_ISSUE
            issues.append("Order(s) rejected without fills.")
        elif dims["data_quality"] != "VALID":
            overall = TradeQualityClassification.DATA_QUALITY_ISSUE
        elif dims["entry_execution"] == "HIGH_SLIPPAGE" or dims["exit_execution"] == "HIGH_SLIPPAGE":
            overall = TradeQualityClassification.EXECUTION_ISSUE
        elif attribution.attribution_status in {AttributionStatus.MISSING} and plan.planned_entry is None:
            overall = TradeQualityClassification.INSUFFICIENT_INFORMATION
            notes.append("Insufficient plan/signal baseline to judge adherence.")
        elif deviations:
            overall = (
                TradeQualityClassification.PLAN_DEVIATION
                if len(deviations) >= 2 or "RISK_EXCEEDED" in risk_reward.classifications
                else TradeQualityClassification.PLAN_PARTIALLY_FOLLOWED
            )
        elif attribution.attribution_status == AttributionStatus.COMPLETE and dims["risk_compliance"] == "COMPLIANT":
            overall = TradeQualityClassification.PLAN_FOLLOWED
        elif execution.fills_count > 0 and plan.planned_entry is not None:
            overall = TradeQualityClassification.PLAN_FOLLOWED
        else:
            overall = TradeQualityClassification.INSUFFICIENT_INFORMATION

        return TradeQualityReport(
            trade_id=trade_id,
            classification=overall,
            dimensions=dims,
            deviations=deviations,
            issues=issues,
            notes=notes,
        )

