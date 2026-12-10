"""
Unified Strategy + Risk Orchestration Output Schemas for PS-02.
"""

from typing import List, Dict, Any, Optional
from pydantic import BaseModel, Field

from backend.watchlist.schemas.watchlist_schema import MarketRegimeType
from backend.strategy.schemas.strategy_schema import StrategyBatchOutput
from backend.strategy.schemas.trade_plan_schema import TradePlan
from backend.risk.schemas.risk_schema import RiskDecision, PortfolioState


class FinalTradeProposal(BaseModel):
    """Links a TradePlan to its authoritative RiskDecision."""
    trade_plan: TradePlan
    risk_decision: RiskDecision
    is_risk_approved: bool = False


class TradingPipelineResult(BaseModel):
    """Complete auditable output of the Strategy & Risk Orchestrator."""
    run_id: str
    watchlist_id: str
    trading_date: str
    universe: str
    market_regime: MarketRegimeType
    strategy_config_hash: str
    risk_config_hash: str
    risk_profile: str
    evaluated_at: str
    candidates_evaluated: int = 0
    strategy_qualified_count: int = 0
    valid_signals_count: int = 0
    valid_plans_count: int = 0
    approved_count: int = 0
    approved_with_restrictions_count: int = 0
    rejected_count: int = 0
    status: str = "COMPLETED"
    strategy_batch: StrategyBatchOutput
    final_proposals: List[FinalTradeProposal] = Field(default_factory=list)
    initial_portfolio: PortfolioState
    projected_portfolio: PortfolioState
    metadata: Dict[str, Any] = Field(default_factory=dict)

