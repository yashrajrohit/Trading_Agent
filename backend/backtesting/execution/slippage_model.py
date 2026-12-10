"""
Deterministic Slippage Model for PS-02 Execution Simulator & MockBroker.
"""

from typing import Tuple, Optional
from backend.backtesting.backtest_config import SlippageConfig
from backend.backtesting.schemas.execution_schema import OrderSide


class SlippageModel:
    """Computes deterministic adverse execution slippage."""

    def __init__(self, config: Optional[SlippageConfig] = None):
        self.config = config or SlippageConfig()

    def apply_slippage(
        self,
        reference_price: float,
        side: OrderSide,
        order_quantity: int,
        session_volume: Optional[float] = None,
        atr_pct: Optional[float] = None,
    ) -> Tuple[float, float, float, float]:
        """
        Compute adverse fill price after slippage.
        For BUY: fill_price >= reference_price.
        For SELL: fill_price <= reference_price.
        Returns (fill_price, per_share_slippage, total_slippage_cost, effective_bps).
        """
        if reference_price <= 0 or order_quantity <= 0:
            return reference_price, 0.0, 0.0, 0.0

        mtype = self.config.model_type
        if mtype == "FIXED_BPS":
            rate = self.config.fixed_bps / 10_000.0
        elif mtype == "PERCENTAGE":
            rate = self.config.percentage / 100.0
        elif mtype == "VOLUME_PARTICIPATION":
            base = self.config.fixed_bps / 10_000.0
            part = (order_quantity / session_volume) if (session_volume and session_volume > 0) else 0.0
            rate = base + (self.config.volume_impact_coeff * part)
        elif mtype == "VOLATILITY_ADJUSTED":
            base = self.config.fixed_bps / 10_000.0
            vol_add = (self.config.volatility_coeff * (atr_pct / 100.0)) if (atr_pct and atr_pct > 0) else 0.0
            rate = base + vol_add
        else:
            rate = 0.0

        rate = max(0.0, rate)
        if side == OrderSide.BUY:
            fill_price = round(reference_price * (1.0 + rate), 4)
            per_share_slip = max(0.0, fill_price - reference_price)
        else:
            fill_price = round(max(0.01, reference_price * (1.0 - rate)), 4)
            per_share_slip = max(0.0, reference_price - fill_price)

        total_slip_cost = round(per_share_slip * order_quantity, 2)
        eff_bps = round(rate * 10_000.0, 2)
        return fill_price, round(per_share_slip, 4), total_slip_cost, eff_bps

