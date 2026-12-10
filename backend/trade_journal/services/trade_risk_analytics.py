"""
Risk-Reward Analytics Service for PS-06 Trade Journal.
Preserves immutable initial planned monetary risk denominator, calculates R-multiple
for closed trades, and tracks objective stop/target/entry/quantity deviations.
"""

from typing import List, Optional

from backend.trade_journal.enums import TradeEventType, TradeLifecycleStatus
from backend.trade_journal.schemas import (
    OriginalTradePlanSnapshot,
    TradeExecutionAnalytics,
    TradeLifecycleEvent,
    TradePnLSummary,
    TradeRiskRewardAnalytics,
)
from backend.trade_journal.services.trade_discovery_service import DiscoveredEpisode


class TradeRiskAnalyticsService:
    """Evaluates planned vs realized risk-reward metrics with immutable R-denominator."""

    @staticmethod
    def analyze(
        ep: DiscoveredEpisode,
        plan: OriginalTradePlanSnapshot,
        execution: TradeExecutionAnalytics,
        pnl: TradePnLSummary,
        events: List[TradeLifecycleEvent],
    ) -> TradeRiskRewardAnalytics:
        init_risk = plan.planned_max_risk
        planned_reward = plan.planned_reward
        planned_rr = plan.planned_rr_ratio

        stop_mods = sum(1 for e in events if e.event_type == TradeEventType.STOP_MODIFIED)
        target_mods = sum(1 for e in events if e.event_type == TradeEventType.TARGET_MODIFIED)

        entry_dev: Optional[float] = None
        entry_dev_pct: Optional[float] = None
        if execution.avg_entry_price is not None and plan.planned_entry is not None and plan.planned_entry > 0:
            entry_dev = round(execution.avg_entry_price - plan.planned_entry, 4)
            entry_dev_pct = round((entry_dev / plan.planned_entry) * 100.0, 2)

        qty_dev: Optional[int] = None
        if plan.planned_quantity is not None and ep.is_executed:
            qty_dev = int(ep.total_entered_qty) - int(plan.planned_quantity)

        r_multiple: Optional[float] = None
        r_reason: Optional[str] = None
        classifications: List[str] = []

        if ep.trade_status != TradeLifecycleStatus.CLOSED:
            r_reason = f"Trade is not CLOSED (status={ep.trade_status.value})."
        elif init_risk is None or init_risk <= 0:
            r_reason = "Initial planned monetary risk is missing, zero, or invalid."
        else:
            r_multiple = round(pnl.net_realized_pnl / init_risk, 3)

        # Objective factual classifications (never infer psychological intent)
        if stop_mods > 0:
            classifications.append("STOP_MODIFIED")
        if target_mods > 0:
            classifications.append("TARGET_MODIFIED")

        if ep.trade_status == TradeLifecycleStatus.CLOSED:
            if init_risk is not None and init_risk > 0:
                if pnl.net_realized_pnl < -(init_risk * 1.05):
                    classifications.append("RISK_EXCEEDED")
                elif pnl.net_realized_pnl >= -(init_risk * 1.05):
                    classifications.append("RISK_RESPECTED")

            if plan.planned_stop is not None and execution.avg_exit_price is not None:
                if plan.planned_target is not None and execution.avg_exit_price >= plan.planned_target:
                    classifications.append("TARGET_REACHED_OR_EXCEEDED")
                elif plan.planned_stop < execution.avg_exit_price < (plan.planned_target or float("inf")):
                    if pnl.net_realized_pnl > 0:
                        classifications.append("EARLY_EXIT")
        if not classifications:
            classifications.append("INSUFFICIENT_INFORMATION")

        return TradeRiskRewardAnalytics(
            initial_planned_risk=init_risk,
            planned_reward=planned_reward,
            planned_rr_ratio=planned_rr,
            realized_r_multiple=r_multiple,
            r_multiple_unavailable_reason=r_reason,
            entry_price_deviation=entry_dev,
            entry_price_deviation_pct=entry_dev_pct,
            quantity_deviation=qty_dev,
            final_stop=plan.planned_stop,
            final_target=plan.planned_target,
            stop_modified_count=stop_mods,
            target_modified_count=target_mods,
            classifications=classifications,
        )

