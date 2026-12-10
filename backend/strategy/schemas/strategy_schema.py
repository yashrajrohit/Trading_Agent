"""
Strategy Context & Evaluation Schemas for PS-02 Strategy Engine.
"""

from typing import List, Dict, Any, Optional
import pandas as pd
from pydantic import BaseModel, Field, ConfigDict

from backend.watchlist.schemas.watchlist_schema import MarketRegimeType, MarketRegimeEvidence
from backend.strategy.schemas.signal_schema import StrategySignal
from backend.strategy.schemas.trade_plan_schema import TradePlan


class MarketContext(BaseModel):
    """
    Point-in-time historical market context passed to strategies and planners.
    Enforces strict cutoff_date boundary so future observations are inaccessible.
    """
    model_config = ConfigDict(arbitrary_types_allowed=True)

    watchlist_id: str
    trading_date: str
    cutoff_date: str
    universe: str
    market_regime: MarketRegimeType
    regime_evidence: Optional[MarketRegimeEvidence] = None
    is_data_stale: bool = False
    price_history_map: Dict[str, pd.DataFrame] = Field(default_factory=dict)
    indicator_history_map: Dict[str, pd.DataFrame] = Field(default_factory=dict)
    benchmark_df: Optional[pd.DataFrame] = None
    true_sector_map: Dict[str, Optional[str]] = Field(
        default_factory=dict,
        description="Authoritative Stock.sector per symbol (None if missing, distinguishing industry fallback)",
    )


class CandidateStrategyResult(BaseModel):
    """Complete strategy evaluation outcome for a single watchlist candidate."""
    symbol: str
    watchlist_rank: int
    watchlist_score: float
    applicable_strategies: List[str] = Field(default_factory=list)
    qualifying_strategies: List[str] = Field(default_factory=list)
    selected_strategy_id: Optional[str] = None
    signal: StrategySignal
    all_signals: List[StrategySignal] = Field(default_factory=list)
    trade_plan: Optional[TradePlan] = None
    no_trade_explanation: Optional[str] = None


class StrategyBatchOutput(BaseModel):
    """Aggregated output of evaluating an entire WatchlistResult."""
    run_id: str
    watchlist_id: str
    trading_date: str
    universe: str
    market_regime: MarketRegimeType
    strategy_config_hash: str
    evaluated_at: str
    candidates_evaluated: int = 0
    strategy_qualified_count: int = 0
    valid_signals_count: int = 0
    valid_plans_count: int = 0
    no_trade_count: int = 0
    invalid_plans_count: int = 0
    candidate_results: List[CandidateStrategyResult] = Field(default_factory=list)
    valid_trade_plans: List[TradePlan] = Field(default_factory=list)
    rejected_or_invalid_plans: List[TradePlan] = Field(default_factory=list)

