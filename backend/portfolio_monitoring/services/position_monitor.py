"""
Position Monitoring builder for PS-05 Portfolio Monitoring Engine.
Combines authoritative PS-03 PaperPosition state with PS-04 MarketMark observations,
computing per-position unrealized P&L, holding duration, sector/strategy attribution,
and stop-loss proximity without mutating PS-03 records or inventing missing prices.
"""

from datetime import datetime
from typing import Dict, List, Optional

from backend.paper_trading.schemas.fill_schema import PaperPosition
from backend.portfolio_monitoring.config import PortfolioMonitoringConfig
from backend.portfolio_monitoring.schemas import (
    MarketMark,
    MonitoredPosition,
    PositionMonitorStatus,
)
from backend.utils.helpers import MARKET_TZ, get_current_ist_time


def _parse_iso(ts: Optional[str]) -> Optional[datetime]:
    if not ts:
        return None
    try:
        dt = datetime.fromisoformat(ts)
        if dt.tzinfo is None:
            dt = MARKET_TZ.localize(dt)
        return dt.astimezone(MARKET_TZ)
    except Exception:
        return None


class PositionMonitor:
    """Builds read-only monitored position views anchored to PS-03 + PS-04."""

    def __init__(self, config: Optional[PortfolioMonitoringConfig] = None):
        self.config = config or PortfolioMonitoringConfig()

    def build_positions(
        self,
        positions: List[PaperPosition],
        marks: Dict[str, MarketMark],
        sector_map: Optional[Dict[str, str]] = None,
        stop_target_map: Optional[Dict[str, Dict[str, Optional[float]]]] = None,
        cash_balance: float = 0.0,
        as_of: Optional[datetime] = None,
    ) -> List[MonitoredPosition]:
        eval_dt = as_of or get_current_ist_time()
        sector_lookup = sector_map or {}
        plan_lookup = stop_target_map or {}
        allow_stale = self.config.valuation.allow_stale_last_known_mark

        prelim: List[MonitoredPosition] = []
        total_invested_cost = sum(float(p.total_acquisition_cost) for p in positions)
        all_valid = True
        total_known_mv = 0.0

        for pos in sorted(positions, key=lambda x: x.symbol):
            mark = marks.get(pos.symbol)
            cost_basis = round(float(pos.average_entry_price) * int(pos.net_quantity), 4)
            entry_dt = _parse_iso(pos.entry_timestamp)
            hold_sec = (
                max(0.0, (eval_dt.astimezone(MARKET_TZ) - entry_dt).total_seconds())
                if entry_dt is not None
                else None
            )
            sector = (
                pos.sector.strip()
                if pos.sector and pos.sector.strip()
                else sector_lookup.get(pos.symbol, "UNKNOWN")
            )
            strategy_id = (
                pos.strategy_id.strip()
                if pos.strategy_id and pos.strategy_id.strip()
                else "UNKNOWN"
            )
            sl = plan_lookup.get(pos.symbol, {}).get("stop_loss")
            tp = plan_lookup.get(pos.symbol, {}).get("target_price")

            if mark is None or not mark.is_valid or mark.price is None or (mark.is_stale and not allow_stale):
                all_valid = False
                if mark is not None and mark.quality_status == "INVALID":
                    st = PositionMonitorStatus.PRICE_INVALID
                    note = mark.issue_reason or "PS-04 quote rejected as INVALID."
                elif mark is not None and mark.is_stale and not allow_stale:
                    st = PositionMonitorStatus.PRICE_MISSING
                    note = "Stale mark disallowed by config (allow_stale_last_known_mark=False)."
                else:
                    st = PositionMonitorStatus.PRICE_MISSING
                    note = mark.issue_reason if mark else "No PS-04 market observation available."

                prelim.append(
                    MonitoredPosition(
                        position_id=pos.position_id,
                        account_id=pos.account_id,
                        symbol=pos.symbol,
                        net_quantity=int(pos.net_quantity),
                        reserved_sell_quantity=int(pos.reserved_sell_quantity or 0),
                        unreserved_quantity=max(0, int(pos.net_quantity) - int(pos.reserved_sell_quantity or 0)),
                        average_entry_price=float(pos.average_entry_price),
                        cost_basis=round(cost_basis, 2),
                        current_price=None,
                        previous_close=mark.previous_close if mark else None,
                        market_value=None,
                        unrealized_pnl=None,
                        unrealized_pnl_pct=None,
                        intraday_pnl=None,
                        realized_pnl=float(pos.realized_pnl),
                        entry_costs_paid=float(pos.entry_costs_paid),
                        exit_costs_paid=float(pos.exit_costs_paid),
                        slippage_paid=float(pos.slippage_paid),
                        allocation_pct_of_equity=None,
                        allocation_pct_of_invested=(
                            round((cost_basis / total_invested_cost) * 100.0, 2)
                            if total_invested_cost > 0
                            else 0.0
                        ),
                        sector=sector,
                        strategy_id=strategy_id,
                        entry_timestamp=pos.entry_timestamp,
                        holding_duration_seconds=round(hold_sec, 1) if hold_sec is not None else None,
                        stop_loss=sl,
                        target_price=tp,
                        distance_to_stop_pct=None,
                        status=st,
                        price_timestamp=mark.event_timestamp if mark else None,
                        price_source=mark.provider if mark else "UNAVAILABLE",
                        freshness_seconds=mark.freshness_seconds if mark else None,
                        freshness_category=mark.freshness_category if mark else "MISSING",
                        data_mode=mark.data_mode if mark else "UNKNOWN",
                        is_stale=bool(mark.is_stale) if mark else False,
                        is_delayed=bool(mark.is_delayed) if mark else False,
                        is_missing_price=True,
                        valuation_note=note,
                    )
                )
                continue

            px = float(mark.price)
            mv = round(px * int(pos.net_quantity), 2)
            total_known_mv += mv
            unr = round((px - float(pos.average_entry_price)) * int(pos.net_quantity), 2)
            unr_pct = round((unr / cost_basis) * 100.0, 4) if cost_basis > 0 else 0.0
            intra = (
                round((px - float(mark.previous_close)) * int(pos.net_quantity), 2)
                if mark.previous_close is not None and mark.previous_close > 0
                else None
            )
            dist_sl = round(((px - sl) / px) * 100.0, 2) if sl is not None and px > 0 else None

            if mark.freshness_category == "MARKET_CLOSED_MARK":
                st = PositionMonitorStatus.MARKET_CLOSED_MARK
                note = "Valued from latest closed-session mark."
            elif mark.is_stale:
                st = PositionMonitorStatus.OPEN_STALE
                note = f"PROVISIONAL: PS-04 observation is STALE ({mark.freshness_seconds:.0f}s old)." if mark.freshness_seconds is not None else "PROVISIONAL: STALE mark."
            elif mark.is_delayed:
                st = PositionMonitorStatus.OPEN_DELAYED
                note = f"PS-04 observation is DELAYED ({mark.freshness_seconds:.0f}s old)." if mark.freshness_seconds is not None else "PS-04 observation is DELAYED."
            else:
                st = PositionMonitorStatus.OPEN_VALID
                note = "Fresh PS-04 market mark."

            prelim.append(
                MonitoredPosition(
                    position_id=pos.position_id,
                    account_id=pos.account_id,
                    symbol=pos.symbol,
                    net_quantity=int(pos.net_quantity),
                    reserved_sell_quantity=int(pos.reserved_sell_quantity or 0),
                    unreserved_quantity=max(0, int(pos.net_quantity) - int(pos.reserved_sell_quantity or 0)),
                    average_entry_price=float(pos.average_entry_price),
                    cost_basis=round(cost_basis, 2),
                    current_price=px,
                    previous_close=mark.previous_close,
                    market_value=mv,
                    unrealized_pnl=unr,
                    unrealized_pnl_pct=unr_pct,
                    intraday_pnl=intra,
                    realized_pnl=float(pos.realized_pnl),
                    entry_costs_paid=float(pos.entry_costs_paid),
                    exit_costs_paid=float(pos.exit_costs_paid),
                    slippage_paid=float(pos.slippage_paid),
                    allocation_pct_of_equity=None,  # Backfilled below once total_equity verified
                    allocation_pct_of_invested=(
                        round((cost_basis / total_invested_cost) * 100.0, 2)
                        if total_invested_cost > 0
                        else 0.0
                    ),
                    sector=sector,
                    strategy_id=strategy_id,
                    entry_timestamp=pos.entry_timestamp,
                    holding_duration_seconds=round(hold_sec, 1) if hold_sec is not None else None,
                    stop_loss=sl,
                    target_price=tp,
                    distance_to_stop_pct=dist_sl,
                    status=st,
                    price_timestamp=mark.event_timestamp,
                    price_source=mark.provider,
                    freshness_seconds=mark.freshness_seconds,
                    freshness_category=mark.freshness_category,
                    data_mode=mark.data_mode,
                    is_stale=mark.is_stale,
                    is_delayed=mark.is_delayed,
                    is_missing_price=False,
                    valuation_note=note,
                )
            )

        if all_valid:
            total_eq = cash_balance + total_known_mv
            if total_eq > 0:
                for mp in prelim:
                    if mp.market_value is not None:
                        mp.allocation_pct_of_equity = round((mp.market_value / total_eq) * 100.0, 2)
                    if total_known_mv > 0 and mp.market_value is not None:
                        mp.allocation_pct_of_invested = round((mp.market_value / total_known_mv) * 100.0, 2)

        return prelim
