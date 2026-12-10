"""
Portfolio-Level Risk Validator for PS-02 Risk Management Engine.
Validates open position counts, duplicate holdings, capital availability,
and aggregate portfolio exposure limits.
"""

from typing import Dict, List, Tuple, Optional
from backend.strategy.schemas.trade_plan_schema import TradePlan
from backend.risk.risk_config import RiskConfig
from backend.risk.schemas.risk_schema import PortfolioState


class PortfolioRiskValidator:
    """Validates portfolio capacity, capital availability, and total exposure."""

    def __init__(self, config: Optional[RiskConfig] = None):
        self.config = config or RiskConfig()

    def validate_pre_sizing(self, plan: TradePlan, portfolio: PortfolioState) -> Tuple[bool, Dict[str, str], List[str]]:
        """Validate open position count and duplicate position policy before sizing."""
        checks: Dict[str, str] = {
            "open_position_limit": "PASS",
            "duplicate_position": "PASS",
        }
        reasons: List[str] = []

        if len(portfolio.open_positions) >= self.config.max_open_positions:
            checks["open_position_limit"] = "FAIL"
            reasons.append(
                f"MAX_OPEN_POSITIONS_REACHED ({len(portfolio.open_positions)} >= {self.config.max_open_positions})"
            )

        if not self.config.allow_pyramiding_same_symbol:
            open_syms = {p.symbol.upper() for p in portfolio.open_positions}
            if plan.symbol.upper() in open_syms:
                checks["duplicate_position"] = "FAIL"
                reasons.append(f"DUPLICATE_OPEN_POSITION_NOT_ALLOWED:{plan.symbol}")

        return len(reasons) == 0, checks, reasons

    def validate_post_sizing(
        self,
        plan: TradePlan,
        portfolio: PortfolioState,
        proposed_qty: int,
    ) -> Tuple[bool, float, Dict[str, str], List[str]]:
        """
        Verify capital availability and total projected portfolio exposure
        after position sizing. Returns (passed, projected_exposure_pct, checks, reasons).
        """
        checks: Dict[str, str] = {
            "capital_availability": "PASS",
            "portfolio_exposure": "PASS",
        }
        reasons: List[str] = []

        capital_needed = round(proposed_qty * plan.entry_price, 2)
        if proposed_qty < self.config.min_trade_quantity or capital_needed > portfolio.available_capital + 1e-6:
            checks["capital_availability"] = "FAIL"
            reasons.append(
                f"INSUFFICIENT_CAPITAL: need ₹{capital_needed:,.2f}, available ₹{portfolio.available_capital:,.2f}"
            )

        current_invested = (
            sum(p.market_value for p in portfolio.open_positions)
            if portfolio.open_positions
            else portfolio.invested_capital
        )
        projected_invested = current_invested + capital_needed
        projected_exp_pct = (
            round((projected_invested / portfolio.account_equity) * 100.0, 2)
            if portfolio.account_equity > 0
            else 100.0
        )

        if projected_exp_pct > self.config.max_portfolio_exposure_pct + 0.01:
            checks["portfolio_exposure"] = "FAIL"
            reasons.append(
                f"PORTFOLIO_EXPOSURE_EXCEEDED: {projected_exp_pct:.2f}% > {self.config.max_portfolio_exposure_pct:.2f}%"
            )

        return len(reasons) == 0, projected_exp_pct, checks, reasons

