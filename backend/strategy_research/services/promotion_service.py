"""
Auditable Strategy Promotion Gate for PS-07.
Determines whether a versioned research candidate qualifies for controlled forward
PAPER TRIAL evaluation (never real-money trading). Failed candidates stay in the registry.
"""

import uuid
from typing import Dict, List, Optional

from backend.strategy_research.config import StrategyResearchConfig
from backend.strategy_research.enums import (
    DataEligibilityStatus,
    PromotionStatus,
    RobustnessClassification,
    StatisticalClassification,
)
from backend.strategy_research.repositories.research_repository import ResearchRepository
from backend.strategy_research.schemas import (
    OutOfSampleResult,
    PromotionDecision,
    ResearchExperiment,
    RobustnessResult,
    StatisticalValidationResult,
    WalkForwardResult,
)
from backend.utils.helpers import get_current_ist_time


class StrategyPromotionService:
    """Evaluates promotion eligibility and tracks manual research gate sign-off."""

    def __init__(
        self,
        config: Optional[StrategyResearchConfig] = None,
        repository: Optional[ResearchRepository] = None,
    ):
        self.config = config or StrategyResearchConfig()
        self.repository = repository or ResearchRepository()

    def evaluate_candidate(
        self,
        exp: ResearchExperiment,
        walk_forward: Optional[WalkForwardResult] = None,
        oos: Optional[OutOfSampleResult] = None,
        robustness: Optional[RobustnessResult] = None,
        statistical: Optional[StatisticalValidationResult] = None,
        persist: bool = True,
    ) -> PromotionDecision:
        crit = self.config.promotion
        now_iso = get_current_ist_time().isoformat()
        promo_id = f"PROM_{uuid.uuid4().hex[:10].upper()}"
        checks: Dict[str, bool] = {}
        reasons: List[str] = []

        # 1. Data eligibility
        elig_ok = exp.eligibility_status in {
            DataEligibilityStatus.ELIGIBLE,
            DataEligibilityStatus.ELIGIBLE_WITH_LIMITATIONS,
        }
        checks["data_eligible"] = elig_ok
        if not elig_ok:
            reasons.append(f"Data eligibility failed ({exp.eligibility_status.value}).")

        # 2. Walk-forward checks
        if crit.require_walk_forward:
            if walk_forward is None or walk_forward.completed_folds_count == 0:
                checks["walk_forward_present"] = False
                reasons.append("Required walk-forward validation missing or 0 completed folds.")
            else:
                checks["walk_forward_present"] = True
                neg_folds = walk_forward.completed_folds_count - walk_forward.profitable_folds_count
                neg_frac = neg_folds / walk_forward.completed_folds_count
                wf_cons_ok = neg_frac <= crit.max_wf_negative_fold_fraction
                checks["walk_forward_consistency"] = wf_cons_ok
                if not wf_cons_ok:
                    reasons.append(
                        f"Walk-forward negative fold fraction {neg_frac:.2f} > limit {crit.max_wf_negative_fold_fraction:.2f}."
                    )

        # 3. Strict Out-of-Sample checks
        if crit.require_out_of_sample:
            if oos is None:
                checks["oos_present"] = False
                reasons.append("Required out-of-sample evaluation missing.")
            else:
                checks["oos_present"] = True
                checks["oos_uncontaminated"] = not oos.is_contaminated
                if oos.is_contaminated:
                    reasons.append("Out-of-sample test period flagged as CONTAMINATED.")
                m = oos.metrics
                tr_ok = m.total_trades >= crit.min_oos_trades
                checks["oos_min_trades"] = tr_ok
                if not tr_ok:
                    reasons.append(f"OOS trade count {m.total_trades} < minimum {crit.min_oos_trades}.")
                exp_val = m.expectancy_inr if m.expectancy_inr is not None else -1.0
                exp_ok = exp_val > crit.min_oos_expectancy_inr
                checks["oos_positive_expectancy"] = exp_ok
                if not exp_ok:
                    reasons.append(f"OOS expectancy ₹{exp_val:,.2f} <= threshold ₹{crit.min_oos_expectancy_inr:,.2f}.")
                dd_ok = m.maximum_drawdown_pct <= crit.max_acceptable_drawdown_pct
                checks["oos_drawdown_limit"] = dd_ok
                if not dd_ok:
                    reasons.append(f"OOS max drawdown {m.maximum_drawdown_pct:.2f}% > {crit.max_acceptable_drawdown_pct:.2f}%.")

        # 4. Robustness checks
        if crit.require_robustness:
            if robustness is None:
                checks["robustness_present"] = False
                reasons.append("Required robustness evaluation missing.")
            else:
                checks["robustness_present"] = True
                fragile = robustness.classification in {
                    RobustnessClassification.PARAMETER_FRAGILE,
                    RobustnessClassification.COST_FRAGILE,
                    RobustnessClassification.REGIME_FRAGILE,
                    RobustnessClassification.INSUFFICIENT_EVIDENCE,
                }
                rob_ok = not (crit.disallow_fragile_robustness and fragile)
                checks["robustness_not_fragile"] = rob_ok
                if not rob_ok:
                    reasons.append(f"Robustness classification rejected: {robustness.classification.value}.")

        # 5. Statistical validation checks
        if crit.require_statistical_validation:
            if statistical is None:
                checks["statistical_present"] = False
                reasons.append("Required statistical validation missing.")
            else:
                checks["statistical_present"] = True
                stat_ok = statistical.classification not in {
                    StatisticalClassification.INSUFFICIENT_SAMPLE,
                    StatisticalClassification.NEGATIVE_EXPECTANCY,
                }
                checks["statistical_non_negative"] = stat_ok
                if not stat_ok:
                    reasons.append(f"Statistical classification failed gate: {statistical.classification.value}.")

        all_passed = all(checks.values()) if checks else False

        if all_passed:
            status = PromotionStatus.PAPER_TRIAL_ELIGIBLE
            reasons.append("Passed all quantitative gates; eligible for controlled paper trial pending manual sign-off.")
        elif not checks.get("walk_forward_present", True) or not checks.get("oos_present", True) or not checks.get("oos_min_trades", True) or not checks.get("statistical_non_negative", True):
            status = PromotionStatus.INSUFFICIENT_EVIDENCE if (oos and oos.metrics.total_trades < crit.min_oos_trades) else PromotionStatus.RESEARCH_ONLY
        elif not checks.get("robustness_not_fragile", True):
            status = PromotionStatus.ROBUSTNESS_REVIEW_REQUIRED
        else:
            status = PromotionStatus.RESEARCH_ONLY

        if not exp.is_survivorship_bias_free:
            reasons.append("Survivorship notice: historical membership is NOT fully survivorship-bias-free.")

        dec = PromotionDecision(
            promotion_id=promo_id,
            experiment_id=exp.experiment_id,
            strategy_version_id=exp.strategy_version_id,
            strategy_id=exp.strategy_id,
            status=status,
            config_hash=exp.strategy_config_hash,
            criteria_checks=checks,
            reasons=reasons,
            manual_review_required=crit.require_manual_review,
            manual_review_approved=False if crit.require_manual_review else all_passed,
            created_at=now_iso,
        )
        if persist:
            self.repository.save_promotion(dec)
        return dec

    def review_promotion(
        self,
        promotion_id: str,
        approve: bool,
        reviewer: str = "research_lead",
    ) -> PromotionDecision:
        existing = self.repository.get_promotion(promotion_id)
        if existing is None:
            raise ValueError(f"Promotion '{promotion_id}' not found.")

        new_status = existing.status
        if approve:
            if existing.status != PromotionStatus.PAPER_TRIAL_ELIGIBLE:
                raise ValueError(
                    f"Cannot manually approve promotion '{promotion_id}' in non-eligible state '{existing.status.value}'."
                )
            new_status = PromotionStatus.PAPER_TRIAL_ELIGIBLE
        else:
            new_status = PromotionStatus.PROMOTION_REVOKED

        updated = self.repository.update_promotion_review(
            promotion_id=promotion_id,
            approved=approve,
            reviewer=reviewer,
            reviewed_at=get_current_ist_time().isoformat(),
            new_status=new_status,
        )
        assert updated is not None
        return updated

