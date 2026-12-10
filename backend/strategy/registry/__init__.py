"""Strategy Registry Package."""

from backend.strategy.registry.strategy_registry import StrategyRegistry
from backend.strategy.strategies import (
    TrendFollowingStrategy,
    MomentumStrategy,
    BreakoutStrategy,
    PullbackStrategy,
    MeanReversionStrategy,
)


def create_default_registry() -> StrategyRegistry:
    """Instantiate and register the 5 standard PS-02 equity strategies."""
    registry = StrategyRegistry()
    registry.register(TrendFollowingStrategy())
    registry.register(MomentumStrategy())
    registry.register(BreakoutStrategy())
    registry.register(PullbackStrategy())
    registry.register(MeanReversionStrategy())
    return registry


__all__ = ["StrategyRegistry", "create_default_registry"]

