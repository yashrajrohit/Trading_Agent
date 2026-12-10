"""
Research-Only Deterministic Execution Simulator (PS-10 Phase 8).
Strictly separated from PS-03 MockBroker: evaluates hypothetical fill behavior across
Market, Limit, Stop, and Participation-Capped styles on historical EOD inputs, while
keeping unsupported TWAP/VWAP intraday styles disabled by default.
"""

import math
import random
from typing import Optional
import uuid

from backend.backtesting.backtest_config import SlippageConfig
from backend.backtesting.execution.slippage_model import SlippageModel
from backend.backtesting.execution.transaction_cost_model import TransactionCostModel
from backend.backtesting.schemas.execution_schema import OrderSide
from backend.execution_research.config import ExecutionPolicyConfig, ExecutionResearchConfig
from backend.execution_research.enums import (
    EvidenceSourceType,
    ExecutionOrderStyle,
    ExecutionPolicyType,
)
from backend.execution_research.exceptions import UnsupportedMicrostructureModeError
from backend.execution_research.market_impact.impact_models import MarketImpactEstimator
from backend.execution_research.schemas import ExecutionSimulationOutput


class ResearchExecutionSimulator:
    """Isolated deterministic simulator evaluating execution assumptions without touching PS-03."""

    def __init__(self, config: Optional[ExecutionResearchConfig] = None):
        self.config = config or ExecutionResearchConfig()
        self.impact_estimator = MarketImpactEstimator(self.config)

    def simulate_order(
        self,
        symbol: str,
        side: str,
        requested_quantity: int,
        reference_price: Optional[float],
        decision_date: str,
        adv_shares: Optional[float] = None,
        daily_vol_pct: Optional[float] = None,
        order_style: ExecutionOrderStyle = ExecutionOrderStyle.MARKET,
        policy: Optional[ExecutionPolicyConfig] = None,
    ) -> ExecutionSimulationOutput:
        sim_id = f"PS10SIM_{uuid.uuid4().hex[:10].upper()}"
        scfg = self.config.simulator

        if order_style in {ExecutionOrderStyle.TWAP_STYLE, ExecutionOrderStyle.VWAP_STYLE} and not scfg.enable_true_vwap_twap:
            raise UnsupportedMicrostructureModeError(
                f"Execution style '{order_style.value}' is disabled: genuine intraday bar/tick data is UNAVAILABLE."
            )

        if requested_quantity <= 0 or not reference_price or reference_price <= 0:
            return ExecutionSimulationOutput(
                simulation_id=sim_id,
                symbol=symbol,
                side=side,
                order_style=order_style,
                decision_date=decision_date,
                requested_quantity=max(0, requested_quantity),
                filled_quantity=0,
                unfilled_quantity=max(0, requested_quantity),
                completion_ratio=0.0,
                reference_price=reference_price,
                policy_id=policy.policy_id if policy else None,
                rejected_by_policy=True,
                rejection_reason="INVALID_QUANTITY_OR_PRICE",
                provenance=EvidenceSourceType.SIMULATED,
                seed=scfg.random_seed,
            )

        slip_bps = policy.slippage_bps if policy else float(self.config.slippage.fixed_bps)
        cost_mult = policy.cost_multiplier if policy else 1.0
        part_cap_pct = policy.max_participation_pct if policy else scfg.default_participation_cap_pct
        allow_partial = policy.allow_partial_fills if policy else scfg.allow_partial_fills
        assumptions = [
            f"seed={scfg.random_seed}",
            f"slippage_bps={slip_bps}",
            f"cost_multiplier={cost_mult}x",
            f"participation_cap={part_cap_pct}%",
        ]

        # Liquidity-aware ADV INR check if policy enforces min_adv_value_inr
        if policy and policy.min_adv_value_inr > 0:
            est_adv_val = (adv_shares or 0.0) * reference_price
            if est_adv_val < policy.min_adv_value_inr:
                return ExecutionSimulationOutput(
                    simulation_id=sim_id,
                    symbol=symbol,
                    side=side,
                    order_style=order_style,
                    decision_date=decision_date,
                    requested_quantity=requested_quantity,
                    filled_quantity=0,
                    unfilled_quantity=requested_quantity,
                    completion_ratio=0.0,
                    reference_price=reference_price,
                    policy_id=policy.policy_id,
                    rejected_by_policy=True,
                    rejection_reason=f"LIQUIDITY_BELOW_MIN_ADV: ₹{est_adv_val:,.0f} < ₹{policy.min_adv_value_inr:,.0f}",
                    provenance=EvidenceSourceType.SIMULATED,
                    assumptions=assumptions,
                    seed=scfg.random_seed,
                )

        # Conservative volume guard (matches PS-03 HOLD_NO_FILL when volume missing)
        if adv_shares is None or adv_shares <= 0:
            if scfg.unavailable_volume_behavior == "HOLD_ZERO_FILL":
                return ExecutionSimulationOutput(
                    simulation_id=sim_id,
                    symbol=symbol,
                    side=side,
                    order_style=order_style,
                    decision_date=decision_date,
                    requested_quantity=requested_quantity,
                    filled_quantity=0,
                    unfilled_quantity=requested_quantity,
                    completion_ratio=0.0,
                    reference_price=reference_price,
                    policy_id=policy.policy_id if policy else None,
                    rejected_by_policy=True,
                    rejection_reason="MISSING_VOLUME_HOLD_ZERO_FILL",
                    provenance=EvidenceSourceType.SIMULATED,
                    assumptions=assumptions + ["Volume unavailable -> 0 shares filled (no fabricated liquidity)."],
                    seed=scfg.random_seed,
                )
            fillable = min(requested_quantity, 10)
            assumptions.append("Missing volume -> fallback cap 10 shares.")
        else:
            max_day = max(1, int(math.floor(adv_shares * (part_cap_pct / 100.0))))
            if requested_quantity > max_day:
                fillable = max_day if allow_partial else 0
                if not allow_partial:
                    return ExecutionSimulationOutput(
                        simulation_id=sim_id,
                        symbol=symbol,
                        side=side,
                        order_style=order_style,
                        decision_date=decision_date,
                        requested_quantity=requested_quantity,
                        filled_quantity=0,
                        unfilled_quantity=requested_quantity,
                        completion_ratio=0.0,
                        reference_price=reference_price,
                        policy_id=policy.policy_id if policy else None,
                        rejected_by_policy=True,
                        rejection_reason="EXCEEDS_ADV_CAP_PARTIALS_DISALLOWED",
                        provenance=EvidenceSourceType.SIMULATED,
                        assumptions=assumptions,
                        seed=scfg.random_seed,
                    )
                assumptions.append(f"Partial fill at {part_cap_pct}% ADV ({max_day}/{requested_quantity} shares).")
            else:
                fillable = requested_quantity

        # Deterministic volatility multiplier adjustment if Volatility-Aware
        if policy and policy.volatility_slippage_multiplier != 1.0 and daily_vol_pct and daily_vol_pct > 2.0:
            slip_bps = round(slip_bps * policy.volatility_slippage_multiplier, 2)
            assumptions.append(f"High daily vol ({daily_vol_pct:.2f}%) scaled slippage to {slip_bps} bps.")

        # Reuse PS-02 SlippageModel & TransactionCostModel directly
        ord_side = OrderSide.BUY if side.upper() == "BUY" else OrderSide.SELL
        slip_mod = SlippageModel(SlippageConfig(model_type="FIXED_BPS", fixed_bps=slip_bps))
        fill_px, _, slip_inr, eff_bps = slip_mod.apply_slippage(reference_price, ord_side, fillable)

        tx_cfg = self.config.transaction_cost.model_copy(
            update={
                "stt_buy_pct": self.config.transaction_cost.stt_buy_pct * cost_mult,
                "stt_sell_pct": self.config.transaction_cost.stt_sell_pct * cost_mult,
                "exchange_txn_pct": self.config.transaction_cost.exchange_txn_pct * cost_mult,
                "stamp_duty_buy_pct": self.config.transaction_cost.stamp_duty_buy_pct * cost_mult,
            }
        )
        cb = TransactionCostModel(tx_cfg).calculate_costs(fill_px, fillable, ord_side, slippage_cost=slip_inr)
        tx_inr = cb.total_transaction_cost

        imp_est = self.impact_estimator.estimate(symbol, fillable, fill_px, adv_shares, daily_vol_pct)
        imp_inr = imp_est.estimated_impact_cost_inr or 0.0

        notional = fillable * fill_px
        tot_bps = ((slip_inr + tx_inr + imp_inr) / notional * 10000.0) if notional > 0 else 0.0
        if policy and policy.max_expected_cost_bps and tot_bps > policy.max_expected_cost_bps:
            return ExecutionSimulationOutput(
                simulation_id=sim_id,
                symbol=symbol,
                side=side,
                order_style=order_style,
                decision_date=decision_date,
                requested_quantity=requested_quantity,
                filled_quantity=0,
                unfilled_quantity=requested_quantity,
                completion_ratio=0.0,
                reference_price=reference_price,
                policy_id=policy.policy_id,
                rejected_by_policy=True,
                rejection_reason=f"COST_GATE_EXCEEDED: {tot_bps:.1f} bps > {policy.max_expected_cost_bps:.1f} bps",
                provenance=EvidenceSourceType.SIMULATED,
                assumptions=assumptions,
                seed=scfg.random_seed,
            )

        days = round(requested_quantity / fillable, 2) if fillable > 0 else None
        return ExecutionSimulationOutput(
            simulation_id=sim_id,
            symbol=symbol,
            side=side,
            order_style=order_style,
            decision_date=decision_date,
            requested_quantity=requested_quantity,
            filled_quantity=fillable,
            unfilled_quantity=max(0, requested_quantity - fillable),
            completion_ratio=round(fillable / requested_quantity, 4),
            reference_price=round(reference_price, 4),
            simulated_avg_fill_price=round(fill_px, 4),
            estimated_slippage_bps=round(eff_bps, 2),
            estimated_slippage_inr=slip_inr,
            estimated_transaction_cost_inr=tx_inr,
            estimated_market_impact_inr=imp_inr,
            estimated_days_to_complete=days,
            policy_id=policy.policy_id if policy else None,
            rejected_by_policy=False,
            provenance=EvidenceSourceType.SIMULATED,
            assumptions=assumptions,
            seed=scfg.random_seed,
        )

