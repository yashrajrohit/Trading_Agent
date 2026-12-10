"""
Strategy Registry for PS-02 Strategy Engine.
Manages registration, discovery, enabling/disabling, and version lookup
of independent strategy plugins without modifying orchestration code.
"""

from typing import Dict, List, Optional
from backend.strategy.strategies.base_strategy import BaseStrategy
from backend.strategy.strategy_config import StrategyConfig
from backend.utils.logger import get_logger

logger = get_logger("strategy_registry")


class StrategyRegistry:
    """Thread-safe/deterministic plugin registry for trading strategies."""

    def __init__(self):
        self._strategies: Dict[str, BaseStrategy] = {}

    def register(self, strategy: BaseStrategy) -> None:
        """Register an independent strategy plugin. Rejects duplicates or invalid instances."""
        if not isinstance(strategy, BaseStrategy):
            raise TypeError(f"Strategy must inherit from BaseStrategy, got {type(strategy)}")

        sid = (strategy.strategy_id or "").strip().lower()
        if not sid or sid == "base":
            raise ValueError(f"Invalid strategy_id '{strategy.strategy_id}' for registration")

        if sid in self._strategies:
            raise ValueError(f"Duplicate strategy registration attempted for strategy_id '{sid}'")

        self._strategies[sid] = strategy
        logger.debug(f"Registered strategy '{sid}' (v{strategy.version})")

    def unregister(self, strategy_id: str) -> bool:
        """Remove a strategy from registry."""
        sid = strategy_id.strip().lower()
        return self._strategies.pop(sid, None) is not None

    def get(self, strategy_id: str) -> Optional[BaseStrategy]:
        """Fetch strategy instance by ID."""
        return self._strategies.get(strategy_id.strip().lower())

    def list_all(self) -> List[BaseStrategy]:
        """List all registered strategies."""
        return list(self._strategies.values())

    def list_enabled(self, config: StrategyConfig) -> List[BaseStrategy]:
        """Return registered strategies enabled in configuration, ordered by configured priority."""
        enabled_ids = {s.strip().lower() for s in config.enabled_strategies}
        enabled = [s for sid, s in self._strategies.items() if sid in enabled_ids]
        enabled.sort(key=lambda s: (config.strategy_priorities.get(s.strategy_id, 999), s.strategy_id))
        return enabled

    def get_metadata(self) -> List[Dict[str, object]]:
        """Return structured metadata catalog for all registered strategies."""
        return [
            {
                "strategy_id": s.strategy_id,
                "strategy_name": s.strategy_name,
                "version": s.version,
                "supported_regimes": [r.value for r in s.supported_regimes],
                "supported_setups": [st.value for st in s.supported_setups],
                "required_indicators": s.required_indicators,
                "min_history_sessions": s.min_history_sessions,
            }
            for s in self._strategies.values()
        ]

