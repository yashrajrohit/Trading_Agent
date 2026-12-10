"""
Plain-Language Retail-Friendly Narrative Generator for PS-06 Trade Journal.
Synthesizes clear explanations strictly from verified PS-02, PS-03, PS-06, and PS-08 records.
Never fabricates news headlines, fills, or unavailable analytics.
"""

from typing import Any, Dict, List, Optional

from backend.trade_journal.enums import TradeLifecycleStatus
from backend.trade_journal.schemas import (
    OriginalTradePlanSnapshot,
    SignalAttribution,
    TradeExecutionAnalytics,
    TradePnLSummary,
)
from backend.trade_journal.services.trade_discovery_service import DiscoveredEpisode


class PlainLanguageJournalNarrator:
    """Produces deterministic human-readable narratives from verified trade telemetry."""

    @staticmethod
    def build_narratives(
        ep: DiscoveredEpisode,
        attribution: SignalAttribution,
        plan: OriginalTradePlanSnapshot,
        execution: TradeExecutionAnalytics,
        pnl: TradePnLSummary,
        pit_news_events: List[Dict[str, Any]],
        protective_stop_order_id: Optional[str] = None,
        agent_session_id: Optional[str] = None,
        user_objective: Optional[str] = None,
        benchmark_context: Optional[str] = None,
    ) -> Dict[str, Any]:
        sym = ep.symbol
        strat_label = attribution.strategy_id or "UNSPECIFIED"
        ver_label = f" v{attribution.strategy_version}" if attribution.strategy_version else ""
        regime = attribution.market_regime or "UNKNOWN"

        # 1. News Context Summary
        if pit_news_events:
            top_ev = pit_news_events[0]
            news_ctx = (
                f"Point-in-time news check reviewed {len(pit_news_events)} disclosure(s)/event(s) available up to decision time "
                f"(latest: {top_ev.get('event_type')} [{top_ev.get('sentiment_label')}] — \"{str(top_ev.get('title') or '')[:120]}\")."
            )
        else:
            news_ctx = "Point-in-time corporate-disclosure and RSS check found no verified material event for this symbol within the lookback window."

        # 2. Entry Rationale
        cond_str = "; ".join(attribution.supporting_conditions[:3]) if attribution.supporting_conditions else (
            ", ".join(attribution.reason_codes[:3]) if attribution.reason_codes else "deterministic strategy entry rules"
        )
        entry_rat = (
            f"Entered {sym} via {strat_label}{ver_label} in a {regime} market regime based on: {cond_str}."
        )

        # 3. Position Sizing Explanation
        qty = ep.total_entered_qty or plan.planned_quantity or 0
        risk_amt_str = f"₹{attribution.risk_amount:,.2f}" if attribution.risk_amount is not None else (
            f"₹{plan.planned_max_risk:,.2f}" if plan.planned_max_risk is not None else "configured risk limits"
        )
        risk_pct_str = f" ({attribution.risk_percentage:.2f}% of equity)" if attribution.risk_percentage is not None else ""
        sizing_expl = (
            f"Position size was set to {qty} share(s) by the deterministic Risk Engine "
            f"(maximum trade risk capped at {risk_amt_str}{risk_pct_str} within exposure limits)."
        )

        # 4. Stop-Loss & Protection Explanation
        stop_px = plan.planned_stop
        stop_order = protective_stop_order_id or next(
            (o.order_id for o in ep.orders if o.order_type.value == "STOP_MARKET" and o.side.value == "SELL"),
            None,
        )
        if stop_px is not None:
            prot_note = (
                f"An active protective SELL STOP_MARKET order ({stop_order}) was placed in MockBroker to limit downside."
                if stop_order
                else "Stop-loss level was defined on the plan (protective broker stop not currently open)."
            )
            stop_expl = f"Stop-loss placed at ₹{stop_px:,.2f}. {prot_note}"
        else:
            stop_expl = "No explicit stop-loss price metadata was recorded on the originating order."

        # 5. Exit Rationale
        sell_orders = [o for o in ep.orders if o.side.value == "SELL" and o.filled_quantity > 0]
        if ep.trade_status in {TradeLifecycleStatus.CLOSED, TradeLifecycleStatus.PARTIALLY_CLOSED}:
            last_sell = sell_orders[-1] if sell_orders else None
            exit_reason = (
                (last_sell.execution_metadata.get("reason") if last_sell and last_sell.execution_metadata else None)
                or (last_sell.order_type.value if last_sell else None)
                or "position exit fill"
            )
            exit_rat = (
                f"Closed {ep.closed_qty} share(s) via {last_sell.order_type.value if last_sell else 'SELL'} "
                f"({exit_reason}); realized Net P&L = ₹{pnl.net_realized_pnl:+,.2f} after ₹{pnl.total_costs:,.2f} NSE fees."
            )
        elif ep.has_open_position:
            unr = f"₹{pnl.unrealized_pnl:+,.2f}" if pnl.unrealized_pnl is not None else "unavailable (awaiting fresh quote)"
            exit_rat = f"Position remains OPEN ({ep.remaining_qty} shares held; current unrealized P&L: {unr})."
        else:
            exit_rat = f"Order lifecycle ended with status {ep.trade_status.value} (0 open shares)."

        # 6. Full Retail-Friendly Plain Explanation
        bm_note = benchmark_context or "Strategy validation benchmark context attached when backtest run is referenced."
        fill_avg = execution.avg_entry_price
        fill_txt = f"Filled {qty} share(s) at average price ₹{fill_avg:,.2f}" if fill_avg else f"Status: {ep.trade_status.value}"
        obj_txt = f"Objective: \"{user_objective}\". " if user_objective else ""
        sess_txt = f"[Agent Session {agent_session_id}] " if agent_session_id else ""

        retail_summary = (
            f"{sess_txt}{obj_txt}"
            f"The platform evaluated {sym} under strategy '{strat_label}'{ver_label} (regime: {regime}). "
            f"{news_ctx} "
            f"{sizing_expl} {stop_expl} {fill_txt}. {exit_rat} "
            f"Realized Net P&L: ₹{pnl.net_realized_pnl:+,.2f} | Fees: ₹{pnl.total_costs:,.2f}. {bm_note}"
        )

        return {
            "news_context_summary": news_ctx,
            "entry_rationale": entry_rat,
            "sizing_explanation": sizing_expl,
            "stop_loss_explanation": stop_expl,
            "exit_rationale": exit_rat,
            "benchmark_context": bm_note,
            "retail_plain_explanation": retail_summary,
        }

    @staticmethod
    def build_no_trade_explanation(
        objective: str,
        reason_summary: str,
        considered_strategies: List[str],
        news_summary: str,
        agent_session_id: Optional[str] = None,
    ) -> str:
        strats = ", ".join(considered_strategies) if considered_strategies else "registered platform strategies"
        sess_txt = f"[Agent Session {agent_session_id}] " if agent_session_id else ""
        return (
            f"{sess_txt}NO_TRADE Decision for objective \"{objective}\": "
            f"After evaluating {strats}, market data, and point-in-time news ({news_summary}), "
            f"no simulated paper order was placed because: {reason_summary}"
        )
