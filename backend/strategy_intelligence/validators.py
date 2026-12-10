"""
Hard Safety & No-Lookahead Invariant Validators for PS-11.
"""

from typing import Optional
from backend.strategy_intelligence.config import StrategyIntelligenceConfig
from backend.strategy_intelligence.exceptions import (
    NoLookAheadViolationError,
    SafetyConstraintViolationError,
)


def assert_research_safety(config: StrategyIntelligenceConfig) -> None:
    if (
        config.operating_mode != "RESEARCH_ONLY"
        or config.allow_real_money
        or config.allow_broker_execution
        or config.allow_paper_execution
        or config.enable_production_suppression
    ):
        raise SafetyConstraintViolationError(
            "PS-11 safety invariant violated: operating_mode must be RESEARCH_ONLY and all live/paper execution switches must be False."
        )


def assert_chronological_cutoff(observed_date: Optional[str], decision_date: str, context: str = "") -> None:
    if observed_date and str(observed_date)[:10] > str(decision_date)[:10]:
        raise NoLookAheadViolationError(
            f"No-lookahead violation in {context or 'PS-11'}: observed date {observed_date} > decision_date {decision_date}."
        )

