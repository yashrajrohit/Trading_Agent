"""
Regime-Aware Strategy Selector for PS-02 Strategy Engine.
Uses configurable StrategyConfig.regime_matrix and StrategyRegistry to filter
applicable strategies for each candidate without hardcoding rules.
"""

from typing import List, Dict, Tuple, Optional
from backend.watchlist.schemas.watchlist_schema import WatchlistCandidate
from backend.strategy.strategy_config import StrategyConfig
from backend.strategy.registry.strategy_registry import StrategyRegistry
from backend.strategy.strategies.base_strategy import BaseStrategy
from backend.strategy.schemas.strategy_schema import MarketContext


class StrategySelector:
    """Selects regime-allowed and prerequisite-applicable strategies for a candidate."""

    def __init__(self, registry: StrategyRegistry, config: Optional[StrategyConfig] = None):
        self.registry = registry
        self.config = config or StrategyConfig()

    def select_strategies(
        self,
        candidate: WatchlistCandidate,
        market_context: MarketContext,
    ) -> Tuple[List[BaseStrategy], Dict[str, List[str]]]:
        """
        Return (applicable_strategies, skipped_reasons_by_strategy_id).
        """
        regime_key = market_context.market_regime.value
        matrix_entry = self.config.regime_matrix.get(regime_key)

        enabled_strategies = self.registry.list_enabled(self.config)
        selected: List[BaseStrategy] = []
        skipped: Dict[str, List[str]] = {}

        for strat in enabled_strategies:
            sid = strat.strategy_id

            if matrix_entry is not None:
                if sid in matrix_entry.restricted:
                    skipped[sid] = [f"REGIME_RESTRICTED:{regime_key}"]
                    continue
                if sid not in matrix_entry.preferred and not matrix_entry.allow_unlisted:
                    skipped[sid] = [f"NOT_IN_REGIME_PREFERRED:{regime_key}"]
                    continue

            is_app, reasons = strat.is_applicable(candidate, market_context, self.config)
            if is_app:
                selected.append(strat)
            else:
                skipped[sid] = reasons

        # Order preferred strategies first, then configured priority
        if matrix_entry and matrix_entry.preferred:
            pref_order = {s: idx for idx, s in enumerate(matrix_entry.preferred)}
            selected.sort(
                key=lambda s: (
                    pref_order.get(s.strategy_id, 999),
                    self.config.strategy_priorities.get(s.strategy_id, 999),
                    s.strategy_id,
                )
            )

        return selected, skipped

