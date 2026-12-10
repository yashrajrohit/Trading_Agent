"""
Trade-Level Risk Validator for PS-02 Risk Management Engine.
Validates schema integrity, price validity, stop-loss boundaries, and reward-to-risk.
"""

import math
from typing import Dict, List, Tuple, Optional
from backend.strategy.schemas.trade_plan_schema import TradePlan, PlanStatus
from backend.strategy.schemas.signal_schema import TradeDirection
from backend.risk.risk_config import RiskConfig


class TradeRiskValidator:
    """Validates single-trade mathematical and guardrail constraints."""

    def __init__(self, config: Optional[RiskConfig] = None):
        self.config = config or RiskConfig()

    def validate(self, plan: TradePlan) -> Tuple[bool, Dict[str, str], List[str]]:
        """
        Execute trade-level validation checks.
        Returns (passed_all, checks_status_map, rejection_reasons).
        """
        checks: Dict[str, str] = {
            "schema_plan_status": "PASS",
            "trade_validity": "PASS",
            "stop_loss": "PASS",
            "reward_risk": "PASS",
        }
        reasons: List[str] = []

        # 1. Plan Status & Direction
        if plan.plan_status != PlanStatus.VALID or plan.direction != TradeDirection.LONG:
            checks["schema_plan_status"] = "FAIL"
            reasons.append(f"PLAN_NOT_VALID_OR_NON_LONG (status={plan.plan_status.value}, dir={plan.direction.value})")

        # 2. Finite & Positive Prices
        prices = [plan.entry_price, plan.stop_loss, plan.target_price]
        if any(p is None or math.isnan(p) or math.isinf(p) or p <= 0 for p in prices):
            checks["trade_validity"] = "FAIL"
            reasons.append("INVALID_OR_NON_POSITIVE_PRICES")
            checks["stop_loss"] = "FAIL"
            checks["reward_risk"] = "FAIL"
            return False, checks, reasons

        # 3. Stop-Loss Ordering & Distance
        if plan.stop_loss >= plan.entry_price:
            checks["stop_loss"] = "FAIL"
            reasons.append(f"INVALID_STOP_LOSS: stop {plan.stop_loss} >= entry {plan.entry_price}")
        else:
            stop_dist_pct = ((plan.entry_price - plan.stop_loss) / plan.entry_price) * 100.0
            if stop_dist_pct > self.config.max_stop_distance_pct:
                checks["stop_loss"] = "FAIL"
                reasons.append(
                    f"STOP_DISTANCE_EXCEEDS_LIMIT: {stop_dist_pct:.2f}% > {self.config.max_stop_distance_pct:.2f}%"
                )

        # 4. Target Ordering & Reward-to-Risk
        if plan.target_price <= plan.entry_price:
            checks["reward_risk"] = "FAIL"
            reasons.append(f"INVALID_TARGET: target {plan.target_price} <= entry {plan.entry_price}")
        else:
            risk = plan.entry_price - plan.stop_loss
            reward = plan.target_price - plan.entry_price
            if risk <= 0:
                checks["reward_risk"] = "FAIL"
                reasons.append("NON_POSITIVE_RISK_PER_SHARE")
            else:
                rrr = reward / risk
                if rrr < self.config.min_reward_risk_ratio:
                    checks["reward_risk"] = "FAIL"
                    reasons.append(
                        f"REWARD_RISK_BELOW_MIN: {rrr:.2f} < {self.config.min_reward_risk_ratio:.2f}"
                    )

        return len(reasons) == 0, checks, reasons

