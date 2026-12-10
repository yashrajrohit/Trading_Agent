"""
Position Manager for PS-02 Event-Driven Backtesting Engine.
Manages position opening strictly from confirmed fills, stop-loss / target / gap exits,
same-candle stop-vs-target ambiguity resolution, max holding period exits, and trade ledger creation.
"""

from typing import Dict, List, Optional, Tuple, Any

from backend.backtesting.backtest_config import AmbiguityPolicy, ExecutionConfig
from backend.backtesting.execution.execution_simulator import ExecutionSimulator
from backend.backtesting.schemas.execution_schema import (
    SimulatedOrder,
    SimulatedFill,
    OrderType,
    OrderSide,
    OrderStatus,
)
from backend.backtesting.schemas.portfolio_schema import (
    SimulatedPosition,
    PositionStatus,
    BacktestTrade,
)


class PositionManager:
    """Manages active and closed positions throughout their lifecycle."""

    def __init__(self, backtest_id: str, execution_config: Optional[ExecutionConfig] = None):
        self.backtest_id = backtest_id
        self.exec_config = execution_config or ExecutionConfig()
        self.positions: Dict[str, SimulatedPosition] = {}
        self.closed_trades: List[BacktestTrade] = []
        self._pos_seq = 0
        self._trade_seq = 0

    def get_open_positions(self) -> List[SimulatedPosition]:
        return [p for p in self.positions.values() if p.remaining_quantity > 0 and p.position_status != PositionStatus.CLOSED]

    def open_or_add_from_fill(
        self,
        fill: SimulatedFill,
        order: SimulatedOrder,
        entry_regime: str = "UNKNOWN",
    ) -> SimulatedPosition:
        """Open a new position (or accumulate partial fill for same entry order)."""
        # Check if partial fill already created a position for this entry_order_id
        for pos in self.positions.values():
            if pos.entry_order_id == order.order_id and pos.position_status != PositionStatus.CLOSED:
                prev_qty = pos.quantity
                new_qty = prev_qty + fill.quantity
                avg_entry = ((pos.entry_price * prev_qty) + (fill.fill_price * fill.quantity)) / new_qty
                pos.quantity = new_qty
                pos.remaining_quantity += fill.quantity
                pos.entry_price = round(avg_entry, 4)
                pos.entry_cost = round(pos.entry_cost + fill.transaction_cost, 2)
                pos.slippage_cost = round(pos.slippage_cost + fill.slippage, 2)
                pos.last_mark_price = fill.fill_price
                return pos

        self._pos_seq += 1
        pos_id = f"POS_{fill.fill_date.replace('-', '')}_{self._pos_seq:05d}"
        stop_px = order.planned_stop_loss if order.planned_stop_loss > 0 else round(fill.fill_price * 0.95, 2)
        target_px = order.planned_target_price if order.planned_target_price > 0 else round(fill.fill_price * 1.10, 2)
        rps = max(0.01, round(fill.fill_price - stop_px, 4))

        pos = SimulatedPosition(
            position_id=pos_id,
            symbol=fill.symbol,
            strategy_id=order.strategy_id,
            entry_order_id=order.order_id,
            entry_timestamp=fill.fill_timestamp,
            entry_date=fill.fill_date,
            entry_price=fill.fill_price,
            quantity=fill.quantity,
            remaining_quantity=fill.quantity,
            stop_loss=stop_px,
            target_price=target_px,
            risk_per_share=rps,
            sector=order.sector,
            sector_is_missing=order.sector_is_missing,
            entry_regime=entry_regime,
            entry_cost=fill.transaction_cost,
            slippage_cost=fill.slippage,
            last_mark_price=fill.fill_price,
            holding_sessions=0,
            position_status=PositionStatus.OPEN,
        )
        self.positions[pos_id] = pos
        return pos

    def _execute_exit(
        self,
        pos: SimulatedPosition,
        exit_qty: int,
        exit_order_type: OrderType,
        ref_exit_price: Optional[float],
        exit_reason: str,
        date_str: str,
        bar: Dict[str, Any],
        exec_sim: ExecutionSimulator,
    ) -> Optional[SimulatedFill]:
        """Submit and immediately process a protective or scheduled exit order on `bar`."""
        exit_order_id = f"ORD_EXIT_{pos.position_id}_{date_str.replace('-', '')}_{self._trade_seq + 1:04d}"
        exit_order = SimulatedOrder(
            order_id=exit_order_id,
            backtest_id=self.backtest_id,
            trade_plan_id=pos.entry_order_id,
            signal_id=pos.entry_order_id,
            symbol=pos.symbol,
            strategy_id=pos.strategy_id,
            order_type=exit_order_type,
            side=OrderSide.SELL,
            quantity=exit_qty,
            limit_price=(ref_exit_price if exit_order_type == OrderType.LIMIT else None),
            stop_price=(ref_exit_price if exit_order_type == OrderType.STOP_MARKET else None),
            submitted_at=f"{date_str}T09:15:00+05:30",
            eligible_execution_date=date_str,
        )

        # If closing at session close (max_holding_period / liquidation), simulate fill at close price
        if exit_reason in {"MAX_HOLDING_PERIOD", "END_OF_BACKTEST_LIQUIDATION"}:
            close_bar = {**bar, "open": float(bar["close"])}
            exec_sim.submit_order(exit_order)
            fills = exec_sim.process_market_event(date_str, {pos.symbol: close_bar})
        else:
            exec_sim.submit_order(exit_order)
            fills = exec_sim.process_market_event(date_str, {pos.symbol: bar})

        if not fills:
            # Cancel unfilled exit order so position remains cleanly tracked
            exec_sim.cancel_order(exit_order_id, reason="EXIT_UNFILLED_VOLUME_OR_LIMIT")
            return None

        fill = fills[0]
        actual_exit_qty = fill.quantity
        entry_cost_alloc = round(pos.entry_cost * (actual_exit_qty / max(1, pos.quantity)), 2)
        total_tx_cost = round(entry_cost_alloc + fill.transaction_cost, 2)
        gross_pnl = round((fill.fill_price - pos.entry_price) * actual_exit_qty, 2)
        net_pnl = round(gross_pnl - total_tx_cost, 2)
        ret_pct = round((net_pnl / (pos.entry_price * actual_exit_qty)) * 100.0, 2) if pos.entry_price > 0 else 0.0
        risk_amt = round(pos.risk_per_share * actual_exit_qty, 2)
        r_mult = round(net_pnl / risk_amt, 3) if risk_amt > 0 else None

        pos.remaining_quantity -= actual_exit_qty
        pos.exit_cost = round(pos.exit_cost + fill.transaction_cost, 2)
        pos.slippage_cost = round(pos.slippage_cost + fill.slippage, 2)
        pos.realized_pnl = round(pos.realized_pnl + net_pnl, 2)
        pos.last_mark_price = fill.fill_price

        final_reason = f"{exit_reason}_GAP_THROUGH" if fill.is_gap_through and exit_reason == "STOP_LOSS" else exit_reason

        if pos.remaining_quantity <= 0:
            pos.remaining_quantity = 0
            pos.position_status = PositionStatus.CLOSED
            pos.exit_date = date_str
            pos.exit_timestamp = fill.fill_timestamp
            pos.exit_price = fill.fill_price
            pos.exit_reason = final_reason
            pos.unrealized_pnl = 0.0
        else:
            pos.position_status = PositionStatus.PARTIALLY_CLOSED

        self._trade_seq += 1
        trade = BacktestTrade(
            trade_id=f"TRD_{self.backtest_id}_{self._trade_seq:05d}",
            backtest_id=self.backtest_id,
            position_id=pos.position_id,
            symbol=pos.symbol,
            strategy_id=pos.strategy_id,
            entry_date=pos.entry_date,
            exit_date=date_str,
            entry_price=pos.entry_price,
            exit_price=fill.fill_price,
            quantity=actual_exit_qty,
            gross_pnl=gross_pnl,
            transaction_cost=total_tx_cost,
            slippage_cost=round(fill.slippage, 2),
            net_pnl=net_pnl,
            return_pct=ret_pct,
            risk_amount=risk_amt,
            realized_r_multiple=r_mult,
            holding_period=max(1, pos.holding_sessions),
            exit_reason=final_reason,
            entry_regime=pos.entry_regime,
            sector=pos.sector,
        )
        self.closed_trades.append(trade)
        return fill

    def process_session_exits(
        self,
        date_str: str,
        market_bars: Dict[str, Dict[str, Any]],
        exec_sim: ExecutionSimulator,
        is_final_session: bool = False,
        entered_today_ids: Optional[set] = None,
    ) -> Tuple[List[SimulatedFill], List[str]]:
        """
        Check stops, targets, ambiguity, max holding period, and end-of-backtest exits.
        Returns (exit_fills, exit_logs).
        """
        exit_fills: List[SimulatedFill] = []
        logs: List[str] = []
        entered_today = entered_today_ids or set()

        for pos in sorted(self.get_open_positions(), key=lambda p: (p.entry_date, p.symbol, p.position_id)):
            bar = market_bars.get(pos.symbol)
            if bar is None or bar.get("open") is None or bar.get("high") is None or bar.get("low") is None:
                continue

            pos.holding_sessions += 1
            b_open = float(bar["open"])
            b_high = float(bar["high"])
            b_low = float(bar["low"])

            stop_touched = (b_open <= pos.stop_loss) or (b_low <= pos.stop_loss)
            # For an intraday LIMIT dip entry on the current session, we cannot know if the
            # candle high happened before or after entry; prevent false same-day target exits.
            if pos.position_id in entered_today:
                target_touched = False
            else:
                target_touched = (b_open >= pos.target_price) or (b_high >= pos.target_price)

            # Ambiguity check when both stop & target lie inside the same daily candle
            if stop_touched and target_touched:
                exec_sim.stats.ambiguous_same_candle_events += 1
                policy = self.exec_config.ambiguous_candle_policy
                logs.append(f"AMBIGUOUS_CANDLE {pos.symbol} on {date_str}: both stop ({pos.stop_loss}) and target ({pos.target_price}) touched; policy={policy.value}")

                if policy == AmbiguityPolicy.CONSERVATIVE_STOP_FIRST:
                    target_touched = False
                elif policy == AmbiguityPolicy.OPTIMISTIC_TARGET_FIRST:
                    stop_touched = False
                elif policy == AmbiguityPolicy.SKIP_AMBIGUOUS_TRADE:
                    continue

            fill: Optional[SimulatedFill] = None
            if stop_touched:
                fill = self._execute_exit(
                    pos, pos.remaining_quantity, OrderType.STOP_MARKET, pos.stop_loss,
                    "STOP_LOSS", date_str, bar, exec_sim,
                )
            elif target_touched:
                fill = self._execute_exit(
                    pos, pos.remaining_quantity, OrderType.LIMIT, pos.target_price,
                    "TARGET_HIT", date_str, bar, exec_sim,
                )
            elif (
                self.exec_config.max_holding_period_days is not None
                and pos.holding_sessions >= self.exec_config.max_holding_period_days
            ):
                fill = self._execute_exit(
                    pos, pos.remaining_quantity, OrderType.MARKET, None,
                    "MAX_HOLDING_PERIOD", date_str, bar, exec_sim,
                )
            elif is_final_session and self.exec_config.liquidate_on_backtest_end:
                fill = self._execute_exit(
                    pos, pos.remaining_quantity, OrderType.MARKET, None,
                    "END_OF_BACKTEST_LIQUIDATION", date_str, bar, exec_sim,
                )

            if fill:
                exit_fills.append(fill)

        return exit_fills, logs
