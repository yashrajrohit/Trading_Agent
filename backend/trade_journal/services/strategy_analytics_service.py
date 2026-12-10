"""
Trade Performance, Strategy Attribution, Execution Aggregates, Historical Series,
and Objective Process-Compliance Analytics for PS-06 Trade Journal Engine.
"""

import statistics
from collections import defaultdict
from typing import Any, Dict, List, Optional

from backend.trade_journal.config import TradeJournalConfig
from backend.trade_journal.enums import AttributionStatus, TradeLifecycleStatus, TradeQualityClassification
from backend.trade_journal.schemas import (
    BehavioralAnalyticsSummary,
    ExecutionAnalyticsSummary,
    OverallPerformanceSummary,
    StrategyPerformanceSummary,
    TradeJournalEntry,
)


class StrategyAnalyticsService:
    """Computes strictly sample-aware completed-trade, strategy, execution, and process analytics."""

    def __init__(self, config: Optional[TradeJournalConfig] = None):
        self.config = config or TradeJournalConfig()

    def _compute_completed_block(
        self,
        entries: List[TradeJournalEntry],
        signal_only_count: int = 0,
        account_id: str = "",
    ) -> OverallPerformanceSummary:
        completed = sorted(
            [e for e in entries if e.trade_status == TradeLifecycleStatus.CLOSED],
            key=lambda e: (e.exit_timestamp or "", e.trade_id),
        )
        open_trades = [e for e in entries if e.trade_status in {TradeLifecycleStatus.OPEN, TradeLifecycleStatus.PARTIALLY_CLOSED, TradeLifecycleStatus.PARTIALLY_FILLED}]
        canc_rej_exp = [e for e in entries if e.trade_status in {TradeLifecycleStatus.CANCELLED, TradeLifecycleStatus.REJECTED, TradeLifecycleStatus.EXPIRED}]
        inc_rev = [e for e in entries if e.trade_status in {TradeLifecycleStatus.INCOMPLETE, TradeLifecycleStatus.REQUIRES_REVIEW}]
        executed = [e for e in entries if e.is_executed]

        tol = self.config.performance.breakeven_tolerance_inr
        wins = [e for e in completed if e.pnl.net_realized_pnl > tol]
        losses = [e for e in completed if e.pnl.net_realized_pnl < -tol]
        bes = [e for e in completed if abs(e.pnl.net_realized_pnl) <= tol]

        gross_profit = round(sum(e.pnl.net_realized_pnl for e in wins), 2)
        gross_loss = round(sum(e.pnl.net_realized_pnl for e in losses), 2)  # negative or 0
        net_realized_all_closed = round(sum(e.pnl.net_realized_pnl for e in completed), 2)
        # Include any realized P&L from partially closed open trades in total account-level trade realized tracking?
        # Keep completed metrics strictly on CLOSED trades per Section 11: "Do not use open trades in completed-trade statistics"
        n_comp = len(completed)
        win_rate = round((len(wins) / n_comp) * 100.0, 2) if n_comp > 0 else None
        loss_rate = round((len(losses) / n_comp) * 100.0, 2) if n_comp > 0 else None

        avg_win = round(gross_profit / len(wins), 2) if wins else None
        avg_loss = round(abs(gross_loss) / len(losses), 2) if losses else None

        if n_comp == 0:
            pf = None
            pf_status = "NO_COMPLETED_TRADES"
        elif abs(gross_loss) <= 1e-9:
            pf = None
            pf_status = "UNDEFINED_ZERO_LOSSES"
        else:
            pf = round(gross_profit / abs(gross_loss), 3)
            pf_status = "DEFINED"

        expectancy: Optional[float] = None
        if n_comp > 0:
            p_win = len(wins) / n_comp
            p_loss = len(losses) / n_comp
            w_val = avg_win or 0.0
            l_val = avg_loss or 0.0
            expectancy = round((p_win * w_val) - (p_loss * l_val), 2)

        rets = [e.pnl.return_on_invested_capital_pct for e in completed if e.pnl.return_on_invested_capital_pct is not None]
        rmults = [e.risk_reward.realized_r_multiple for e in completed if e.risk_reward.realized_r_multiple is not None]
        holds = [e.holding_duration_seconds for e in completed if e.holding_duration_seconds is not None]

        # Deterministic streaks ordered by exit_timestamp
        max_w = max_l = cur_w = cur_l = 0
        cur_type = "NONE"
        cur_cnt = 0
        for e in completed:
            if e.pnl.net_realized_pnl > tol:
                cur_w += 1
                cur_l = 0
                max_w = max(max_w, cur_w)
                cur_type, cur_cnt = "WIN", cur_w
            elif e.pnl.net_realized_pnl < -tol:
                cur_l += 1
                cur_w = 0
                max_l = max(max_l, cur_l)
                cur_type, cur_cnt = "LOSS", cur_l
            else:
                cur_w = cur_l = 0
                cur_type, cur_cnt = "BREAKEVEN", 0

        open_unr_vals = [e.pnl.unrealized_pnl for e in open_trades if e.pnl.unrealized_pnl is not None]
        tot_open_unr = round(sum(open_unr_vals), 2) if (open_trades and len(open_unr_vals) == len(open_trades)) else (0.0 if not open_trades else None)

        min_n = self.config.performance.min_meaningful_sample_size
        sample_warn = (
            f"Small completed sample size ({n_comp} < {min_n}); statistics are descriptive only and not statistically reliable."
            if 0 < n_comp < min_n
            else ("Zero completed trades available." if n_comp == 0 else None)
        )

        return OverallPerformanceSummary(
            account_id=account_id,
            total_journal_entries=len(entries),
            executed_trades_count=len(executed),
            completed_trades_count=n_comp,
            open_trades_count=len(open_trades),
            cancelled_rejected_expired_count=len(canc_rej_exp),
            incomplete_or_review_count=len(inc_rev),
            signal_only_records_count=signal_only_count,
            winning_trades=len(wins),
            losing_trades=len(losses),
            breakeven_trades=len(bes),
            win_rate_pct=win_rate,
            loss_rate_pct=loss_rate,
            gross_profit=gross_profit,
            gross_loss=gross_loss,
            net_realized_pnl=net_realized_all_closed,
            total_open_unrealized_pnl=tot_open_unr,
            profit_factor=pf,
            profit_factor_status=pf_status,
            expectancy_inr=expectancy,
            avg_win_inr=avg_win,
            avg_loss_inr=avg_loss,
            largest_win_inr=round(max((e.pnl.net_realized_pnl for e in wins), default=0.0), 2) if wins else None,
            largest_loss_inr=round(min((e.pnl.net_realized_pnl for e in losses), default=0.0), 2) if losses else None,
            avg_return_pct=round(sum(rets) / len(rets), 2) if rets else None,
            median_return_pct=round(statistics.median(rets), 2) if rets else None,
            avg_r_multiple=round(sum(rmults) / len(rmults), 3) if rmults else None,
            median_r_multiple=round(statistics.median(rmults), 3) if rmults else None,
            total_costs_completed=round(sum(e.pnl.total_costs for e in completed), 2),
            total_costs_all_fills=round(sum(e.pnl.total_costs for e in entries), 2),
            avg_holding_seconds=round(sum(holds) / len(holds), 1) if holds else None,
            median_holding_seconds=round(statistics.median(holds), 1) if holds else None,
            min_holding_seconds=round(min(holds), 1) if holds else None,
            max_holding_seconds=round(max(holds), 1) if holds else None,
            max_consecutive_wins=max_w,
            max_consecutive_losses=max_l,
            current_streak_type=cur_type,
            current_streak_count=cur_cnt,
            sample_size_warning=sample_warn,
            methodology_notes=[
                "Completed metrics exclude open/partially closed trades; realized P&L uses net realized after PS-03 fees.",
                f"Breakeven tolerance: |net_pnl| <= ₹{tol:.2f}.",
            ],
        )

    def summarize_overall(
        self,
        account_id: str,
        entries: List[TradeJournalEntry],
        signal_only_count: int = 0,
    ) -> OverallPerformanceSummary:
        return self._compute_completed_block(entries, signal_only_count=signal_only_count, account_id=account_id)

    def summarize_by_strategy(self, entries: List[TradeJournalEntry]) -> List[StrategyPerformanceSummary]:
        grouped: Dict[tuple[str, str], List[TradeJournalEntry]] = defaultdict(list)
        for e in entries:
            sid = e.attribution.strategy_id or "UNKNOWN"
            sver = e.attribution.strategy_version or "UNKNOWN"
            grouped[(sid, sver)].append(e)

        out: List[StrategyPerformanceSummary] = []
        min_n = self.config.performance.min_meaningful_sample_size

        for (sid, sver) in sorted(grouped.keys()):
            items = grouped[(sid, sver)]
            ov = self._compute_completed_block(items)
            comp = sorted(
                [e for e in items if e.trade_status == TradeLifecycleStatus.CLOSED],
                key=lambda x: (x.exit_timestamp or "", x.trade_id),
            )
            # Compute max trade-level cumulative realized drawdown cleanly
            max_dd = 0.0
            if comp:
                cum = 0.0
                peak = 0.0
                for c in comp:
                    cum += c.pnl.net_realized_pnl
                    peak = max(peak, cum)
                    max_dd = max(max_dd, peak - cum)

            slips = [
                o.slippage_bps
                for e in items
                for o in e.execution.orders
                if o.slippage_bps is not None and o.reference_valid
            ]

            out.append(
                StrategyPerformanceSummary(
                    strategy_id=sid,
                    strategy_version=sver,
                    total_trades=len(items),
                    completed_trades=ov.completed_trades_count,
                    open_trades=ov.open_trades_count,
                    win_rate_pct=ov.win_rate_pct,
                    avg_net_pnl=round(ov.net_realized_pnl / ov.completed_trades_count, 2) if ov.completed_trades_count > 0 else None,
                    gross_profit=ov.gross_profit,
                    gross_loss=ov.gross_loss,
                    net_realized_pnl=ov.net_realized_pnl,
                    profit_factor=ov.profit_factor,
                    expectancy_inr=ov.expectancy_inr,
                    avg_r_multiple=ov.avg_r_multiple,
                    median_r_multiple=ov.median_r_multiple,
                    avg_holding_seconds=ov.avg_holding_seconds,
                    total_costs=round(sum(e.pnl.total_costs for e in items), 2),
                    avg_slippage_bps=round(sum(slips) / len(slips), 2) if slips else None,
                    max_trade_level_drawdown_inr=round(max_dd, 2) if comp else None,
                    sample_size_warning=(
                        f"Completed sample n={ov.completed_trades_count} < {min_n}."
                        if ov.completed_trades_count < min_n
                        else None
                    ),
                )
            )
        return out

    @staticmethod
    def summarize_execution(account_id: str, entries: List[TradeJournalEntry]) -> ExecutionAnalyticsSummary:
        orders = [o for e in entries for o in e.execution.orders]
        if not orders:
            return ExecutionAnalyticsSummary(
                account_id=account_id,
                notes=["Zero PS-03 orders available for execution analytics."],
            )

        n = len(orders)
        filled = sum(1 for o in orders if o.order_status == "FILLED")
        partial = sum(1 for o in orders if o.order_status == "PARTIALLY_FILLED" or (0 < o.filled_quantity < o.requested_quantity))
        rej = sum(1 for o in orders if o.order_status in {"REJECTED", "RISK_REJECTED", "BROKER_REJECTED"})
        canc = sum(1 for o in orders if o.order_status == "CANCELLED")
        exp = sum(1 for o in orders if o.order_status == "EXPIRED")

        lim_orders = [o for o in orders if "LIMIT" in o.order_type]
        lim_filled = sum(1 for o in lim_orders if o.filled_quantity > 0)
        mkt_cnt = sum(1 for o in orders if o.order_type == "MARKET")

        slips = [o.slippage_bps for o in orders if o.slippage_bps is not None and o.reference_valid]
        durs = [o.fill_duration_seconds for o in orders if o.fill_duration_seconds is not None]
        tot_slip_cost = round(sum(float(o.slippage_amount or 0.0) for o in orders if o.reference_valid), 2)
        tot_costs = round(sum(o.costs.total_transaction_cost for o in orders), 2)
        tot_val = round(sum(e.execution.total_traded_notional for e in entries), 2)

        return ExecutionAnalyticsSummary(
            account_id=account_id,
            orders_analyzed=n,
            filled_orders=filled,
            partial_fill_orders=partial,
            rejected_orders=rej,
            cancelled_orders=canc,
            expired_orders=exp,
            order_completion_rate_pct=round(((filled + partial) / n) * 100.0, 2),
            partial_fill_rate_pct=round((partial / n) * 100.0, 2),
            rejection_rate_pct=round((rej / n) * 100.0, 2),
            cancellation_rate_pct=round((canc / n) * 100.0, 2),
            limit_order_fill_rate_pct=round((lim_filled / len(lim_orders)) * 100.0, 2) if lim_orders else None,
            market_orders_count=mkt_cnt,
            avg_adverse_slippage_bps=round(sum(slips) / len(slips), 2) if slips else None,
            median_slippage_bps=round(statistics.median(slips), 2) if slips else None,
            total_slippage_cost=tot_slip_cost,
            total_transaction_costs=tot_costs,
            total_traded_value=tot_val,
            cost_pct_of_traded_value=round((tot_costs / tot_val) * 100.0, 4) if tot_val > 0 else None,
            avg_fill_duration_seconds=round(sum(durs) / len(durs), 2) if durs else None,
            valid_slippage_observations=len(slips),
        )

    def summarize_behavioral_process(
        self,
        account_id: str,
        entries: List[TradeJournalEntry],
    ) -> BehavioralAnalyticsSummary:
        rep_stop = sum(1 for e in entries if e.risk_reward.stop_modified_count > 0)
        early_ex = sum(1 for e in entries if "EARLY_EXIT" in e.risk_reward.classifications)
        risk_ex = sum(1 for e in entries if "RISK_EXCEEDED" in e.risk_reward.classifications)
        high_cost = sum(1 for e in entries if e.quality.dimensions.get("cost_impact") == "HIGH_COST_DRAG")
        high_slip = sum(
            1
            for e in entries
            if (e.execution.avg_entry_slippage_bps or 0) > self.config.execution_analytics.high_slippage_warning_bps
            or (e.execution.avg_exit_slippage_bps or 0) > self.config.execution_analytics.high_slippage_warning_bps
        )
        inc_plan = sum(1 for e in entries if e.original_plan.planned_stop is None or e.original_plan.planned_entry is None)
        miss_sig = sum(1 for e in entries if e.attribution.attribution_status in {AttributionStatus.MISSING, AttributionStatus.PARTIAL})
        stale_ent = sum(1 for e in entries if e.quality.classification == TradeQualityClassification.DATA_QUALITY_ISSUE)
        canc_rej = sum(e.execution.cancelled_orders_count + e.execution.rejected_orders_count for e in entries)

        patterns: List[Dict[str, Any]] = []
        if risk_ex > 0:
            patterns.append({"pattern": "RISK_EXCEEDED", "count": risk_ex, "note": "Closed loss exceeded planned monetary risk."})
        if miss_sig > 0:
            patterns.append({"pattern": "INCOMPLETE_ATTRIBUTION", "count": miss_sig, "note": "Trades missing complete strategy/signal lineage."})
        if high_slip > 0:
            patterns.append({"pattern": "HIGH_SLIPPAGE", "count": high_slip, "note": "Orders exceeded configured slippage threshold."})
        if canc_rej > 0:
            patterns.append({"pattern": "CANCELLED_OR_REJECTED_ORDERS", "count": canc_rej, "note": "Repeated order failures or cancellations."})

        return BehavioralAnalyticsSummary(
            account_id=account_id,
            trades_evaluated=len(entries),
            repeated_stop_modifications_trades=rep_stop,
            frequent_early_exits_count=early_ex,
            risk_exceeded_count=risk_ex,
            high_cost_impact_trades_count=high_cost,
            high_slippage_trades_count=high_slip,
            incomplete_plan_trades_count=inc_plan,
            missing_signal_attribution_count=miss_sig,
            stale_market_entry_count=stale_ent,
            cancelled_or_rejected_orders_count=canc_rej,
            patterns=patterns,
        )

    @staticmethod
    def build_breakdowns(entries: List[TradeJournalEntry]) -> Dict[str, Any]:
        """Historical daily/weekly/monthly P&L and breakdowns by symbol, sector, and regime."""
        closed = [e for e in entries if e.trade_status == TradeLifecycleStatus.CLOSED]
        daily_pnl: Dict[str, float] = defaultdict(float)
        monthly_pnl: Dict[str, float] = defaultdict(float)
        by_regime: Dict[str, Dict[str, Any]] = {}
        by_sector: Dict[str, Dict[str, Any]] = {}

        for e in closed:
            if e.exit_timestamp and len(e.exit_timestamp) >= 10:
                d_str = e.exit_timestamp[:10]
                m_str = e.exit_timestamp[:7]
                daily_pnl[d_str] = round(daily_pnl[d_str] + e.pnl.net_realized_pnl, 2)
                monthly_pnl[m_str] = round(monthly_pnl[m_str] + e.pnl.net_realized_pnl, 2)

            reg = e.attribution.market_regime or "UNKNOWN"
            rb = by_regime.setdefault(reg, {"completed_trades": 0, "net_pnl": 0.0, "wins": 0})
            rb["completed_trades"] += 1
            rb["net_pnl"] = round(rb["net_pnl"] + e.pnl.net_realized_pnl, 2)
            if e.pnl.net_realized_pnl > 0:
                rb["wins"] += 1

            sec = e.sector or "UNKNOWN"
            sb = by_sector.setdefault(sec, {"completed_trades": 0, "net_pnl": 0.0, "wins": 0})
            sb["completed_trades"] += 1
            sb["net_pnl"] = round(sb["net_pnl"] + e.pnl.net_realized_pnl, 2)
            if e.pnl.net_realized_pnl > 0:
                sb["wins"] += 1

        return {
            "daily_realized_pnl": dict(sorted(daily_pnl.items())),
            "monthly_realized_pnl": dict(sorted(monthly_pnl.items())),
            "by_market_regime": by_regime,
            "by_sector": by_sector,
        }

