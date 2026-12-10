"""
Versioned Execution Policy Registry (POL_A through POL_G) for PS-10 (Phase 9).
Never activates policies in production; strictly supports reproducible execution research.
"""

from typing import Dict, List, Optional

from backend.execution_research.config import ExecutionPolicyConfig
from backend.execution_research.enums import ExecutionPolicyType


def builtin_execution_policies() -> List[ExecutionPolicyConfig]:
    return [
        ExecutionPolicyConfig(
            policy_id="POL_A_PS03_BASELINE",
            policy_name="Policy A: PS-03 / PS-02 Baseline Execution",
            policy_type=ExecutionPolicyType.POL_A_PS03_BASELINE,
            slippage_bps=5.0,
            cost_multiplier=1.0,
            max_participation_pct=5.0,
            allow_partial_fills=True,
            volatility_slippage_multiplier=1.0,
            description="Identical to default PS-02/PS-03 baseline (5 bps slippage, 1x statutory costs, 5% ADV cap).",
        ),
        ExecutionPolicyConfig(
            policy_id="POL_B_CONSERVATIVE_SLIPPAGE",
            policy_name="Policy B: Conservative Slippage (20 bps)",
            policy_type=ExecutionPolicyType.POL_B_CONSERVATIVE_SLIPPAGE,
            slippage_bps=20.0,
            cost_multiplier=1.0,
            max_participation_pct=5.0,
            allow_partial_fills=True,
            description="Applies 4x conservative slippage (20 bps adverse) under daily OHLC uncertainty.",
        ),
        ExecutionPolicyConfig(
            policy_id="POL_C_PARTICIPATION_CAPPED",
            policy_name="Policy C: Tight Participation Cap (2% ADV)",
            policy_type=ExecutionPolicyType.POL_C_PARTICIPATION_CAPPED,
            slippage_bps=5.0,
            cost_multiplier=1.0,
            max_participation_pct=2.0,
            allow_partial_fills=True,
            description="Tightens maximum fill volume participation from 5% to 2% of daily ADV.",
        ),
        ExecutionPolicyConfig(
            policy_id="POL_D_LIQUIDITY_AWARE",
            policy_name="Policy D: Liquidity-Aware Gate (>= ₹200 Cr/day ADV)",
            policy_type=ExecutionPolicyType.POL_D_LIQUIDITY_AWARE,
            slippage_bps=5.0,
            cost_multiplier=1.0,
            max_participation_pct=5.0,
            min_adv_value_inr=2_000_000_000.0,  # >= ₹200 Cr/day filters thinner NIFTY 50 tail names cleanly
            description="Restricts entries on symbols below configurable ADV INR liquidity floor.",
        ),
        ExecutionPolicyConfig(
            policy_id="POL_E_VOLATILITY_AWARE",
            policy_name="Policy E: Volatility-Aware Slippage Penalty",
            policy_type=ExecutionPolicyType.POL_E_VOLATILITY_AWARE,
            slippage_bps=10.0,
            cost_multiplier=1.0,
            max_participation_pct=5.0,
            volatility_slippage_multiplier=2.0,
            description="Doubles volatility-driven slippage sensitivity during elevated turbulence.",
        ),
        ExecutionPolicyConfig(
            policy_id="POL_F_COST_AWARE",
            policy_name="Policy F: Cost-Aware Entry Filter (Max 30 bps Est. All-In)",
            policy_type=ExecutionPolicyType.POL_F_COST_AWARE,
            slippage_bps=12.0,
            cost_multiplier=1.5,
            max_participation_pct=5.0,
            max_expected_cost_bps=30.0,
            description="Defers trades where estimated one-way slippage + fees + impact exceed 30 bps.",
        ),
        ExecutionPolicyConfig(
            policy_id="POL_G_COMBINED_EXECUTION",
            policy_name="Policy G: Combined Conservative Execution Policy",
            policy_type=ExecutionPolicyType.POL_G_COMBINED_EXECUTION,
            slippage_bps=15.0,
            cost_multiplier=1.25,
            max_participation_pct=2.5,
            volatility_slippage_multiplier=1.5,
            min_adv_value_inr=1_500_000_000.0,
            max_expected_cost_bps=40.0,
            description="Combines conservative slippage, 1.25x cost multiplier, 2.5% ADV cap & liquidity floor.",
        ),
    ]


class ExecutionPolicyRegistry:
    """Manages immutable versioned research execution policies."""

    def __init__(self, extra_policies: Optional[List[ExecutionPolicyConfig]] = None):
        self._policies: Dict[str, ExecutionPolicyConfig] = {
            p.policy_id: p for p in builtin_execution_policies()
        }
        for ep in (extra_policies or []):
            self._policies[ep.policy_id] = ep

    def list_policies(self) -> List[ExecutionPolicyConfig]:
        return list(self._policies.values())

    def get_policy(self, policy_id: str) -> ExecutionPolicyConfig:
        if policy_id not in self._policies:
            raise KeyError(f"Unknown execution policy '{policy_id}'.")
        return self._policies[policy_id]

