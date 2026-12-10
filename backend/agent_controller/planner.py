"""
Agent Planning & Tool-Step Selection Engine with Intent-Aware Routing.

Supports:
1. Grounded intent classification across TRADE_HISTORY, MARKET_RESEARCH,
   PORTFOLIO, STRATEGY_RESEARCH, GENERAL_QUANTBENCH, and TRADE_DECISION.
2. Intent-specific initial plan creation so non-trading queries do not execute
   an unnecessary mock order pipeline.
3. Gemini-driven multi-step planning (`GEMINI_AUTONOMOUS`) with structured validation.
4. Resilient deterministic planning (`DETERMINISTIC_FALLBACK`) whenever Gemini
   is unconfigured, disabled, rate-limited, or unavailable.
"""

import json
import re
from typing import Any, Dict, List, Optional

from backend.agent_controller.exceptions import GeminiClientError
from backend.agent_controller.gemini_client import GeminiClient
from backend.agent_controller.prompts import AGENT_SYSTEM_PROMPT, PLANNER_USER_PROMPT_TEMPLATE
from backend.agent_controller.schemas import (
    AgentIntentEnum,
    AgentPlan,
    AgentPlanStep,
    AgentRunRequest,
    ExecutionModeEnum,
    GeminiPlannerStepOutput,
    GeminiToolCallProposal,
)

_CANONICAL_STRATEGIES = [
    ("trend_following", ["trend", "trend following", "trend_following"]),
    ("momentum_strategy", ["momentum", "momentum_strategy"]),
    ("breakout_strategy", ["breakout", "breakout_strategy"]),
    ("pullback_strategy", ["pullback", "pullback_strategy"]),
    ("mean_reversion", ["mean reversion", "mean_reversion"]),
]


_SUPPORTED_UNIVERSE_CACHE: Optional[set] = None


def get_supported_universe_symbols() -> set:
    """Retrieve the set of supported stock tickers (base names like RELIANCE, NESTLEIND)."""
    global _SUPPORTED_UNIVERSE_CACHE
    if _SUPPORTED_UNIVERSE_CACHE is not None:
        return _SUPPORTED_UNIVERSE_CACHE

    symbols = set()
    # 1. From database
    try:
        from backend.database.connection import get_db_session
        from backend.database.models import Stock
        with get_db_session() as db:
            rows = db.query(Stock.symbol, Stock.nse_symbol).all()
            for sym, nse in rows:
                if sym:
                    symbols.add(sym.replace(".NS", "").upper())
                if nse:
                    symbols.add(nse.upper())
    except Exception:
        pass

    # 2. From indicator parquet files
    try:
        import glob
        from pathlib import Path
        for pfile in glob.glob("data/indicators/*.NS.parquet"):
            bname = Path(pfile).name.replace(".NS.parquet", "").replace(".parquet", "").upper()
            symbols.add(bname)
    except Exception:
        pass

    # 3. Fallback set of known NIFTY 50 constituents if db/filesystem is unpopulated
    fallback_nifty = {
        "ADANIENT", "ADANIPORTS", "APOLLOHOSP", "ASIANPAINT", "AXISBANK", "BAJAJ-AUTO", "BAJAJFINSV",
        "BAJFINANCE", "BEL", "BHARTIARTL", "BPCL", "BRITANNIA", "CIPLA", "COALINDIA", "DRREDDY",
        "EICHERMOT", "GRASIM", "HCLTECH", "HDFCBANK", "HDFCLIFE", "HEROMOTOCO", "HINDALCO",
        "HINDUNILVR", "ICICIBANK", "INDUSINDBK", "INFY", "ITC", "JSWSTEEL", "KOTAKBANK", "LT",
        "M&M", "MARUTI", "NESTLEIND", "NTPC", "ONGC", "POWERGRID", "RELIANCE", "SBILIFE", "SBIN",
        "SHRIRAMFIN", "SUNPHARMA", "TATACONSUM", "TATAMOTORS", "TATASTEEL", "TCS", "TECHM",
        "TITAN", "TRENT", "ULTRACEMCO", "WIPRO"
    }
    symbols.update(fallback_nifty)
    _SUPPORTED_UNIVERSE_CACHE = symbols
    return _SUPPORTED_UNIVERSE_CACHE


def extract_symbol_hint(text: str, preferred_symbol: Optional[str] = None) -> Optional[str]:
    if preferred_symbol and preferred_symbol.strip():
        sym = preferred_symbol.strip().upper()
        return sym if sym.endswith(".NS") else f"{sym}.NS"

    raw_text = text or ""
    clean_text = raw_text.strip()
    upper_text = clean_text.upper()

    universe = get_supported_universe_symbols()

    # 1. First priority: match any supported universe symbol (case-insensitively with word boundaries)
    sorted_universe = sorted(universe, key=len, reverse=True)
    for sym in sorted_universe:
        pattern = rf"\b{re.escape(sym)}(?:\.NS)?\b"
        if re.search(pattern, upper_text):
            return f"{sym}.NS"

    # Stop words to prevent common conversational / analytical keywords from being misread as tickers
    stop_words = {
        "NSE", "NIFTY", "NIFTY_50", "API", "BUY", "SELL", "STOP", "LOSS", "RISK",
        "AND", "OR", "THE", "FOR", "WITH", "ON", "IN", "TO", "NO", "YES", "PS",
        "GEMINI", "PAPER", "TRADE", "HOLD", "WHY", "WHAT", "HOW", "IS", "ARE",
        "EXPLAIN", "BEST", "SHARES", "STOCKS", "PORTFOLIO", "TODAY", "TOMORROW",
        "BEARISH", "BULLISH", "WEAK", "STRONG", "NEUTRAL", "SIGNALS", "SIGNAL",
        "UNDERPERFORMING", "OUTPERFORMING", "DOWNWARD", "UPWARD", "FALLING",
        "FIRST", "SECOND", "TOP", "THIS", "THAT", "NOT", "CANDIDATE", "WATCHLIST",
        "DIRECTION", "BIAS", "MARKET", "STRATEGY", "RESEARCH",
    }

    # 2. Second priority: structured inquiry patterns for arbitrary or unlisted ticker candidates
    # e.g., "Why is AAPL bearish?", "Explain signals in ZZZZ", "Is TSLA weak?"
    m_inq = re.search(
        r"\b(?:why\s+is|explain\s+(?:the\s+)?(?:bearish|bullish|weak|strong)?\s*signals?\s+(?:in|for|on)|about)\s+([A-Za-z0-9_.-]+)",
        clean_text,
        re.IGNORECASE,
    )
    if m_inq:
        cand = m_inq.group(1).upper()
        base = cand[:-3] if cand.endswith(".NS") else cand
        if base not in stop_words and len(base) >= 2:
            return cand if cand.endswith(".NS") else f"{cand}.NS"

    # 3. Third priority: standard uppercase token matching
    for tok in re.findall(r"\b([A-Z0-9&-]{2,15}(?:\.NS)?)\b", raw_text):
        base = tok[:-3] if tok.endswith(".NS") else tok
        if base not in stop_words and len(base) >= 2:
            return tok if tok.endswith(".NS") else f"{tok}.NS"

    return None


def resolve_contextual_candidate(
    objective: str,
    memory_repo: Optional[Any] = None,
    parent_session_id: Optional[str] = None,
) -> tuple[Optional[str], bool]:
    """
    Resolve contextual references like 'this stock', 'the first stock', 'the second stock'.
    Returns (resolved_symbol, is_ambiguous).
    """
    text = (objective or "").lower()

    is_second = any(p in text for p in ["second stock", "2nd stock", "second candidate", "2nd candidate"])
    is_first_or_this = any(p in text for p in [
        "first stock", "1st stock", "top stock", "first candidate", "1st candidate",
        "this stock", "this share", "this candidate", "that stock", "the stock"
    ])

    if not (is_second or is_first_or_this):
        return None, False

    target_idx = 1 if is_second else 0

    # 1. Try resolving from parent_session_id first
    if memory_repo and parent_session_id:
        try:
            sess = memory_repo.get_session_detail(parent_session_id)
            if sess and sess.decision and sess.decision.candidates:
                cands = sess.decision.candidates
                if len(cands) > target_idx:
                    sym = cands[target_idx].get("symbol")
                    if sym:
                        return sym, False
        except Exception:
            pass

    # 2. Try resolving from recent sessions in memory_repo
    if memory_repo:
        try:
            from backend.database.connection import get_db_session
            from backend.database.models import AgentSessionRecord
            with get_db_session() as db:
                rows = (
                    db.query(AgentSessionRecord)
                    .filter(
                        AgentSessionRecord.status == "COMPLETED",
                        AgentSessionRecord.final_action.in_([
                            "DIRECTIONAL_WATCHLIST_SCREENING",
                            "WATCHLIST_QUERY_RESULTS",
                            "MARKET_RESEARCH_CANDIDATES",
                        ])
                    )
                    .order_by(AgentSessionRecord.id.desc())
                    .limit(5)
                    .all()
                )
                for r in rows:
                    dec = json.loads(r.decision_summary_json or "{}")
                    cands = dec.get("candidates") or []
                    if cands and len(cands) > target_idx:
                        sym = cands[target_idx].get("symbol")
                        if sym:
                            return sym, False
        except Exception:
            pass

    # 3. Fallback to current directional screener output
    try:
        from backend.agent_controller.directional_screening import DirectionalWatchlistScreeningService
        svc = DirectionalWatchlistScreeningService()
        res = svc.screen(requested_direction="BEARISH", top_n=5)
        cands = res.get("candidates") or []
        if cands and len(cands) > target_idx:
            return cands[target_idx].get("symbol"), False
    except Exception:
        pass

    return None, True


def extract_strategy_hint(text: str, preferred_strategy: Optional[str] = None) -> Optional[str]:
    if preferred_strategy and preferred_strategy.strip():
        return preferred_strategy.strip().lower()
    lowered = (text or "").lower()
    for canon, aliases in _CANONICAL_STRATEGIES:
        if any(a in lowered for a in aliases):
            return canon
    return None


def is_memory_followup_objective(objective: str) -> bool:
    lowered = (objective or "").lower()
    return any(
        kw in lowered
        for kw in ["why did you", "previous", "earlier", "last run", "prior session", "rejected", "explain why"]
    )


def extract_requested_direction(objective: str) -> str:
    """Extract requested directional screening filter from objective text."""
    text = (objective or "").lower()
    if any(k in text for k in ["compare", "both", "bullish and bearish", "bearish and bullish"]):
        return "BOTH"
    if any(k in text for k in ["neutral", "sideways"]):
        return "NEUTRAL"
    if any(k in text for k in ["bearish", "weakening", "weakness", "weak", "underperforming", "losing ground", "fall tomorrow", "downward", "short"]):
        return "BEARISH"
    if any(k in text for k in ["bullish", "gaining strength", "strength", "strong", "outperforming", "gaining", "bull"]):
        return "BULLISH"
    return "ALL"


def classify_user_intent(
    objective: str,
    explicit_intent: Optional[str] = None,
    execute_paper_trade: bool = False,
) -> AgentIntentEnum:
    """Classify the user's objective into distinct intent categories with contextual precision."""
    if explicit_intent:
        try:
            return AgentIntentEnum(explicit_intent.upper())
        except ValueError:
            pass

    text = (objective or "").strip().lower()
    clean_text = " ".join(re.findall(r"[a-z0-9_]+", text))

    # 1. TRADE_HISTORY: questions about past trades, executions, exits, losses, journal, or previous decision memory
    trade_hist_patterns = [
        "latest trade", "last trade", "past trade", "previous trade", "my trade",
        "losing trade", "winning trade", "trade exit", "why did my", "how much did i earn",
        "trade history", "trades today", "recent trade", "closed trade", "last fill",
        "explain trade", "review trade", "explain my trade", "my latest trade", "my last trade",
        "why did you make the previous decision", "previous decision", "prior decision",
        "earlier decision", "last session", "journal"
    ]
    if any(p in text for p in trade_hist_patterns):
        if not any(k in text for k in ["recommend no_trade", "recommend no trade", "why no_trade", "why no trade"]):
            return AgentIntentEnum.TRADE_HISTORY

    # 2. MARKET_DIRECTION: questions asking about market direction, bias, bullish vs bearish, which stance to take
    # Examples:
    # "So in which direction should we trade?"
    # "Which direction should we take tomorrow?"
    # "What is our trading bias?"
    # "Should we go bullish or bearish?"
    # "Are we bullish or bearish?"
    # "What is the market direction?"
    direction_patterns = [
        "which direction", "what direction", "in which direction", "direction should we",
        "direction to take", "direction should i", "direction do we", "direction are we",
        "bullish or bearish", "bearish or bullish", "bull or bear",
        "are we bullish", "are we bearish", "is market bullish", "is the market bullish",
        "is nifty bullish", "is nifty bearish", "go bullish", "go bearish",
        "trading bias", "market bias", "directional bias", "our bias", "market direction",
        "what is the market direction", "market direction?",
        "directional stance", "long or short", "short or long", "should we go long", "should we go short"
    ]
    if any(p in text for p in direction_patterns):
        return AgentIntentEnum.MARKET_DIRECTION

    # 3. DIRECTIONAL WATCHLIST QUERIES: high-precision directional screening
    # Note: Check "compare" / "both" first
    if any(p in text for p in ["compare bullish and bearish", "compare bearish and bullish", "compare bullish", "compare bearish", "bullish and bearish"]):
        return AgentIntentEnum.WATCHLIST_QUERY
    if any(p in text for p in ["which bullish stocks are in my watchlist", "bullish stocks in my watchlist", "bullish stocks in the watchlist"]):
        return AgentIntentEnum.WATCHLIST_QUERY

    # Generalized stock-specific directional inquiry patterns
    # Handles arbitrary symbols (NESTLEIND, COALINDIA, BRITANNIA, INDUSINDBK, etc.) and contextual references
    stock_directional_inquiry_patterns = [
        r"\bwhy\s+is\s+([a-z0-9_&.-]+|\bthe\s+(?:first|second|top)\s+stock|\bthis\s+stock)\s+(?:not\s+)?(?:bearish|weak|underperforming|falling)\b",
        r"\bwhy\s+(?:is\s+)?([a-z0-9_&.-]+|\bthe\s+(?:first|second|top)\s+stock|\bthis\s+stock)\s+(?:showing\s+weakness|losing\s+ground)\b",
        r"\bexplain\s+(?:the\s+)?(?:bearish|weakness|downside)\s+signals?\s+(?:in|for|on)\s+([a-z0-9_&.-]+|\bthe\s+(?:first|second|top)\s+stock|\bthis\s+stock)\b",
        r"\bwhy\s+is\s+([a-z0-9_&.-]+|\bthe\s+(?:first|second|top)\s+stock|\bthis\s+stock)\s+not\s+bullish\b",
    ]
    if any(re.search(pat, text) for pat in stock_directional_inquiry_patterns):
        return AgentIntentEnum.BEARISH_WATCHLIST_QUERY

    stock_bullish_inquiry_patterns = [
        r"\bwhy\s+is\s+([a-z0-9_&.-]+|\bthe\s+(?:first|second|top)\s+stock|\bthis\s+stock)\s+(?:not\s+)?(?:bullish|strong|outperforming|gaining)\b",
        r"\bexplain\s+(?:the\s+)?(?:bullish|strength|upside)\s+signals?\s+(?:in|for|on)\s+([a-z0-9_&.-]+|\bthe\s+(?:first|second|top)\s+stock|\bthis\s+stock)\b",
    ]
    if any(re.search(pat, text) for pat in stock_bullish_inquiry_patterns):
        return AgentIntentEnum.BULLISH_WATCHLIST_QUERY

    # A. BEARISH_WATCHLIST_QUERY
    bearish_patterns = [
        "bearish stocks", "bearish shares", "bearish candidates", "bearish opportunities",
        "show bearish", "show me bearish", "find bearish", "which stocks are bearish",
        "weakening", "stocks are weakening", "stocks weakening", "which stocks are weakening",
        "showing weakness", "showing bearish momentum", "bearish momentum",
        "fall tomorrow", "stocks that may fall", "stocks may fall", "may fall tomorrow",
        "why is not bearish", "not bearish", "weakening despite a bullish market",
        "strongest bearish"
    ]
    if any(p in text for p in bearish_patterns):
        return AgentIntentEnum.BEARISH_WATCHLIST_QUERY

    # B. BULLISH_WATCHLIST_QUERY
    bullish_patterns = [
        "bullish stocks", "bullish shares", "bullish candidates", "bullish opportunities",
        "show bullish", "show me bullish", "find bullish", "which stocks are bullish",
        "gaining strength", "stocks are gaining strength", "stocks gaining strength",
        "which stocks are gaining strength", "bullish momentum", "strongest bullish",
        "what about bullish", "what about bullish stocks"
    ]
    if any(p in text for p in bullish_patterns):
        return AgentIntentEnum.BULLISH_WATCHLIST_QUERY

    # C. NEUTRAL_WATCHLIST_QUERY
    neutral_patterns = [
        "neutral stocks", "neutral shares", "neutral candidates", "which stocks are neutral",
        "show neutral", "show me neutral", "sideways stocks"
    ]
    if any(p in text for p in neutral_patterns):
        return AgentIntentEnum.NEUTRAL_WATCHLIST_QUERY

    # D. GENERAL WATCHLIST_QUERY
    watchlist_query_patterns = [
        "in my watchlist", "in the watchlist", "from my watchlist", "from the watchlist",
        "show my watchlist", "show me my watchlist", "show watchlist", "view watchlist",
        "display watchlist", "open watchlist", "check watchlist", "my watchlist"
    ]
    if any(p in text for p in watchlist_query_patterns):
        return AgentIntentEnum.WATCHLIST_QUERY

    # 4. TRADE_DECISION: explicit prompts asking to evaluate a trade or place a paper trade on a specific stock
    # Examples:
    # "Should I enter a paper trade on RELIANCE?"
    # "Should we buy RELIANCE today?"
    # "Place a paper trade on TCS"
    sym_hint = extract_symbol_hint(objective)
    trade_action_verbs = ["buy", "sell", "enter", "short", "long", "place a paper trade", "place trade"]
    has_action_verb = any(re.search(rf"\b{w}\b", text) for w in ["buy", "sell", "enter", "short"])
    if execute_paper_trade or (sym_hint and has_action_verb):
        return AgentIntentEnum.TRADE_DECISION
    explicit_trade_phrases = [
        "place a paper trade", "place one isolated paper trade", "place trade", "place a trade",
        "execute a trade", "execute trade", "paper trade on", "evaluate this trading opportunity",
        "buy shares", "enter position", "generate signal", "execute paper trade",
        "should we trade today", "should i trade today", "can we trade today", "can i trade today",
        "trade today", "should the agent place",
        "only trade if", "trading decision", "trade decision"
    ]
    if any(p in text for p in explicit_trade_phrases):
        return AgentIntentEnum.TRADE_DECISION

    # 5. MARKET_RESEARCH: questions about stock selection, discovery, what to trade, tomorrow's candidates
    # Examples:
    # "Which stocks should we consider trading tomorrow?"
    # "Which stocks should we trade tomorrow?"
    # "What should we trade?"
    # "Tell me what stocks I should trade tomorrow."
    # "Best shares for tomorrow to trade"
    mkt_research_patterns = [
        "what should we trade", "what should i trade", "what to trade",
        "which stocks should we consider", "which stocks should we trade",
        "what stocks should we trade", "what shares should we trade",
        "which stocks to trade", "what stocks to trade", "stocks to trade",
        "best shares", "best stocks", "stocks for tomorrow", "shares for tomorrow",
        "what should i watch", "watch tomorrow", "trade tomorrow", "strong momentum",
        "top stocks", "top shares", "good shares", "tomorrow's watchlist",
        "tomorrow watchlist", "show me tomorrow", "momentum stocks",
        "why no stocks qualified", "no stocks qualified", "candidate stocks", "candidate discovery",
        "scanner", "scan the market", "find opportunities", "screening"
    ]
    if any(p in text for p in mkt_research_patterns):
        return AgentIntentEnum.MARKET_RESEARCH

    # 6. PORTFOLIO_QUERY: questions about portfolio value, cash, positions, balances, equity
    portfolio_patterns = [
        "portfolio performing", "portfolio performance", "how is my portfolio", "my portfolio",
        "review my portfolio", "review my position", "my position", "open position",
        "open positions", "what positions", "current exposure", "cash balance", "my holdings",
        "portfolio value", "account balance", "portfolio breakdown", "portfolio health", "holdings"
    ]
    if any(p in text for p in portfolio_patterns):
        return AgentIntentEnum.PORTFOLIO_QUERY

    # 7. STRATEGY_RESEARCH: questions about strategy performance, walk-forward, PS-07/PS-11, rejection, why NO_TRADE
    strat_patterns = [
        "strategies performed", "best strategy", "strategies are currently", "strategy performance",
        "strategy rejected", "why was my strategy", "why did quantbench recommend no_trade",
        "why no_trade", "why no trade", "walk-forward", "walk forward", "strategy validation",
        "compare momentum and pullback", "ps-07", "ps-11", "strategy intelligence",
        "strategies have passed", "passed validation", "adaptive allocation", "strategies qualify",
        "strategy work", "compare strategies", "rejection"
    ]
    if any(p in text for p in strat_patterns):
        return AgentIntentEnum.STRATEGY_RESEARCH

    # 8. PLATFORM_OVERVIEW: questions about QuantBench platform, architecture, how it works, paper trading definition
    platform_patterns = [
        "what is quantbench", "how does quantbench work", "quantbench and how does it work",
        "how does the risk engine work", "explain paper trading", "what is paper trading",
        "what are the guardrails", "kill switch work", "platform documentation", "about quantbench",
        "how quantbench works", "platform overview"
    ]
    if any(p in text for p in platform_patterns):
        return AgentIntentEnum.PLATFORM_OVERVIEW

    # 9. GENERAL_CONVERSATION: greetings, chitchat
    greeting_patterns = ["hello", "hi", "hey", "good morning", "good afternoon", "thank you", "thanks"]
    if clean_text in greeting_patterns or any(clean_text.startswith(g + " ") for g in greeting_patterns):
        return AgentIntentEnum.GENERAL_CONVERSATION

    # 10. Single-stock analytical / indicator / news inquiries (e.g. "Analyze HDFCBANK", "What is RSI of SBIN?")
    if sym_hint:
        return AgentIntentEnum.MARKET_RESEARCH

    # Catch-alls
    if any(w in text for w in ["direction", "bias", "bullish", "bearish"]):
        return AgentIntentEnum.MARKET_DIRECTION
    if any(w in text for w in ["shares", "stocks", "market", "regime", "watch", "momentum", "nifty"]):
        return AgentIntentEnum.MARKET_RESEARCH
    if any(w in text for w in ["portfolio", "holdings", "positions", "equity", "cash"]):
        return AgentIntentEnum.PORTFOLIO_QUERY
    if any(w in text for w in ["strategy", "strategies", "validation", "backtest"]):
        return AgentIntentEnum.STRATEGY_RESEARCH

    return AgentIntentEnum.PLATFORM_OVERVIEW


class AgentPlanner:
    """Plans initial workflow and iteratively proposes next constrained tool calls."""

    def __init__(self, gemini_client: Optional[GeminiClient] = None):
        self.gemini_client = gemini_client or GeminiClient()

    def build_initial_plan(
        self,
        request: AgentRunRequest,
        mode: ExecutionModeEnum,
    ) -> AgentPlan:
        intent = classify_user_intent(request.objective, request.intent, execute_paper_trade=request.execute_paper_trade)
        steps: List[AgentPlanStep] = []

        if intent == AgentIntentEnum.TRADE_HISTORY:
            if is_memory_followup_objective(request.objective) or request.parent_session_id:
                steps.append(
                    AgentPlanStep(
                        step_no=len(steps) + 1,
                        title="Recall Prior Agent Session Memory",
                        tool_name="get_prior_agent_memory",
                        purpose="Retrieve prior research session rationale and decision context.",
                    )
                )
            steps.extend([
                AgentPlanStep(
                    step_no=len(steps) + 1,
                    title="Retrieve PS-06 Trade Journal Records",
                    tool_name="get_trade_journal_summary",
                    purpose="Retrieve verified execution history, entry/exit fills, orders, and trade explanations.",
                ),
                AgentPlanStep(
                    step_no=len(steps) + 1,
                    title="Inspect Paper Portfolio State & Open Protective Stops",
                    tool_name="get_paper_account_state",
                    purpose="Verify current position status, protective stops, and realized/unrealized P&L.",
                ),
            ])
        elif intent in (AgentIntentEnum.PORTFOLIO, AgentIntentEnum.PORTFOLIO_QUERY):
            steps = [
                AgentPlanStep(
                    step_no=1,
                    title="Inspect Paper Account Balances & Positions",
                    tool_name="get_paper_account_state",
                    purpose="Check cash balance, total equity, open positions, daily loss limit, and kill switch.",
                ),
                AgentPlanStep(
                    step_no=2,
                    title="Retrieve PS-06 Trade Journal Summary",
                    tool_name="get_trade_journal_summary",
                    purpose="Read realized performance and trade reconciliation status.",
                ),
            ]
        elif intent == AgentIntentEnum.MARKET_DIRECTION:
            steps = []
            has_followup = is_memory_followup_objective(request.objective) or bool(request.parent_session_id) or (request.objective or "").strip().lower().startswith(("so ", "then "))
            if has_followup:
                steps.append(
                    AgentPlanStep(
                        step_no=len(steps) + 1,
                        title="Recall Prior Agent Session Memory",
                        tool_name="get_prior_agent_memory",
                        purpose="Retrieve preceding research context and discussion topics.",
                    )
                )
            steps.extend([
                AgentPlanStep(
                    step_no=len(steps) + 1,
                    title="Read NIFTY Benchmark Regime & Market Breadth",
                    tool_name="get_market_overview",
                    purpose="Inspect authoritative index closing level, trend regime, and universe breadth.",
                ),
                AgentPlanStep(
                    step_no=len(steps) + 1,
                    title="Run Universe Scanner & Pre-Market Watchlist",
                    tool_name="get_scanner_watchlist_opportunities",
                    purpose="Retrieve candidate stocks, momentum scores, RSI, MACD, and setups.",
                ),
                AgentPlanStep(
                    step_no=len(steps) + 1,
                    title="Inspect Strategy Research & Eligibility (PS-07/PS-11)",
                    tool_name="get_strategy_research_eligibility",
                    purpose="Verify empirical strategy validation and allocation evidence.",
                ),
                AgentPlanStep(
                    step_no=len(steps) + 1,
                    title="Check Point-in-Time News & Event Risk (PS-08)",
                    tool_name="get_news_and_events",
                    purpose="Review point-in-time disclosures for event risk.",
                ),
            ])
        elif intent in [
            AgentIntentEnum.WATCHLIST_QUERY,
            AgentIntentEnum.BEARISH_WATCHLIST_QUERY,
            AgentIntentEnum.BULLISH_WATCHLIST_QUERY,
            AgentIntentEnum.NEUTRAL_WATCHLIST_QUERY,
        ]:
            steps = [
                AgentPlanStep(
                    step_no=1,
                    title="Read NIFTY Benchmark Regime Context",
                    tool_name="get_market_overview",
                    purpose="Inspect authoritative index closing level, trend regime, and breadth.",
                ),
                AgentPlanStep(
                    step_no=2,
                    title="Run Direction-Aware Watchlist Screening",
                    tool_name="screen_watchlist_by_direction",
                    purpose="Screen persisted indicators and watchlist for requested directional alignment and regime conflict.",
                ),
                AgentPlanStep(
                    step_no=3,
                    title="Check Point-in-Time News Disclosures (PS-08)",
                    tool_name="get_news_and_events",
                    purpose="Inspect corporate disclosures and event risk for screened candidates.",
                ),
                AgentPlanStep(
                    step_no=4,
                    title="Verify Strategy Research & Cash Delivery Restrictions (PS-07/PS-11)",
                    tool_name="get_strategy_research_eligibility",
                    purpose="Confirm research-only status and verify cash paper delivery rules.",
                ),
            ]
        elif intent == AgentIntentEnum.MARKET_RESEARCH:
            steps = [
                AgentPlanStep(
                    step_no=1,
                    title="Read NIFTY Benchmark Regime & Market Breadth",
                    tool_name="get_market_overview",
                    purpose="Inspect authoritative index closing level, trend regime, and universe breadth.",
                ),
                AgentPlanStep(
                    step_no=2,
                    title="Run Universe Scanner & Pre-Market Watchlist",
                    tool_name="get_scanner_watchlist_opportunities",
                    purpose="Retrieve top-ranked NSE candidates with multi-factor scores, RSI, and MACD indicators.",
                ),
                AgentPlanStep(
                    step_no=3,
                    title="Inspect Strategy Research & Eligibility (PS-07/PS-11)",
                    tool_name="get_strategy_research_eligibility",
                    purpose="Evaluate empirical strategy validation before proposing research watchlist candidates.",
                ),
                AgentPlanStep(
                    step_no=4,
                    title="Check Point-in-Time News & Events for Top Candidate",
                    tool_name="get_news_and_events",
                    purpose="Review point-in-time disclosures for event risk.",
                ),
                AgentPlanStep(
                    step_no=5,
                    title="Inspect Paper Portfolio Cash Availability (PS-05)",
                    tool_name="get_paper_account_state",
                    purpose="Verify paper cash reserves and active exposure constraints.",
                ),
            ]
        elif intent == AgentIntentEnum.STRATEGY_RESEARCH:
            steps = [
                AgentPlanStep(
                    step_no=1,
                    title="Inspect Strategy Research & Eligibility (PS-07/PS-11)",
                    tool_name="get_strategy_research_eligibility",
                    purpose="Load walk-forward validation folds, promotion status, and multi-strategy rankings.",
                ),
                AgentPlanStep(
                    step_no=2,
                    title="Recall Prior Agent Session Rejection Memory",
                    tool_name="get_prior_agent_memory",
                    purpose="Check earlier recorded reasons for capital preservation.",
                ),
                AgentPlanStep(
                    step_no=3,
                    title="Read Current Market Regime",
                    tool_name="get_market_overview",
                    purpose="Evaluate regime compatibility against active quantitative models.",
                ),
            ]
        elif intent in (AgentIntentEnum.PLATFORM_OVERVIEW, AgentIntentEnum.GENERAL_QUANTBENCH, AgentIntentEnum.GENERAL_CONVERSATION):
            steps = [
                AgentPlanStep(
                    step_no=1,
                    title="Inspect Market & Platform Context",
                    tool_name="get_market_overview",
                    purpose="Load verified platform operating context.",
                )
            ]
        else:
            # Default TRADE_DECISION workflow
            steps = [
                AgentPlanStep(
                    step_no=1,
                    title="Inspect Strategy Research & Eligibility (PS-07/PS-11)",
                    tool_name="get_strategy_research_eligibility",
                    purpose="Evaluate PS-07 promotions and PS-11 rankings honestly before selecting or adapting a strategy.",
                ),
                AgentPlanStep(
                    step_no=2,
                    title="Read Market Regime & Scanner Opportunities",
                    tool_name="get_scanner_watchlist_opportunities",
                    purpose="Load real NSE universe candidates, composite scores, and regime context.",
                ),
                AgentPlanStep(
                    step_no=3,
                    title="Inspect Target Stock & Point-in-Time News (PS-08)",
                    tool_name="get_news_and_events",
                    purpose="Check point-in-time company news/disclosures strictly <= market timestamp.",
                ),
                AgentPlanStep(
                    step_no=4,
                    title="Run Backtest vs Cost-Matched Buy-and-Hold",
                    tool_name="backtest_strategy_vs_buy_hold",
                    purpose="Compare strategy return, Sharpe, and drawdown against same-universe Buy-and-Hold.",
                ),
                AgentPlanStep(
                    step_no=5,
                    title="Deterministic Risk Sizing, Stop-Loss & Paper Account Check",
                    tool_name="evaluate_trade_risk_and_sizing",
                    purpose="Verify daily loss limit, kill switch, position sizing, and stop-loss validity.",
                ),
            ]

        notes: List[str] = [f"Classified user intent as {intent.value}."]
        if mode == ExecutionModeEnum.DETERMINISTIC_FALLBACK:
            notes.append("Running in DETERMINISTIC_FALLBACK mode (Gemini LLM unconfigured/rate-limited).")
        else:
            notes.append("Running in GEMINI_AUTONOMOUS planning mode.")

        return AgentPlan(
            objective=request.objective,
            paper_account_id=request.paper_account_id,
            mode=mode,
            intent=intent.value,
            steps=steps,
            notes=notes,
        )

    def next_step(
        self,
        request: AgentRunRequest,
        mode: ExecutionModeEnum,
        tools_catalog: str,
        observations: Dict[str, Any],
        steps_used: int,
        max_steps: int,
        remaining_tools: int,
    ) -> tuple[GeminiPlannerStepOutput, ExecutionModeEnum, Optional[str]]:
        """
        Decide next tool call via Gemini if active, else deterministically.
        Returns `(step_output, active_mode, fallback_notice_if_degraded)`.
        """
        intent = classify_user_intent(
            request.objective,
            request.intent,
            execute_paper_trade=request.execute_paper_trade,
        )

        if mode == ExecutionModeEnum.GEMINI_AUTONOMOUS:
            prompt = (
                f"User Intent: {intent.value}\n"
                + PLANNER_USER_PROMPT_TEMPLATE.format(
                    objective=request.objective,
                    paper_account_id=request.paper_account_id,
                    execute_paper_trade=request.execute_paper_trade,
                    allow_sandbox_research_trial=request.allow_sandbox_research_trial,
                    steps_used=steps_used,
                    max_steps=max_steps,
                    remaining_tools=remaining_tools,
                    tools_catalog=tools_catalog,
                    observations_json=json.dumps(observations, default=str)[:9000],
                )
            )
            try:
                step_out, _ = self.gemini_client.generate_structured(
                    system_prompt=AGENT_SYSTEM_PROMPT,
                    user_prompt=prompt,
                    schema_cls=GeminiPlannerStepOutput,
                )
                return step_out, ExecutionModeEnum.GEMINI_AUTONOMOUS, None
            except GeminiClientError as exc:
                notice = f"Gemini planning degraded ({exc.status_code}: {exc}); switched step to DETERMINISTIC_FALLBACK."
                det = self._deterministic_next_step(request, observations)
                return det, ExecutionModeEnum.DETERMINISTIC_FALLBACK, notice

        return self._deterministic_next_step(request, observations), ExecutionModeEnum.DETERMINISTIC_FALLBACK, None

    def _deterministic_next_step(
        self,
        request: AgentRunRequest,
        observations: Dict[str, Any],
    ) -> GeminiPlannerStepOutput:
        """Deterministic rule-based multi-step orchestration tailored by intent."""
        intent = classify_user_intent(request.objective, request.intent, execute_paper_trade=request.execute_paper_trade)
        sym_hint = extract_symbol_hint(request.objective, request.preferred_symbol)
        strat_hint = extract_strategy_hint(request.objective, request.preferred_strategy)

        # -------------------------------------------------------------
        # Intent A: TRADE_HISTORY
        # -------------------------------------------------------------
        if intent == AgentIntentEnum.TRADE_HISTORY:
            if (is_memory_followup_objective(request.objective) or request.parent_session_id) and "prior_memory" not in observations and "prior_memory_error" not in observations:
                return GeminiPlannerStepOutput(
                    thought_summary="Retrieving prior session memory to explain previous decision.",
                    next_action="CALL_TOOL",
                    tool_call=GeminiToolCallProposal(
                        tool_name="get_prior_agent_memory",
                        arguments={"parent_session_id": request.parent_session_id} if request.parent_session_id else {},
                        rationale="Recall prior decision context and reasoning.",
                    ),
                )
            if "trade_journal" not in observations and "trade_journal_error" not in observations:
                return GeminiPlannerStepOutput(
                    thought_summary="Retrieving verified PS-06 trade journal records and trade lifecycles.",
                    next_action="CALL_TOOL",
                    tool_call=GeminiToolCallProposal(
                        tool_name="get_trade_journal_summary",
                        arguments={"paper_account_id": request.paper_account_id, "allow_create_isolated": False},
                        rationale="Retrieve verified trade history, entry/exit fills, orders, and plain-language explanations.",
                    ),
                )
            if "account_state" not in observations and "account_state_error" not in observations:
                return GeminiPlannerStepOutput(
                    thought_summary="Inspecting paper account state to confirm position status and protective stops.",
                    next_action="CALL_TOOL",
                    tool_call=GeminiToolCallProposal(
                        tool_name="get_paper_account_state",
                        arguments={"paper_account_id": request.paper_account_id, "allow_create_isolated": False},
                        rationale="Check open positions and active protective stops.",
                    ),
                )
            return GeminiPlannerStepOutput(
                thought_summary="Synthesizing plain-language trade history explanation from verified journal entries.",
                next_action="FINALIZE",
            )

        # -------------------------------------------------------------
        # Intent B: PORTFOLIO / PORTFOLIO_QUERY
        # -------------------------------------------------------------
        if intent in (AgentIntentEnum.PORTFOLIO, AgentIntentEnum.PORTFOLIO_QUERY):
            if "account_state" not in observations and "account_state_error" not in observations:
                return GeminiPlannerStepOutput(
                    thought_summary="Reading paper account equity, available cash, and open positions.",
                    next_action="CALL_TOOL",
                    tool_call=GeminiToolCallProposal(
                        tool_name="get_paper_account_state",
                        arguments={"paper_account_id": request.paper_account_id, "allow_create_isolated": False},
                        rationale="Verify balances, open positions, and daily loss utilization.",
                    ),
                )
            if "trade_journal" not in observations and "trade_journal_error" not in observations:
                return GeminiPlannerStepOutput(
                    thought_summary="Retrieving trade journal to calculate total realized returns and trade count.",
                    next_action="CALL_TOOL",
                    tool_call=GeminiToolCallProposal(
                        tool_name="get_trade_journal_summary",
                        arguments={"paper_account_id": request.paper_account_id, "allow_create_isolated": False},
                        rationale="Read trade counts and net realized P&L.",
                    ),
                )
            return GeminiPlannerStepOutput(
                thought_summary="Synthesizing portfolio performance overview.",
                next_action="FINALIZE",
            )

        # -------------------------------------------------------------
        # Intent C: MARKET_DIRECTION
        # -------------------------------------------------------------
        if intent == AgentIntentEnum.MARKET_DIRECTION:
            has_followup = is_memory_followup_objective(request.objective) or bool(request.parent_session_id) or (request.objective or "").strip().lower().startswith(("so ", "then "))
            if has_followup and "prior_memory" not in observations and "prior_memory_error" not in observations:
                return GeminiPlannerStepOutput(
                    thought_summary="Retrieving prior session memory to ground contextual follow-up.",
                    next_action="CALL_TOOL",
                    tool_call=GeminiToolCallProposal(
                        tool_name="get_prior_agent_memory",
                        arguments={"parent_session_id": request.parent_session_id} if request.parent_session_id else {},
                        rationale="Recall preceding research discussion topics.",
                    ),
                )
            if "market_overview" not in observations and "market_overview_error" not in observations:
                return GeminiPlannerStepOutput(
                    thought_summary="Reading NIFTY 50 index regime, breadth, and authoritative settlement date.",
                    next_action="CALL_TOOL",
                    tool_call=GeminiToolCallProposal(
                        tool_name="get_market_overview",
                        arguments={},
                        rationale="Assess market-wide trend and index level.",
                    ),
                )
            if "scanner" not in observations and "scanner_error" not in observations:
                return GeminiPlannerStepOutput(
                    thought_summary="Scanning PS-02 watchlist for technical momentum and setup evidence.",
                    next_action="CALL_TOOL",
                    tool_call=GeminiToolCallProposal(
                        tool_name="get_scanner_watchlist_opportunities",
                        arguments={"universe": request.universe, "top_n": 5},
                        rationale="Evaluate individual stock indicators (RSI, MACD, RVOL).",
                    ),
                )
            if "strategy_research" not in observations and "strategy_research_error" not in observations:
                return GeminiPlannerStepOutput(
                    thought_summary="Checking PS-07 walk-forward out-of-sample edge and PS-11 allocation status.",
                    next_action="CALL_TOOL",
                    tool_call=GeminiToolCallProposal(
                        tool_name="get_strategy_research_eligibility",
                        arguments={},
                        rationale="Determine if strategy performance warrants a directional stance.",
                    ),
                )
            top_cands = (observations.get("scanner") or {}).get("candidates") or []
            top_sym = sym_hint or (top_cands[0]["symbol"] if top_cands else "RELIANCE.NS")
            if "news_events" not in observations and "news_events_error" not in observations:
                return GeminiPlannerStepOutput(
                    thought_summary=f"Checking point-in-time corporate disclosures for {top_sym}.",
                    next_action="CALL_TOOL",
                    tool_call=GeminiToolCallProposal(
                        tool_name="get_news_and_events",
                        arguments={"symbol": top_sym, "lookback_days": 14},
                        rationale="Review event risk before formulating directional recommendation.",
                    ),
                )
            return GeminiPlannerStepOutput(
                thought_summary="Synthesizing multi-factor market direction and trading bias analysis.",
                next_action="FINALIZE",
            )

        # -------------------------------------------------------------
        # Intent D: WATCHLIST_QUERY & DIRECTIONAL_WATCHLIST_QUERIES
        # -------------------------------------------------------------
        if intent in [
            AgentIntentEnum.WATCHLIST_QUERY,
            AgentIntentEnum.BEARISH_WATCHLIST_QUERY,
            AgentIntentEnum.BULLISH_WATCHLIST_QUERY,
            AgentIntentEnum.NEUTRAL_WATCHLIST_QUERY,
        ]:
            if "directional_screening" not in observations and "directional_screening_error" not in observations and "scanner" not in observations:
                req_dir = "BEARISH" if intent == AgentIntentEnum.BEARISH_WATCHLIST_QUERY else (
                    "BULLISH" if intent == AgentIntentEnum.BULLISH_WATCHLIST_QUERY else (
                        "NEUTRAL" if intent == AgentIntentEnum.NEUTRAL_WATCHLIST_QUERY else (
                            extract_requested_direction(request.objective)
                        )
                    )
                )
                sym_hint = extract_symbol_hint(request.objective)
                prior_cand = None
                if not sym_hint:
                    resolved_cand, _ = resolve_contextual_candidate(request.objective, parent_session_id=request.parent_session_id)
                    prior_cand = resolved_cand
                return GeminiPlannerStepOutput(
                    thought_summary=f"Running quantitative directional screening for {req_dir} candidates.",
                    next_action="CALL_TOOL",
                    tool_call=GeminiToolCallProposal(
                        tool_name="screen_watchlist_by_direction",
                        arguments={
                            "universe": request.universe,
                            "direction": req_dir,
                            "top_n": 10,
                            "symbol_inquiry": sym_hint,
                            "prior_candidate_symbol": prior_cand,
                        },
                        rationale=f"Screen persisted indicators for {req_dir} setups with regime conflict check.",
                    ),
                )
            if "market_overview" not in observations and "market_overview_error" not in observations:
                return GeminiPlannerStepOutput(
                    thought_summary="Reading index regime to contextualize directional screening.",
                    next_action="CALL_TOOL",
                    tool_call=GeminiToolCallProposal(
                        tool_name="get_market_overview",
                        arguments={},
                        rationale="Assess NIFTY benchmark trend regime and settlement context.",
                    ),
                )
            return GeminiPlannerStepOutput(
                thought_summary="Synthesizing direction-aware watchlist screening response.",
                next_action="FINALIZE",
            )

        # -------------------------------------------------------------
        # Intent E: MARKET_RESEARCH
        # -------------------------------------------------------------
        if intent == AgentIntentEnum.MARKET_RESEARCH:
            if "market_overview" not in observations and "market_overview_error" not in observations:
                return GeminiPlannerStepOutput(
                    thought_summary="Reading NIFTY 50 index level, trend regime, and market breadth.",
                    next_action="CALL_TOOL",
                    tool_call=GeminiToolCallProposal(
                        tool_name="get_market_overview",
                        arguments={},
                        rationale="Assess overall market trend and breadth.",
                    ),
                )
            if sym_hint and "stock_snapshot" not in observations and "stock_snapshot_error" not in observations:
                return GeminiPlannerStepOutput(
                    thought_summary=f"Reading latest OHLCV and indicator snapshot for {sym_hint}.",
                    next_action="CALL_TOOL",
                    tool_call=GeminiToolCallProposal(
                        tool_name="get_stock_snapshot",
                        arguments={"symbol": sym_hint},
                        rationale="Retrieve authoritative price, RSI, SMAs, and ATR for requested stock.",
                    ),
                )
            if "scanner" not in observations and "scanner_error" not in observations:
                return GeminiPlannerStepOutput(
                    thought_summary="Scanning NIFTY 50 universe for top quantitative momentum & trend candidates.",
                    next_action="CALL_TOOL",
                    tool_call=GeminiToolCallProposal(
                        tool_name="get_scanner_watchlist_opportunities",
                        arguments={"universe": request.universe, "top_n": 5},
                        rationale="Retrieve ranked stock scanner candidates with composite scores and indicators.",
                    ),
                )
            if "strategy_research" not in observations and "strategy_research_error" not in observations:
                return GeminiPlannerStepOutput(
                    thought_summary="Checking PS-07/PS-11 strategy validation and promotion gates.",
                    next_action="CALL_TOOL",
                    tool_call=GeminiToolCallProposal(
                        tool_name="get_strategy_research_eligibility",
                        arguments={},
                        rationale="Verify strategy evidence to support watchlist candidates.",
                    ),
                )
            top_cands = (observations.get("scanner") or {}).get("candidates") or []
            top_sym = sym_hint or (top_cands[0]["symbol"] if top_cands else None)
            if top_sym and "news_events" not in observations and "news_events_error" not in observations:
                return GeminiPlannerStepOutput(
                    thought_summary=f"Checking point-in-time financial news for {top_sym}.",
                    next_action="CALL_TOOL",
                    tool_call=GeminiToolCallProposal(
                        tool_name="get_news_and_events",
                        arguments={"symbol": top_sym, "lookback_days": 14},
                        rationale="Check point-in-time disclosures for event risk.",
                    ),
                )
            if "account_state" not in observations and "account_state_error" not in observations:
                return GeminiPlannerStepOutput(
                    thought_summary="Inspecting paper account cash balance to frame portfolio risk context.",
                    next_action="CALL_TOOL",
                    tool_call=GeminiToolCallProposal(
                        tool_name="get_paper_account_state",
                        arguments={"paper_account_id": request.paper_account_id, "allow_create_isolated": False},
                        rationale="Check available paper cash reserve.",
                    ),
                )
            return GeminiPlannerStepOutput(
                thought_summary="Synthesizing research watchlist and market condition analysis.",
                next_action="FINALIZE",
            )

        # -------------------------------------------------------------
        # Intent D: STRATEGY_RESEARCH
        # -------------------------------------------------------------
        if intent == AgentIntentEnum.STRATEGY_RESEARCH:
            if "strategy_research" not in observations and "strategy_research_error" not in observations:
                return GeminiPlannerStepOutput(
                    thought_summary="Retrieving PS-07 walk-forward results and PS-11 strategy intelligence.",
                    next_action="CALL_TOOL",
                    tool_call=GeminiToolCallProposal(
                        tool_name="get_strategy_research_eligibility",
                        arguments={"preferred_strategy": strat_hint},
                        rationale="Inspect walk-forward stability, Sharpe ratios, and promotion gating.",
                    ),
                )
            if "memory" not in observations and "memory_error" not in observations:
                return GeminiPlannerStepOutput(
                    thought_summary="Recalling prior agent rejection rationale from persistent memory.",
                    next_action="CALL_TOOL",
                    tool_call=GeminiToolCallProposal(
                        tool_name="get_prior_agent_memory",
                        arguments={"limit": 5},
                        rationale="Check historical rejection notes.",
                    ),
                )
            if "market_overview" not in observations and "market_overview_error" not in observations:
                return GeminiPlannerStepOutput(
                    thought_summary="Checking current market regime context.",
                    next_action="CALL_TOOL",
                    tool_call=GeminiToolCallProposal(
                        tool_name="get_market_overview",
                        arguments={},
                        rationale="Correlate strategy performance with market regime.",
                    ),
                )
            return GeminiPlannerStepOutput(
                thought_summary="Synthesizing strategy research explanation.",
                next_action="FINALIZE",
            )

        # -------------------------------------------------------------
        # Intent G: PLATFORM_OVERVIEW / GENERAL_QUANTBENCH
        # -------------------------------------------------------------
        if intent in (AgentIntentEnum.PLATFORM_OVERVIEW, AgentIntentEnum.GENERAL_QUANTBENCH):
            if "market_overview" not in observations and "market_overview_error" not in observations:
                return GeminiPlannerStepOutput(
                    thought_summary="Loading live market context to ground platform overview explanation.",
                    next_action="CALL_TOOL",
                    tool_call=GeminiToolCallProposal(
                        tool_name="get_market_overview",
                        arguments={},
                        rationale="Provide grounded context for QuantBench platform explanation.",
                    ),
                )
            return GeminiPlannerStepOutput(
                thought_summary="Synthesizing platform overview and safety architecture explanation.",
                next_action="FINALIZE",
            )

        # -------------------------------------------------------------
        # Intent H: GENERAL_CONVERSATION
        # -------------------------------------------------------------
        if intent == AgentIntentEnum.GENERAL_CONVERSATION:
            return GeminiPlannerStepOutput(
                thought_summary="Providing welcoming and informative conversational response.",
                next_action="FINALIZE",
            )

        # -------------------------------------------------------------
        # Intent F: TRADE_DECISION (Standard evaluation pipeline)
        # -------------------------------------------------------------
        if (is_memory_followup_objective(request.objective) or request.parent_session_id) and "memory" not in observations:
            return GeminiPlannerStepOutput(
                thought_summary="Checking persisted agent memory first for prior evaluation history.",
                next_action="CALL_TOOL",
                tool_call=GeminiToolCallProposal(
                    tool_name="get_prior_agent_memory",
                    arguments={"symbol": sym_hint, "limit": 5},
                    rationale="Recall prior analysis & rejection reasons before re-evaluating.",
                ),
            )

        if "account_state" not in observations:
            return GeminiPlannerStepOutput(
                thought_summary="Inspecting target paper account state, kill switch, and open positions.",
                next_action="CALL_TOOL",
                tool_call=GeminiToolCallProposal(
                    tool_name="get_paper_account_state",
                    arguments={"paper_account_id": request.paper_account_id, "allow_create_isolated": True},
                    rationale="Verify MockBroker balance, daily loss utilization, and kill-switch status.",
                ),
            )

        if "strategy_research" not in observations:
            return GeminiPlannerStepOutput(
                thought_summary="Inspecting PS-07 promotion gates and PS-11 strategy ranking & eligibility.",
                next_action="CALL_TOOL",
                tool_call=GeminiToolCallProposal(
                    tool_name="get_strategy_research_eligibility",
                    arguments={"preferred_strategy": strat_hint},
                    rationale="Select or adapt strategy strictly based on PS-07/PS-11 empirical evidence.",
                ),
            )

        sr = observations.get("strategy_research") or {}
        chosen_strategy = sr.get("recommended_research_strategy") or strat_hint or "trend_following"

        if not sym_hint and "scanner" not in observations:
            return GeminiPlannerStepOutput(
                thought_summary="Reading market regime and top scanner/watchlist NSE candidates.",
                next_action="CALL_TOOL",
                tool_call=GeminiToolCallProposal(
                    tool_name="get_scanner_watchlist_opportunities",
                    arguments={"universe": request.universe, "top_n": 5},
                    rationale="Identify strongest liquid NIFTY_50 opportunity.",
                ),
            )

        target_symbol = sym_hint
        if not target_symbol:
            cands = (observations.get("scanner") or {}).get("candidates") or []
            target_symbol = str(cands[0]["symbol"]) if cands else "RELIANCE.NS"

        if "stock_snapshot" not in observations:
            return GeminiPlannerStepOutput(
                thought_summary=f"Reading latest OHLCV & indicator snapshot for {target_symbol}.",
                next_action="CALL_TOOL",
                tool_call=GeminiToolCallProposal(
                    tool_name="get_stock_snapshot",
                    arguments={"symbol": target_symbol},
                    rationale="Fetch authoritative price, ATR, and trend context.",
                ),
            )

        if "news_events" not in observations:
            snap = observations.get("stock_snapshot") or {}
            latest_dt = snap.get("latest_date")
            cutoff_iso = f"{latest_dt}T23:59:59+05:30" if latest_dt else None
            return GeminiPlannerStepOutput(
                thought_summary=f"Checking point-in-time PS-08 financial news & disclosures for {target_symbol}.",
                next_action="CALL_TOOL",
                tool_call=GeminiToolCallProposal(
                    tool_name="get_news_and_events",
                    arguments={"symbol": target_symbol, "cutoff_iso": cutoff_iso, "lookback_days": 14},
                    rationale="Incorporate strictly point-in-time event risk without look-ahead.",
                ),
            )

        if "backtest" not in observations and "backtest_error" not in observations:
            snap = observations.get("stock_snapshot") or {}
            end_dt = snap.get("latest_date") or "2026-10-30"
            return GeminiPlannerStepOutput(
                thought_summary=f"Running backtest of {chosen_strategy} vs cost-matched Buy-and-Hold.",
                next_action="CALL_TOOL",
                tool_call=GeminiToolCallProposal(
                    tool_name="backtest_strategy_vs_buy_hold",
                    arguments={
                        "strategy_id": chosen_strategy,
                        "universe": request.universe,
                        "start_date": "2026-09-15",
                        "end_date": end_dt,
                        "initial_capital": 1_000_000.0,
                        "risk_profile": "BALANCED",
                    },
                    rationale="Validate strategy performance honestly against same-universe Buy-and-Hold.",
                ),
            )

        if "risk_evaluation" not in observations and "risk_evaluation_error" not in observations:
            return GeminiPlannerStepOutput(
                thought_summary=f"Evaluating deterministic risk sizing & stop-loss for {target_symbol}.",
                next_action="CALL_TOOL",
                tool_call=GeminiToolCallProposal(
                    tool_name="evaluate_trade_risk_and_sizing",
                    arguments={
                        "paper_account_id": request.paper_account_id,
                        "symbol": target_symbol,
                        "strategy_id": chosen_strategy,
                    },
                    rationale="Compute Risk Engine approval, share sizing, and protective stop level.",
                ),
            )

        no_eligible = bool(sr.get("no_eligible_strategy", True))
        risk_eval = observations.get("risk_evaluation") or {}
        can_trade = (not no_eligible) or bool(request.allow_sandbox_research_trial)

        if (
            request.execute_paper_trade
            and can_trade
            and risk_eval.get("approved")
            and "execution" not in observations
        ):
            bh = (observations.get("backtest") or {}).get("buy_and_hold") or {}
            bench_ctx = (
                f"{chosen_strategy} return {(observations.get('backtest') or {}).get('strategy_total_return_pct', 0)}% "
                f"vs Buy-and-Hold {bh.get('return_pct', 'N/A')}%"
            )
            return GeminiPlannerStepOutput(
                thought_summary=f"Submitting Risk-approved paper BUY with automatic protective SELL STOP_MARKET on {request.paper_account_id}.",
                next_action="CALL_TOOL",
                tool_call=GeminiToolCallProposal(
                    tool_name="submit_paper_buy_with_stop",
                    arguments={
                        "paper_account_id": request.paper_account_id,
                        "symbol": target_symbol,
                        "strategy_id": chosen_strategy,
                        "quantity": int(risk_eval.get("approved_quantity") or 1),
                        "entry_price": float(risk_eval.get("entry_price") or 100.0),
                        "stop_loss": float(risk_eval.get("stop_loss") or 95.0),
                        "target_price": float(risk_eval.get("target_price")) if risk_eval.get("target_price") else None,
                        "risk_approval_id": str(risk_eval.get("risk_approval_id") or f"RISK_AG_{uuid.uuid4().hex[:8].upper()}"),
                        "trade_plan_id": risk_eval.get("trade_plan_id"),
                        "user_objective": request.objective[:500],
                        "benchmark_context": bench_ctx,
                    },
                    rationale="Execute simulated buy order on MockBroker backed by mandatory protective stop-loss.",
                ),
            )

        return GeminiPlannerStepOutput(
            thought_summary="All required research & risk evidence gathered. Finalizing decision.",
            next_action="FINALIZE",
            recommended_strategy=chosen_strategy,
            recommended_symbol=target_symbol,
            decision_intent="NO_TRADE" if (no_eligible and not request.allow_sandbox_research_trial) else None,
        )
