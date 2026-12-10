"""
Risk-Based & Capital-Constrained Position Sizer for PS-02 Risk Management Engine.
Computes whole-share cash-equity quantities respecting risk per trade,
available capital, single-position cap, portfolio exposure headroom, and sector headroom.
"""

import math
from typing import Dict, Any, Optional, Tuple, List
from backend.strategy.schemas.trade_plan_schema import TradePlan
from backend.risk.risk_config import RiskConfig
from backend.risk.schemas.risk_schema import PortfolioState


class PositionSizingResult:
    """Encapsulates position sizing calculation details."""

    def __init__(
        self,
        final_quantity: int,
        qty_by_risk: int,
        qty_by_capital: int,
        qty_by_position_cap: int,
        qty_by_portfolio_headroom: int,
        qty_by_sector_headroom: int,
        was_capped_from_risk_qty: bool,
        cap_warnings: List[str],
        rejection_reason: Optional[str] = None,
    ):
        self.final_quantity = final_quantity
        self.qty_by_risk = qty_by_risk
        self.qty_by_capital = qty_by_capital
        self.qty_by_position_cap = qty_by_position_cap
        self.qty_by_portfolio_headroom = qty_by_portfolio_headroom
        self.qty_by_sector_headroom = qty_by_sector_headroom
        self.was_capped_from_risk_qty = was_capped_from_risk_qty
        self.cap_warnings = cap_warnings
        self.rejection_reason = rejection_reason

    def to_dict(self) -> Dict[str, Any]:
        return {
            "final_quantity": self.final_quantity,
            "qty_by_risk": self.qty_by_risk,
            "qty_by_capital": self.qty_by_capital,
            "qty_by_position_cap": self.qty_by_position_cap,
            "qty_by_portfolio_headroom": self.qty_by_portfolio_headroom,
            "qty_by_sector_headroom": self.qty_by_sector_headroom,
            "was_capped_from_risk_qty": self.was_capped_from_risk_qty,
        }


class PositionSizer:
    """Whole-share deterministic position sizing engine."""

    def __init__(self, config: Optional[RiskConfig] = None):
        self.config = config or RiskConfig()

    def calculate_size(
        self,
        plan: TradePlan,
        portfolio: PortfolioState,
        current_sector_invested: float = 0.0,
        sector_cap_pct: Optional[float] = None,
    ) -> PositionSizingResult:
        """
        Compute final whole-share quantity bounded by risk, capital, and exposure caps.
        """
        entry = plan.entry_price
        stop = plan.stop_loss
        risk_per_share = entry - stop

        if entry <= 0 or risk_per_share <= 0:
            return PositionSizingResult(
                0, 0, 0, 0, 0, 0, False, [], rejection_reason="INVALID_ENTRY_OR_RISK_PER_SHARE"
            )

        equity = portfolio.account_equity
        max_risk_amt = equity * (self.config.max_risk_per_trade_pct / 100.0)
        qty_by_risk = math.floor(max_risk_amt / risk_per_share)

        qty_by_capital = math.floor(max(0.0, portfolio.available_capital) / entry)

        max_pos_cap = equity * (self.config.max_single_position_pct / 100.0)
        qty_by_pos_cap = math.floor(max_pos_cap / entry)

        # Portfolio exposure headroom
        current_invested = (
            sum(p.market_value for p in portfolio.open_positions)
            if portfolio.open_positions
            else portfolio.invested_capital
        )
        max_total_inv = equity * (self.config.max_portfolio_exposure_pct / 100.0)
        rem_port_headroom = max(0.0, max_total_inv - current_invested)
        qty_by_port_headroom = math.floor(rem_port_headroom / entry)

        # Sector exposure headroom
        eff_sector_cap_pct = sector_cap_pct if sector_cap_pct is not None else self.config.max_sector_exposure_pct
        max_sec_inv = equity * (eff_sector_cap_pct / 100.0)
        rem_sec_headroom = max(0.0, max_sec_inv - current_sector_invested)
        qty_by_sec_headroom = math.floor(rem_sec_headroom / entry)

        final_qty = min(
            qty_by_risk,
            qty_by_capital,
            qty_by_pos_cap,
            qty_by_port_headroom,
            qty_by_sec_headroom,
        )

        warnings: List[str] = []
        was_capped = False
        if 0 < final_qty < qty_by_risk:
            was_capped = True
            if final_qty == qty_by_pos_cap:
                warnings.append(f"Quantity capped from {qty_by_risk} to {final_qty} by max_single_position_pct ({self.config.max_single_position_pct}%)")
            elif final_qty == qty_by_capital:
                warnings.append(f"Quantity capped from {qty_by_risk} to {final_qty} by available_capital")
            elif final_qty == qty_by_port_headroom:
                warnings.append(f"Quantity capped from {qty_by_risk} to {final_qty} by portfolio exposure headroom")
            elif final_qty == qty_by_sec_headroom:
                warnings.append(f"Quantity capped from {qty_by_risk} to {final_qty} by sector exposure headroom")

        rejection = None
        if final_qty < self.config.min_trade_quantity:
            if qty_by_capital == 0:
                rejection = "INSUFFICIENT_CAPITAL_FOR_SINGLE_SHARE"
            elif qty_by_port_headroom == 0:
                rejection = "PORTFOLIO_EXPOSURE_LIMIT_REACHED"
            elif qty_by_sec_headroom == 0:
                rejection = "SECTOR_EXPOSURE_LIMIT_REACHED"
            elif qty_by_pos_cap == 0:
                rejection = "SINGLE_SHARE_EXCEEDS_MAX_POSITION_ALLOCATION"
            else:
                rejection = "ZERO_CALCULATED_QUANTITY"

        return PositionSizingResult(
            final_quantity=max(0, final_qty),
            qty_by_risk=qty_by_risk,
            qty_by_capital=qty_by_capital,
            qty_by_position_cap=qty_by_pos_cap,
            qty_by_portfolio_headroom=qty_by_port_headroom,
            qty_by_sector_headroom=qty_by_sec_headroom,
            was_capped_from_risk_qty=was_capped,
            cap_warnings=warnings,
            rejection_reason=rejection,
        )

