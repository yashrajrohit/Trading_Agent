"""Independent Strategy Plugins Package."""

from backend.strategy.strategies.base_strategy import BaseStrategy
from backend.strategy.strategies.trend_following import TrendFollowingStrategy
from backend.strategy.strategies.momentum_strategy import MomentumStrategy
from backend.strategy.strategies.breakout_strategy import BreakoutStrategy
from backend.strategy.strategies.pullback_strategy import PullbackStrategy
from backend.strategy.strategies.mean_reversion import MeanReversionStrategy

__all__ = [
    "BaseStrategy",
    "TrendFollowingStrategy",
    "MomentumStrategy",
    "BreakoutStrategy",
    "PullbackStrategy",
    "MeanReversionStrategy",
]

