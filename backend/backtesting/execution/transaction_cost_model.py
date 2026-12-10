"""
Indian NSE Cash Equity Transaction Cost Model for PS-02 Backtesting & MockBroker.
Explicitly separates buy-side and sell-side charges with zero double-counting.
"""

from typing import Optional
from backend.backtesting.backtest_config import TransactionCostConfig
from backend.backtesting.schemas.execution_schema import OrderSide, CostBreakdown


class TransactionCostModel:
    """Computes configurable NSE cash-equity transaction charges per fill."""

    def __init__(self, config: Optional[TransactionCostConfig] = None):
        self.config = config or TransactionCostConfig()

    def calculate_costs(
        self,
        fill_price: float,
        quantity: int,
        side: OrderSide,
        slippage_cost: float = 0.0,
    ) -> CostBreakdown:
        """Compute itemized statutory and brokerage costs for a single fill."""
        trade_value = max(0.0, fill_price * quantity)
        if trade_value <= 0:
            return CostBreakdown(slippage_cost=slippage_cost)

        c = self.config
        raw_brokerage = trade_value * (c.brokerage_pct / 100.0)
        brokerage = max(c.min_brokerage_inr, raw_brokerage) if (c.brokerage_pct > 0 or c.min_brokerage_inr > 0) else 0.0

        stt_rate = c.stt_buy_pct if side == OrderSide.BUY else c.stt_sell_pct
        stt = trade_value * (stt_rate / 100.0)

        exchange_charges = trade_value * (c.exchange_txn_pct / 100.0)
        sebi_charges = trade_value * (c.sebi_turnover_pct / 100.0)
        stamp_duty = trade_value * (c.stamp_duty_buy_pct / 100.0) if side == OrderSide.BUY else 0.0

        taxable_services = brokerage + exchange_charges + sebi_charges
        gst = taxable_services * (c.gst_pct / 100.0)

        total_cost = round(brokerage + stt + exchange_charges + sebi_charges + stamp_duty + gst, 2)

        return CostBreakdown(
            brokerage=round(brokerage, 2),
            stt=round(stt, 2),
            exchange_charges=round(exchange_charges, 2),
            sebi_charges=round(sebi_charges, 2),
            stamp_duty=round(stamp_duty, 2),
            gst=round(gst, 2),
            total_transaction_cost=total_cost,
            slippage_cost=round(slippage_cost, 2),
        )

