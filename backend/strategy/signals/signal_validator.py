"""
Signal Validator for PS-02 Strategy Engine.
Verifies signal schema integrity, mathematical finiteness, minimum strength,
supporting/invalidation evidence, and data quality constraints.
"""

import math
from typing import List, Tuple, Optional

from backend.watchlist.schemas.watchlist_schema import WatchlistCandidate, DataQualityStatus
from backend.strategy.strategy_config import StrategyConfig
from backend.strategy.strategies.base_strategy import BaseStrategy
from backend.strategy.schemas.signal_schema import StrategySignal, SignalType
from backend.strategy.schemas.strategy_schema import MarketContext


class SignalValidator:
    """Validates emitted StrategySignal objects before trade planning."""

    def __init__(self, config: Optional[StrategyConfig] = None):
        self.config = config or StrategyConfig()

    def validate(
        self,
        signal: StrategySignal,
        strategy: Optional[BaseStrategy],
        candidate: WatchlistCandidate,
        market_context: MarketContext,
    ) -> Tuple[bool, List[str]]:
        errors: List[str] = []

        if signal.signal_type == SignalType.NO_TRADE:
            return False, ["NO_TRADE"]

        if signal.reference_price is None or math.isnan(signal.reference_price) or math.isinf(signal.reference_price) or signal.reference_price <= 0:
            errors.append("INVALID_OR_NON_POSITIVE_REFERENCE_PRICE")

        if math.isnan(signal.signal_strength) or math.isinf(signal.signal_strength):
            errors.append("NON_FINITE_SIGNAL_STRENGTH")
        elif signal.signal_strength < self.config.min_signal_strength:
            errors.append(
                f"SIGNAL_STRENGTH_BELOW_THRESHOLD ({signal.signal_strength:.1f} < {self.config.min_signal_strength:.1f})"
            )

        if candidate.data_quality_status == DataQualityStatus.INVALID:
            errors.append("CANDIDATE_DATA_QUALITY_INVALID")

        if not signal.supporting_conditions:
            errors.append("MISSING_SUPPORTING_CONDITIONS")

        if not signal.invalidation_conditions:
            errors.append("MISSING_INVALIDATION_CONDITIONS")

        if strategy is not None:
            strat_ok, strat_errs = strategy.validate_signal(signal, candidate, market_context, self.config)
            if not strat_ok:
                errors.extend(strat_errs)

        dedup_errors = list(dict.fromkeys(errors))
        return len(dedup_errors) == 0, dedup_errors

