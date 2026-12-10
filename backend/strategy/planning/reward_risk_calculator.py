"""
Reward-to-Risk & Transaction Cost Calculator for PS-02 Trade Planning Engine.
"""

from typing import Tuple, Optional
from backend.strategy.strategy_config import StrategyConfig


class RewardRiskCalculator:
    """Computes risk per share, reward per share, R:R ratio, and assumed round-trip cost %."""

    @staticmethod
    def calculate(
        entry_price: float,
        stop_loss: float,
        target_price: float,
    ) -> Tuple[float, float, float, Optional[str]]:
        """
        Compute exact long-only RiskPerShare, RewardPerShare, and RRR.
        Returns (risk_per_share, reward_per_share, rrr, error_if_invalid).
        """
        risk_per_share = round(entry_price - stop_loss, 4)
        reward_per_share = round(target_price - entry_price, 4)

        if risk_per_share <= 0:
            return risk_per_share, reward_per_share, 0.0, f"NON_POSITIVE_RISK:{risk_per_share}"
        if reward_per_share <= 0:
            return risk_per_share, reward_per_share, 0.0, f"NON_POSITIVE_REWARD:{reward_per_share}"

        rrr = round(reward_per_share / risk_per_share, 3)
        return risk_per_share, reward_per_share, rrr, None

    @staticmethod
    def estimate_roundtrip_cost_pct(config: StrategyConfig) -> float:
        """
        Estimate total assumed round-trip transaction cost + slippage %
        using configurable ExecutionCostConfig assumptions.
        """
        c = config.execution_costs
        # Two-sided brokerage + STT + exchange + SEBI + buy-side stamp duty + GST on service fees
        service_pct = 2.0 * (c.brokerage_pct + c.exchange_txn_pct + c.sebi_turnover_pct)
        gst_pct = service_pct * (c.gst_on_charges_pct / 100.0)
        taxes_pct = (2.0 * c.stt_pct) + c.stamp_duty_buy_pct + gst_pct
        slippage_pct = 2.0 * (c.assumed_slippage_bps / 100.0)
        return round(service_pct + taxes_pct + slippage_pct, 4)

