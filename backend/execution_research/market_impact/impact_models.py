"""
Market Impact Research & Calibration Eligibility Analyzer (PS-10 Phase 7).
Implements Fixed BPS, Linear Participation, Square-Root (Y * sigma * sqrt(Q/ADV)),
and Volatility-Adjusted estimates strictly marked MODEL_ESTIMATE.
Never falsely claims calibration when observed execution sample size < min_calibration_samples.
"""

from datetime import datetime, timezone
import math
from typing import List, Optional
import uuid

from backend.execution_research.config import ExecutionResearchConfig
from backend.execution_research.enums import EvidenceSourceType, ImpactModelType
from backend.execution_research.schemas import MarketImpactEstimate, MarketImpactReport


class MarketImpactEstimator:
    """Computes transparent hypothetical market-impact estimates and sensitivity grids."""

    def __init__(self, config: Optional[ExecutionResearchConfig] = None):
        self.config = config or ExecutionResearchConfig()

    def check_calibration_eligibility(self, observed_paper_fills_count: int) -> bool:
        return observed_paper_fills_count >= self.config.market_impact.min_calibration_samples

    def estimate(
        self,
        symbol: str,
        order_quantity: int,
        price: float,
        adv_shares: Optional[float],
        daily_vol_pct: Optional[float],
        model_type: Optional[ImpactModelType] = None,
        observed_calibration_samples: int = 0,
        y_coeff_override: Optional[float] = None,
    ) -> MarketImpactEstimate:
        mtype = model_type or self.config.market_impact.default_model
        mcfg = self.config.market_impact
        y_coeff = y_coeff_override if y_coeff_override is not None else mcfg.sqrt_y_coeff
        order_val = round(max(0, order_quantity) * max(0.0, price), 2)
        cal_ok = self.check_calibration_eligibility(observed_calibration_samples)

        assumptions: List[str] = []
        if not cal_ok:
            assumptions.append(
                f"UNCALIBRATED_COEFFICIENTS: observed paper fills={observed_calibration_samples} < {mcfg.min_calibration_samples}; using conservative defaults."
            )

        if order_quantity <= 0 or price <= 0:
            return MarketImpactEstimate(
                symbol=symbol, order_quantity=order_quantity, order_value_inr=0.0,
                adv_shares=adv_shares, daily_volatility_pct=daily_vol_pct, model_type=mtype,
                calibration_eligible=cal_ok, calibration_sample_size=observed_calibration_samples,
                provenance=EvidenceSourceType.MODEL_ESTIMATE, assumptions=assumptions + ["ZERO_QUANTITY_OR_PRICE"],
            )

        if mtype == ImpactModelType.FIXED_BPS:
            bps = round(mcfg.fixed_bps, 2)
            cost_inr = round(order_val * (bps / 10000.0), 2)
            return MarketImpactEstimate(
                symbol=symbol, order_quantity=order_quantity, order_value_inr=order_val,
                adv_shares=adv_shares, daily_volatility_pct=daily_vol_pct, model_type=mtype,
                estimated_impact_bps=bps, estimated_impact_cost_inr=cost_inr,
                calibration_eligible=cal_ok, calibration_sample_size=observed_calibration_samples,
                provenance=EvidenceSourceType.MODEL_ESTIMATE,
                assumptions=assumptions + [f"Fixed {bps:.1f} bps model"],
            )

        if not adv_shares or adv_shares <= 0:
            return MarketImpactEstimate(
                symbol=symbol, order_quantity=order_quantity, order_value_inr=order_val,
                adv_shares=adv_shares, daily_volatility_pct=daily_vol_pct, model_type=mtype,
                calibration_eligible=cal_ok, calibration_sample_size=observed_calibration_samples,
                provenance=EvidenceSourceType.UNAVAILABLE,
                assumptions=assumptions + ["MISSING_OR_ZERO_ADV: Cannot estimate participation impact."],
            )

        part = max(0.0, order_quantity / adv_shares)
        part_pct = round(part * 100.0, 4)

        if mtype == ImpactModelType.LINEAR_PARTICIPATION:
            bps = round(mcfg.linear_coeff * part * 10000.0, 2)
            assumptions.append(f"Linear model: coeff={mcfg.linear_coeff} * participation={part_pct:.3f}%")
        elif mtype == ImpactModelType.VOLATILITY_ADJUSTED:
            if not daily_vol_pct or daily_vol_pct <= 0:
                return MarketImpactEstimate(
                    symbol=symbol, order_quantity=order_quantity, order_value_inr=order_val,
                    adv_shares=adv_shares, daily_volatility_pct=daily_vol_pct, participation_rate_pct=part_pct,
                    model_type=mtype, calibration_eligible=cal_ok, calibration_sample_size=observed_calibration_samples,
                    provenance=EvidenceSourceType.UNAVAILABLE, assumptions=assumptions + ["INVALID_OR_MISSING_VOLATILITY"],
                )
            sigma = daily_vol_pct / 100.0
            bps = round((0.5 * sigma * part) * 10000.0, 2)
            assumptions.append(f"Volatility-adjusted linear model: sigma={daily_vol_pct:.2f}%, part={part_pct:.3f}%")
        else:  # SQUARE_ROOT
            if not daily_vol_pct or daily_vol_pct <= 0:
                return MarketImpactEstimate(
                    symbol=symbol, order_quantity=order_quantity, order_value_inr=order_val,
                    adv_shares=adv_shares, daily_volatility_pct=daily_vol_pct, participation_rate_pct=part_pct,
                    model_type=mtype, calibration_eligible=cal_ok, calibration_sample_size=observed_calibration_samples,
                    provenance=EvidenceSourceType.UNAVAILABLE, assumptions=assumptions + ["INVALID_OR_MISSING_VOLATILITY"],
                )
            sigma = daily_vol_pct / 100.0
            bps = round(y_coeff * sigma * math.sqrt(part) * 10000.0, 2)
            assumptions.append(f"Square-root model: Y={y_coeff}, sigma={daily_vol_pct:.2f}%, part={part_pct:.3f}%")

        cost_inr = round(order_val * (bps / 10000.0), 2)
        return MarketImpactEstimate(
            symbol=symbol,
            order_quantity=order_quantity,
            order_value_inr=order_val,
            adv_shares=round(adv_shares, 2),
            daily_volatility_pct=round(daily_vol_pct, 4) if daily_vol_pct else None,
            participation_rate_pct=part_pct,
            model_type=mtype,
            estimated_impact_bps=bps,
            estimated_impact_cost_inr=cost_inr,
            calibration_eligible=cal_ok,
            calibration_sample_size=observed_calibration_samples,
            provenance=EvidenceSourceType.MODEL_ESTIMATE,
            assumptions=assumptions,
        )

    def build_sensitivity_report(
        self,
        as_of_date: str,
        symbol: str,
        price: float,
        adv_shares: Optional[float],
        daily_vol_pct: Optional[float],
        order_quantities: Optional[List[int]] = None,
        observed_calibration_samples: int = 0,
    ) -> MarketImpactReport:
        qtys = order_quantities or [50, 250, 1000, 5000]
        estimates: List[MarketImpactEstimate] = []
        for q in qtys:
            for mt in [ImpactModelType.FIXED_BPS, ImpactModelType.LINEAR_PARTICIPATION, ImpactModelType.SQUARE_ROOT, ImpactModelType.VOLATILITY_ADJUSTED]:
                estimates.append(
                    self.estimate(
                        symbol=symbol,
                        order_quantity=q,
                        price=price,
                        adv_shares=adv_shares,
                        daily_vol_pct=daily_vol_pct,
                        model_type=mt,
                        observed_calibration_samples=observed_calibration_samples,
                    )
                )
        cal_ok = self.check_calibration_eligibility(observed_calibration_samples)
        warns = []
        if not cal_ok:
            warns.append(
                f"Calibration ineligible: observed paper fills ({observed_calibration_samples}) < {self.config.market_impact.min_calibration_samples}."
            )
        return MarketImpactReport(
            report_id=f"PS10IMP_{uuid.uuid4().hex[:10].upper()}",
            as_of_date=as_of_date,
            calibration_eligible=cal_ok,
            observed_calibration_samples=observed_calibration_samples,
            min_calibration_required=self.config.market_impact.min_calibration_samples,
            estimates=estimates,
            warnings=warns,
            created_at_utc=datetime.now(timezone.utc).isoformat(),
        )

