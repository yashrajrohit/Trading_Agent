"""
Signal Generator for PS-02 Strategy Engine.
Evaluates candidates against regime-selected strategies, validates emitted signals,
deduplicates by (symbol, strategy_id, timestamp), resolves multi-strategy conflicts
deterministically, and produces explicit NO_TRADE records when no setup qualifies.
"""

from typing import List, Dict, Tuple, Set, Optional

from backend.watchlist.schemas.watchlist_schema import WatchlistCandidate
from backend.strategy.strategy_config import StrategyConfig
from backend.strategy.registry.strategy_registry import StrategyRegistry
from backend.strategy.selectors.strategy_selector import StrategySelector
from backend.strategy.strategies.base_strategy import BaseStrategy
from backend.strategy.signals.signal_validator import SignalValidator
from backend.strategy.schemas.signal_schema import StrategySignal, SignalType, TradeDirection
from backend.strategy.schemas.strategy_schema import MarketContext


class SignalGenerator:
    """Evaluates applicable strategies and emits validated primary StrategySignals."""

    def __init__(
        self,
        registry: StrategyRegistry,
        config: Optional[StrategyConfig] = None,
    ):
        self.registry = registry
        self.config = config or StrategyConfig()
        self.selector = StrategySelector(registry, self.config)
        self.validator = SignalValidator(self.config)
        self._seen_keys: Set[Tuple[str, str, str]] = set()

    def reset_dedup_cache(self) -> None:
        self._seen_keys.clear()

    def evaluate_candidate(
        self,
        candidate: WatchlistCandidate,
        market_context: MarketContext,
    ) -> Tuple[StrategySignal, List[StrategySignal], List[str], List[str], Optional[str]]:
        """
        Evaluate a candidate across applicable strategies.
        Returns: (primary_signal, all_evaluated_signals, applicable_ids, qualifying_ids, no_trade_explanation)
        """
        applicable_strats, skipped_reasons = self.selector.select_strategies(candidate, market_context)
        applicable_ids = [s.strategy_id for s in applicable_strats]

        all_signals: List[StrategySignal] = []
        valid_entries: List[Tuple[StrategySignal, BaseStrategy]] = []
        failure_notes: List[str] = []

        for sid, s_reasons in skipped_reasons.items():
            failure_notes.append(f"{sid}: {'; '.join(s_reasons)}")

        for strat in applicable_strats:
            raw_sig = strat.generate_signal(candidate, market_context, self.config)
            dedup_key = (raw_sig.symbol, raw_sig.strategy_id, raw_sig.signal_timestamp)

            if dedup_key in self._seen_keys and raw_sig.signal_type == SignalType.LONG_ENTRY:
                dup_sig = raw_sig.model_copy(
                    update={
                        "is_valid": False,
                        "validation_errors": raw_sig.validation_errors + ["DUPLICATE_SIGNAL_SUPPRESSED"],
                    }
                )
                all_signals.append(dup_sig)
                failure_notes.append(f"{strat.strategy_id}: Duplicate signal suppressed")
                continue

            if raw_sig.signal_type == SignalType.LONG_ENTRY:
                is_ok, val_errs = self.validator.validate(raw_sig, strat, candidate, market_context)
                checked_sig = raw_sig.model_copy(
                    update={
                        "is_valid": is_ok,
                        "validation_errors": val_errs,
                    }
                )
                all_signals.append(checked_sig)
                if is_ok:
                    self._seen_keys.add(dedup_key)
                    valid_entries.append((checked_sig, strat))
                else:
                    failure_notes.append(f"{strat.strategy_id}: Validation failed ({'; '.join(val_errs)})")
            else:
                all_signals.append(raw_sig)
                reason_str = "; ".join(raw_sig.failed_conditions[:2]) if raw_sig.failed_conditions else "Conditions not met"
                failure_notes.append(f"{strat.strategy_id}: {reason_str}")

        qualifying_ids = [sig.strategy_id for sig, _ in valid_entries]

        if not valid_entries:
            no_trade_reason = (
                "; ".join(failure_notes[:4])
                if failure_notes
                else f"No strategy suitable for regime '{market_context.market_regime.value}'"
            )
            no_trade_sig = StrategySignal(
                signal_id=BaseStrategy.build_signal_id(market_context.trading_date, candidate.symbol, "NO_TRADE"),
                watchlist_id=market_context.watchlist_id,
                symbol=candidate.symbol,
                strategy_id="NO_TRADE",
                strategy_name="No Qualifying Trade Setup",
                strategy_version=self.config.engine_version,
                signal_type=SignalType.NO_TRADE,
                direction=TradeDirection.NONE,
                signal_timestamp=f"{market_context.cutoff_date}T15:30:00+05:30",
                evaluation_date=market_context.trading_date,
                reference_price=BaseStrategy.get_reference_price(candidate, market_context),
                signal_strength=0.0,
                confidence=0.0,
                market_regime=market_context.market_regime.value,
                supporting_conditions=[],
                failed_conditions=failure_notes,
                invalidation_conditions=[],
                data_quality_status=candidate.data_quality_status.value,
                reason_codes=["NO_QUALIFYING_STRATEGY"],
                is_valid=False,
                validation_errors=["NO_QUALIFYING_STRATEGY"],
            )
            return no_trade_sig, all_signals, applicable_ids, [], no_trade_reason

        # Deterministic multi-strategy tie-breaking
        def _rank_entry(pair: Tuple[StrategySignal, BaseStrategy]):
            sig, strat = pair
            setup_match = 1 if candidate.setup.setup_type in strat.supported_setups else 0
            prio = self.config.strategy_priorities.get(strat.strategy_id, 999)
            return (-sig.signal_strength, -setup_match, -sig.confidence, prio, strat.strategy_id)

        valid_entries.sort(key=_rank_entry)
        best_signal, _ = valid_entries[0]
        return best_signal, all_signals, applicable_ids, qualifying_ids, None

