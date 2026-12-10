"""Pydantic schemas for Gemini Agent Controller, Tool Registry, Memory, and Execution Reports."""

from enum import Enum
from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, Field


class GeminiStatusEnum(str, Enum):
    NOT_CONFIGURED = "NOT_CONFIGURED"
    DISABLED = "DISABLED"
    CONNECTED = "CONNECTED"
    RATE_LIMITED = "RATE_LIMITED"
    UNAVAILABLE = "UNAVAILABLE"
    AUTHENTICATION_ERROR = "AUTHENTICATION_ERROR"
    MODEL_NOT_FOUND = "MODEL_NOT_FOUND"


class ExecutionModeEnum(str, Enum):
    GEMINI_AUTONOMOUS = "GEMINI_AUTONOMOUS"
    DETERMINISTIC_FALLBACK = "DETERMINISTIC_FALLBACK"


class AgentIntentEnum(str, Enum):
    PLATFORM_OVERVIEW = "PLATFORM_OVERVIEW"
    MARKET_DIRECTION = "MARKET_DIRECTION"
    MARKET_RESEARCH = "MARKET_RESEARCH"
    WATCHLIST_QUERY = "WATCHLIST_QUERY"
    BEARISH_WATCHLIST_QUERY = "BEARISH_WATCHLIST_QUERY"
    BULLISH_WATCHLIST_QUERY = "BULLISH_WATCHLIST_QUERY"
    NEUTRAL_WATCHLIST_QUERY = "NEUTRAL_WATCHLIST_QUERY"
    TRADE_DECISION = "TRADE_DECISION"
    PORTFOLIO_QUERY = "PORTFOLIO_QUERY"
    PORTFOLIO = "PORTFOLIO"
    TRADE_HISTORY = "TRADE_HISTORY"
    STRATEGY_RESEARCH = "STRATEGY_RESEARCH"
    GENERAL_CONVERSATION = "GENERAL_CONVERSATION"
    GENERAL_QUANTBENCH = "GENERAL_QUANTBENCH"


class DirectionalSignalClassification(str, Enum):
    BULLISH = "BULLISH"
    BEARISH = "BEARISH"
    NEUTRAL = "NEUTRAL"
    INSUFFICIENT_DATA = "INSUFFICIENT_DATA"


class DirectionalStrength(str, Enum):
    STRONG = "STRONG"
    MODERATE = "MODERATE"
    WEAK = "WEAK"


class DataFreshnessClassification(str, Enum):
    CURRENT_SESSION = "CURRENT_SESSION"
    LATEST_COMPLETED_SESSION = "LATEST_COMPLETED_SESSION"
    DELAYED_DATA = "DELAYED_DATA"
    STALE_DATA = "STALE_DATA"
    MISSING_DATA = "MISSING_DATA"


class DirectionalCandidateSummary(BaseModel):
    symbol: str
    company_name: str
    sector: str = "Diversified"
    close: Optional[float] = None
    latest_date: str
    sma_20: Optional[float] = None
    sma_50: Optional[float] = None
    sma_200: Optional[float] = None
    rsi_14: Optional[float] = None
    macd: Optional[float] = None
    macd_signal: Optional[float] = None
    macd_histogram: Optional[float] = None
    relative_volume: float = 1.0
    relative_strength_20d: float = 0.0
    stock_direction: DirectionalSignalClassification
    directional_strength: DirectionalStrength
    market_regime: str
    regime_alignment: bool
    regime_conflict: bool
    supporting_signals: List[str] = Field(default_factory=list)
    contradictory_signals: List[str] = Field(default_factory=list)
    news_status: str = "NO_RELEVANT_DISCLOSURES_FOUND"
    news_events: List[Dict[str, Any]] = Field(default_factory=list)
    research_status: str = "RESEARCH_ONLY"
    short_supported: bool = False
    execution_notice: str = "NSE Cash delivery paper trading accounts do not support short positions."


class DirectionalScreeningResult(BaseModel):
    requested_direction: str
    market_regime: str
    index_level: float
    screening_universe: str
    screened_count: int
    candidate_count: int
    data_as_of: str
    data_freshness: str
    final_status: str
    candidates: List[DirectionalCandidateSummary] = Field(default_factory=list)
    explanation: str


class ToolPermission(str, Enum):
    READ_ONLY = "READ_ONLY"
    PAPER_WRITE = "PAPER_WRITE"


class GeminiHealthStatus(BaseModel):
    status: GeminiStatusEnum
    configured: bool
    enabled: bool
    model: str
    transport: str = "NONE"  # SDK | REST_HTTPX | NONE
    validated_live: bool = False
    fallback_mode_active: bool = True
    message: str
    checked_at_utc: str
    latency_ms: Optional[float] = None
    http_status: Optional[int] = None
    actionable_error: Optional[str] = None


class GeminiToolCallProposal(BaseModel):
    tool_name: str = Field(..., min_length=1, max_length=96)
    arguments: Dict[str, Any] = Field(default_factory=dict)
    rationale: str = ""


class GeminiPlannerStepOutput(BaseModel):
    thought_summary: str
    next_action: Literal["CALL_TOOL", "FINALIZE"]
    tool_call: Optional[GeminiToolCallProposal] = None
    recommended_strategy: Optional[str] = None
    recommended_symbol: Optional[str] = None
    decision_intent: Optional[Literal["PAPER_BUY", "PAPER_SELL", "NO_TRADE"]] = None
    plain_language_rationale: Optional[str] = None


class ToolSpec(BaseModel):
    name: str
    description: str
    permission: ToolPermission
    subsystem: str
    parameter_schema: Dict[str, Any]


class AgentPlanStep(BaseModel):
    step_no: int
    title: str
    tool_name: str
    purpose: str
    status: str = "PENDING"  # PENDING | COMPLETED | SKIPPED | FAILED


class AgentPlan(BaseModel):
    objective: str
    paper_account_id: str
    mode: ExecutionModeEnum
    intent: Optional[str] = None
    steps: List[AgentPlanStep] = Field(default_factory=list)
    notes: List[str] = Field(default_factory=list)


class ToolCallRecord(BaseModel):
    call_id: str
    step_index: int
    tool_name: str
    permission: ToolPermission
    status: str  # SUCCESS | FAILED | BLOCKED
    arguments: Dict[str, Any] = Field(default_factory=dict)
    result_summary: Dict[str, Any] = Field(default_factory=dict)
    error_message: Optional[str] = None
    duration_ms: int = 0
    created_at_utc: str


class AgentTimelineEvent(BaseModel):
    event_id: str
    seq_no: int
    event_type: str  # PLAN | GEMINI_STEP | TOOL_CALL | SAFETY_CHECK | DECISION | EXECUTION | JOURNAL | MEMORY
    title: str
    detail: Dict[str, Any] = Field(default_factory=dict)
    created_at_utc: str


class StrategyEligibilitySummary(BaseModel):
    strategy_id: str
    eligible: bool
    research_status: Optional[str] = None
    allocation_weight: Optional[float] = None
    rationale: str


class BacktestEvidenceSummary(BaseModel):
    strategy_id: str
    universe: str
    start_date: str
    end_date: str
    strategy_return_pct: float = 0.0
    strategy_sharpe: float = 0.0
    strategy_max_drawdown_pct: float = 0.0
    total_trades: int = 0
    buy_and_hold_return_pct: Optional[float] = None
    buy_and_hold_cagr_pct: Optional[float] = None
    excess_return_vs_buy_hold_pct: Optional[float] = None
    outperformed_buy_and_hold: Optional[bool] = None
    backtest_run_id: Optional[str] = None


class RiskEvaluationSummary(BaseModel):
    approved: bool
    rejection_reason: Optional[str] = None
    position_size_shares: int = 0
    position_value_inr: float = 0.0
    stop_loss_price: Optional[float] = None
    target_price: Optional[float] = None
    daily_loss_pct: float = 0.0
    kill_switch_active: bool = False
    warnings: List[str] = Field(default_factory=list)


class ExecutionOrderSummary(BaseModel):
    executed: bool
    order_id: Optional[str] = None
    protective_stop_order_id: Optional[str] = None
    symbol: Optional[str] = None
    side: Optional[str] = None
    quantity: int = 0
    fill_price: Optional[float] = None
    order_status: Optional[str] = None
    journal_trade_id: Optional[str] = None
    reconciled: bool = False


class AgentDecision(BaseModel):
    final_action: str  # PAPER_BUY | PAPER_SELL | NO_TRADE | HALTED_BY_RISK | BLOCKED | TRADE_EXPLANATION | RESEARCH_WATCHLIST | PORTFOLIO_REVIEW | STRATEGY_EXPLANATION | GENERAL_QA | DIRECTIONAL_WATCHLIST_SCREENING
    intent: Optional[str] = None
    selected_strategy: Optional[str] = None
    selected_symbol: Optional[str] = None
    strategy_adapted_from: Optional[str] = None
    eligible_strategies: List[StrategyEligibilitySummary] = Field(default_factory=list)
    backtest_evidence: Optional[BacktestEvidenceSummary] = None
    risk_evaluation: Optional[RiskEvaluationSummary] = None
    execution_summary: Optional[ExecutionOrderSummary] = None
    news_context_checked: bool = False
    news_events_count: int = 0
    news_context_summary: str = ""
    requested_direction: Optional[str] = None
    market_regime: Optional[str] = None
    data_freshness: Optional[str] = None
    data_date: Optional[str] = None
    screened_count: Optional[int] = None
    candidate_count: Optional[int] = None
    candidates: Optional[List[Dict[str, Any]]] = None
    final_recommendation: Optional[str] = None
    plain_language_explanation: str = ""
    safety_notes: List[str] = Field(default_factory=list)


class AgentRunRequest(BaseModel):
    objective: str = Field(..., min_length=3, max_length=2000)
    paper_account_id: str = Field(default="paper_hackathon_demo", min_length=3, max_length=64)
    execute_paper_trade: bool = False
    allow_sandbox_research_trial: bool = False
    intent: Optional[str] = Field(default=None, max_length=64)
    requested_direction: Optional[str] = Field(default=None, max_length=16)
    preferred_strategy: Optional[str] = Field(default=None, max_length=64)
    preferred_symbol: Optional[str] = Field(default=None, max_length=32)
    universe: str = Field(default="NIFTY_50", max_length=32)
    parent_session_id: Optional[str] = Field(default=None, max_length=64)
    request_id: Optional[str] = Field(default=None, max_length=64)


class AgentRunResult(BaseModel):
    session_id: str
    request_id: Optional[str] = None
    parent_session_id: Optional[str] = None
    user_objective: str
    execution_mode: ExecutionModeEnum
    intent: Optional[str] = None
    status: str  # COMPLETED | FAILED | BLOCKED
    gemini_status: GeminiStatusEnum
    gemini_model: Optional[str] = None
    paper_account_id: str
    plan: AgentPlan
    decision: AgentDecision
    tool_calls: List[ToolCallRecord] = Field(default_factory=list)
    timeline: List[AgentTimelineEvent] = Field(default_factory=list)
    safety_flags: Dict[str, Any] = Field(default_factory=dict)
    created_at_utc: str
    completed_at_utc: str


class AgentSessionSummary(BaseModel):
    session_id: str
    parent_session_id: Optional[str] = None
    user_objective: str
    execution_mode: str
    status: str
    gemini_status: str
    paper_account_id: str
    selected_strategy: Optional[str] = None
    final_action: Optional[str] = None
    created_at_utc: str
    completed_at_utc: Optional[str] = None


class AgentSessionDetail(BaseModel):
    session: AgentSessionSummary
    plan: Optional[AgentPlan] = None
    decision: Optional[AgentDecision] = None
    tool_calls: List[ToolCallRecord] = Field(default_factory=list)
    timeline: List[AgentTimelineEvent] = Field(default_factory=list)
    explanation_text: Optional[str] = None
    error_message: Optional[str] = None

