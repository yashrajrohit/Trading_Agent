"""
Paper Trading Analytics & Backtest Comparison Module for PS-03.
Maintains identical metric semantics to PS-02 PerformanceAnalyzer (unavailable -> None/N/A).
"""

from datetime import datetime
from typing import Dict, Any, List, Optional

from backend.backtesting.schemas.backtest_schema import BacktestResult
from backend.paper_trading.schemas.account_schema import PaperAccount, PaperAccountSnapshot
from backend.paper_trading.schemas.fill_schema import PaperClosedTrade, PaperFill, PaperPosition
from backend.paper_trading.schemas.order_schema import PaperOrder, PaperOrderStatus


class PaperAnalytics:
    """Computes daily, execution, trading performance, and backtest-comparison analytics."""

    @staticmethod
    def _closed_trades_from_fills(fills: List[PaperFill], orders: Dict[str, PaperOrder]) -> List[PaperClosedTrade]:
        """Reconstruct trade legs cleanly from SELL fills and persisted position/entry history."""
        avg_cost: Dict[str, float] = {}
        qty_held: Dict[str, int] = {}
        entry_ts: Dict[str, str] = {}
        entry_fee_pool: Dict[str, float] = {}
        trades: List[PaperClosedTrade] = []

        for idx, f in enumerate(fills, start=1):
            sym = f.symbol
            fees = f.cost_breakdown.total_transaction_cost
            if f.side.value == "BUY":
                cur_q = qty_held.get(sym, 0)
                cur_c = avg_cost.get(sym, 0.0) * cur_q
                new_q = cur_q + f.quantity
                qty_held[sym] = new_q
                avg_cost[sym] = (cur_c + f.fill_price * f.quantity) / new_q if new_q > 0 else 0.0
                entry_ts[sym] = entry_ts.get(sym) or f.fill_timestamp
                entry_fee_pool[sym] = entry_fee_pool.get(sym, 0.0) + fees
            else:
                cur_q = qty_held.get(sym, 0)
                ae = avg_cost.get(sym, f.fill_price)
                prop_in_fee = (entry_fee_pool.get(sym, 0.0) * (f.quantity / cur_q)) if cur_q > 0 else 0.0
                entry_fee_pool[sym] = max(0.0, entry_fee_pool.get(sym, 0.0) - prop_in_fee)
                qty_held[sym] = max(0, cur_q - f.quantity)
                gross = round((f.fill_price - ae) * f.quantity, 2)
                tot_cost = round(fees + prop_in_fee, 2)
                net = round(gross - tot_cost, 2)
                denom = ae * f.quantity
                ret_pct = round((net / denom) * 100.0, 2) if denom > 0 else 0.0
                ord_obj = orders.get(f.order_id)
                trades.append(
                    PaperClosedTrade(
                        trade_id=f"PTRD_{idx:05d}",
                        account_id=f.account_id,
                        fill_id=f.fill_id,
                        order_id=f.order_id,
                        symbol=sym,
                        strategy_id=ord_obj.strategy_id if ord_obj else "MANUAL",
                        quantity=f.quantity,
                        entry_price=round(ae, 4),
                        exit_price=f.fill_price,
                        gross_pnl=gross,
                        transaction_cost=tot_cost,
                        slippage_cost=f.slippage_amount,
                        net_pnl=net,
                        return_pct=ret_pct,
                        entry_timestamp=entry_ts.get(sym, f.fill_timestamp),
                        exit_timestamp=f.fill_timestamp,
                    )
                )
        return trades

    @classmethod
    def build_comprehensive_summary(
        cls,
        account: PaperAccount,
        orders: List[PaperOrder],
        fills: List[PaperFill],
        positions: List[PaperPosition],
        snapshots: List[PaperAccountSnapshot],
        signals: Optional[List[Dict[str, Any]]] = None,
        session_date: Optional[str] = None,
    ) -> Dict[str, Any]:
        order_map = {o.order_id: o for o in orders}
        closed_trades = cls._closed_trades_from_fills(fills, order_map)

        # Filter snapshots/starting equity
        init_cap = account.initial_capital
        start_eq = init_cap
        if session_date and snapshots:
            prior = [s for s in snapshots if s.session_date < session_date]
            if prior:
                start_eq = prior[-1].total_equity
        elif snapshots and len(snapshots) > 1:
            start_eq = snapshots[-2].total_equity

        end_eq = account.total_equity
        daily_ret = round(((end_eq - start_eq) / start_eq) * 100.0, 2) if start_eq > 0 else 0.0
        cum_ret = round(((end_eq - init_cap) / init_cap) * 100.0, 2) if init_cap > 0 else 0.0
        max_dd = max([abs(s.drawdown_pct) for s in snapshots], default=0.0)
        cur_dd = abs(snapshots[-1].drawdown_pct) if snapshots else 0.0

        # Execution metrics
        submitted_cnt = len(orders)
        accepted_cnt = sum(1 for o in orders if o.accepted_at is not None)
        rej_cnt = sum(
            1 for o in orders if o.order_status in {PaperOrderStatus.REJECTED, PaperOrderStatus.RISK_REJECTED, PaperOrderStatus.BROKER_REJECTED}
        )
        can_cnt = sum(1 for o in orders if o.order_status == PaperOrderStatus.CANCELLED)
        exp_cnt = sum(1 for o in orders if o.order_status == PaperOrderStatus.EXPIRED)
        filled_cnt = sum(1 for o in orders if o.order_status == PaperOrderStatus.FILLED)
        partial_cnt = sum(1 for o in orders if o.order_status == PaperOrderStatus.PARTIALLY_FILLED)
        fill_rate_pct = round(((filled_cnt + partial_cnt) / max(1, accepted_cnt)) * 100.0, 2) if accepted_cnt > 0 else None

        exec_latencies_ms: List[float] = []
        for f in fills:
            o = order_map.get(f.order_id)
            if o and o.submitted_at:
                try:
                    t0 = datetime.fromisoformat(o.submitted_at)
                    t1 = datetime.fromisoformat(f.fill_timestamp)
                    exec_latencies_ms.append(max(0.0, (t1 - t0).total_seconds() * 1000.0))
                except Exception:
                    pass
        avg_exec_ms = round(sum(exec_latencies_ms) / len(exec_latencies_ms), 2) if exec_latencies_ms else None

        total_tx_costs = round(sum(f.cost_breakdown.total_transaction_cost for f in fills), 2)
        total_slippage = round(sum(f.slippage_amount for f in fills), 2)

        # Trade performance metrics
        total_trades = len(closed_trades)
        wins = [t for t in closed_trades if t.net_pnl > 0]
        losses = [t for t in closed_trades if t.net_pnl < 0]
        win_rate = round((len(wins) / total_trades) * 100.0, 2) if total_trades > 0 else None
        gross_win = sum(t.net_pnl for t in wins)
        gross_loss = abs(sum(t.net_pnl for t in losses))
        profit_factor = round(gross_win / gross_loss, 2) if gross_loss > 0 and wins else None
        expectancy = round(sum(t.net_pnl for t in closed_trades) / total_trades, 2) if total_trades > 0 else None
        avg_win = round(gross_win / len(wins), 2) if wins else None
        avg_loss = round(-gross_loss / len(losses), 2) if losses else None

        # Strategy attribution
        strat_groups: Dict[str, List[PaperClosedTrade]] = {}
        for t in closed_trades:
            strat_groups.setdefault(t.strategy_id or "MANUAL", []).append(t)
        strat_attr = []
        for sid, grp in sorted(strat_groups.items()):
            w = sum(1 for x in grp if x.net_pnl > 0)
            strat_attr.append(
                {
                    "strategy_id": sid,
                    "trades": len(grp),
                    "win_rate_pct": round((w / len(grp)) * 100.0, 2),
                    "net_pnl": round(sum(x.net_pnl for x in grp), 2),
                    "transaction_costs": round(sum(x.transaction_cost for x in grp), 2),
                }
            )

        sig_list = signals or []
        risk_rej_signals = sum(1 for s in sig_list if s.get("risk_decision") == "REJECTED")

        return {
            "account_id": account.account_id,
            "account_name": account.account_name,
            "account_type": account.account_type.value,
            "session_date": session_date or (snapshots[-1].session_date if snapshots else account.updated_at[:10]),
            "initial_capital": init_cap,
            "starting_equity": start_eq,
            "ending_equity": end_eq,
            "current_cash": account.current_cash,
            "available_cash": account.available_cash,
            "reserved_cash": account.reserved_cash,
            "deployed_capital": account.deployed_capital,
            "realized_pnl": account.realized_pnl,
            "unrealized_pnl": account.unrealized_pnl,
            "total_pnl": round(end_eq - init_cap, 2),
            "daily_return_pct": daily_ret,
            "cumulative_return_pct": cum_ret,
            "maximum_drawdown_pct": max_dd,
            "current_drawdown_pct": cur_dd,
            "orders_submitted": submitted_cnt,
            "orders_accepted": accepted_cnt,
            "orders_rejected": rej_cnt,
            "orders_cancelled": can_cnt,
            "orders_expired": exp_cnt,
            "orders_filled": filled_cnt,
            "orders_partially_filled": partial_cnt,
            "fills_count": len(fills),
            "fill_rate_pct": fill_rate_pct,
            "avg_execution_latency_ms": avg_exec_ms,
            "total_costs": total_tx_costs,
            "total_slippage": total_slippage,
            "total_closed_trades": total_trades,
            "winning_trades": len(wins),
            "losing_trades": len(losses),
            "win_rate_pct": win_rate,
            "average_win": avg_win,
            "average_loss": avg_loss,
            "profit_factor": profit_factor,
            "expectancy": expectancy,
            "signals_observed": len(sig_list),
            "risk_rejections": rej_cnt + risk_rej_signals,
            "kill_switch_state": account.kill_switch_state.value,
            "open_positions_count": sum(1 for p in positions if p.net_quantity > 0),
            "market_regime": snapshots[-1].market_regime if snapshots else "UNKNOWN",
            "strategy_attribution": strat_attr,
            "config_hash": account.config_hash,
            "disclaimer": "Paper trading simulates execution without real market impact; short-duration results do not establish live strategy profitability.",
        }

    @staticmethod
    def compare_paper_vs_backtest(paper_summary: Dict[str, Any], backtest: BacktestResult) -> Dict[str, Any]:
        """Compare live/forward paper execution & cost metrics against historical backtest."""
        bm = backtest.metrics
        return {
            "paper_account_id": paper_summary["account_id"],
            "backtest_id": backtest.run.backtest_id,
            "paper_cumulative_return_pct": paper_summary["cumulative_return_pct"],
            "backtest_total_return_pct": bm.total_return_pct,
            "paper_win_rate_pct": paper_summary["win_rate_pct"],
            "backtest_win_rate_pct": bm.win_rate_pct,
            "paper_avg_tx_cost_per_trade": (
                round(paper_summary["total_costs"] / max(1, paper_summary["total_closed_trades"]), 2)
                if paper_summary["total_closed_trades"] > 0
                else None
            ),
            "backtest_avg_tx_cost_per_trade": (
                round(bm.total_transaction_costs / max(1, bm.total_trades), 2)
                if bm.total_trades > 0
                else None
            ),
            "paper_config_hash": paper_summary.get("config_hash"),
            "backtest_config_hash": backtest.run.configuration_hash,
        }

