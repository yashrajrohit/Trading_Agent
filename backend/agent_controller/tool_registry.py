"""
Constrained Typed Tool Registry for the Autonomous Quant Research & Paper Agent.

All tools bind directly to existing PS-02 through PS-12 platform services with
strict Pydantic argument validation. Exposes ZERO raw SQL, shell, filesystem,
live broker, or risk-override tools.
"""

from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeoutError
from datetime import datetime, timedelta
import json
from typing import Any, Callable, Dict, List, Optional, Tuple, Type
import uuid

from pydantic import BaseModel, Field

from backend.agent_controller.config import AgentControllerConfig, sanitize_agent_text
from backend.agent_controller.exceptions import (
    AgentSafetyViolationError,
    UnknownAgentToolError,
)
from backend.agent_controller.memory import AgentMemoryRepository
from backend.agent_controller.safety import AgentSafetyGuard
from backend.agent_controller.schemas import ToolPermission, ToolSpec
from backend.backtesting.backtest_service import BacktestService
from backend.data_engine.data_service import MarketDataService
from backend.database.connection import get_db_session
from backend.database.models import FinancialEventRecord, Stock
from backend.indicators.indicator_service import IndicatorService
from backend.paper_trading.broker.mock_broker import MockBroker
from backend.paper_trading.market.market_session_manager import MarketSessionManager, SessionPhase
from backend.paper_trading.orders.protective_stop_coordinator import ProtectiveStopCoordinator
from backend.paper_trading.risk.paper_risk_adapter import PaperRiskAdapter
from backend.paper_trading.schemas.fill_schema import MarketQuote
from backend.paper_trading.schemas.order_schema import (
    PaperOrder,
    PaperOrderSide,
    PaperOrderStatus,
    PaperOrderType,
    PaperTimeInForce,
)
from backend.risk.schemas.risk_schema import RiskDecisionType
from backend.stock_scanner.scanner_service import ScannerService
from backend.strategy.schemas.trade_plan_schema import PlanStatus, TradeDirection, TradePlan
from backend.trade_journal.services.source_loader import JournalSourceLoader
from backend.trade_journal.services.trade_journal_service import TradeJournalService
from backend.watchlist.watchlist_builder import WatchlistBuilder


# ------------------------------------------------------------------
# Strict Pydantic Input Schemas
# ------------------------------------------------------------------
class EmptyInput(BaseModel):
    pass


class SymbolInput(BaseModel):
    symbol: str = Field(..., min_length=2, max_length=32)


class ScannerInput(BaseModel):
    universe: str = Field(default="NIFTY_50", max_length=32)
    top_n: int = Field(default=5, ge=1, le=20)
    direction: Optional[str] = Field(default=None, max_length=16)


class DirectionalScreeningInput(BaseModel):
    universe: str = Field(default="NIFTY_50", max_length=32)
    direction: str = Field(default="BEARISH", max_length=16)
    top_n: int = Field(default=10, ge=1, le=50)
    symbol_inquiry: Optional[str] = Field(default=None, max_length=32)
    prior_candidate_symbol: Optional[str] = Field(default=None, max_length=32)


class NewsInput(BaseModel):
    symbol: str = Field(..., min_length=2, max_length=32)
    cutoff_iso: Optional[str] = Field(default=None, max_length=64)
    lookback_days: int = Field(default=7, ge=1, le=90)


class StrategyResearchInput(BaseModel):
    preferred_strategy: Optional[str] = Field(default=None, max_length=64)


class BacktestVsBuyHoldInput(BaseModel):
    strategy_id: str = Field(default="trend_following", min_length=2, max_length=64)
    universe: str = Field(default="NIFTY_50", max_length=32)
    start_date: str = Field(default="2025-10-01", pattern=r"^\d{4}-\d{2}-\d{2}$")
    end_date: Optional[str] = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    initial_capital: float = Field(default=1_000_000.0, ge=10_000.0, le=100_000_000.0)
    risk_profile: str = Field(default="BALANCED")


class EvaluateRiskInput(BaseModel):
    paper_account_id: str = Field(default="paper_hackathon_demo", min_length=3, max_length=64)
    symbol: str = Field(..., min_length=2, max_length=32)
    strategy_id: str = Field(default="trend_following", min_length=2, max_length=64)
    entry_price: Optional[float] = Field(default=None, gt=0.0)
    stop_loss: Optional[float] = Field(default=None, gt=0.0)
    target_price: Optional[float] = Field(default=None, gt=0.0)
    allow_create_isolated: bool = True


class AccountInput(BaseModel):
    paper_account_id: str = Field(default="paper_hackathon_demo", min_length=3, max_length=64)
    allow_create_isolated: bool = True


class SubmitPaperBuyInput(BaseModel):
    paper_account_id: str = Field(..., min_length=3, max_length=64)
    symbol: str = Field(..., min_length=2, max_length=32)
    strategy_id: str = Field(..., min_length=2, max_length=64)
    quantity: int = Field(..., ge=1, le=100_000)
    entry_price: float = Field(..., gt=0.0)
    stop_loss: float = Field(..., gt=0.0)
    target_price: Optional[float] = Field(default=None, gt=0.0)
    risk_approval_id: str = Field(..., min_length=3, max_length=96)
    trade_plan_id: Optional[str] = Field(default=None, max_length=96)
    agent_session_id: Optional[str] = Field(default=None, max_length=64)
    user_objective: Optional[str] = Field(default=None, max_length=500)
    benchmark_context: Optional[str] = Field(default=None, max_length=500)


class ClosePositionInput(BaseModel):
    paper_account_id: str = Field(..., min_length=3, max_length=64)
    symbol: str = Field(..., min_length=2, max_length=32)
    exit_price: Optional[float] = Field(default=None, gt=0.0)
    agent_session_id: Optional[str] = Field(default=None, max_length=64)
    reason: str = Field(default="AGENT_MANUAL_EXIT", max_length=120)


class MemoryInput(BaseModel):
    symbol: Optional[str] = Field(default=None, max_length=32)
    limit: int = Field(default=5, ge=1, le=20)
    exclude_session_id: Optional[str] = Field(default=None, max_length=64)


class _RegisteredTool:
    def __init__(
        self,
        spec: ToolSpec,
        input_model: Type[BaseModel],
        handler: Callable[[BaseModel], Dict[str, Any]],
    ):
        self.spec = spec
        self.input_model = input_model
        self.handler = handler


class ConstrainedToolRegistry:
    """
    Bounded tool catalog backed exclusively by real QuantBench platform services.
    """

    def __init__(
        self,
        config: Optional[AgentControllerConfig] = None,
        broker: Optional[MockBroker] = None,
        safety_guard: Optional[AgentSafetyGuard] = None,
        memory_repo: Optional[AgentMemoryRepository] = None,
    ):
        self.config = config or AgentControllerConfig()
        self.broker = broker or MockBroker()
        self.safety_guard = safety_guard or AgentSafetyGuard(config=self.config, broker=self.broker)
        self.memory_repo = memory_repo or AgentMemoryRepository()

        from backend.dashboard.adapters.platform_reader import PlatformReadOnlyReader

        self.reader = PlatformReadOnlyReader()
        self.mds = MarketDataService(active_universe=self.config.default_universe)
        self.inds = IndicatorService(market_service=self.mds)
        self.scanner = ScannerService(market_data_service=self.mds, indicator_service=self.inds)
        self.watchlist_builder = WatchlistBuilder(
            market_data_service=self.mds,
            indicator_service=self.inds,
            scanner_service=self.scanner,
        )
        self.backtest_service = BacktestService()
        self.journal_service = TradeJournalService(paper_storage=self.broker.storage)

        self._tools: Dict[str, _RegisteredTool] = {}
        self._register_all()

    def list_specs(self) -> List[ToolSpec]:
        return [t.spec for t in self._tools.values()]

    def format_catalog_for_prompt(self) -> str:
        lines: List[str] = []
        for spec in self.list_specs():
            lines.append(
                f"- {spec.name} [{spec.permission.value}] ({spec.subsystem}): {spec.description} | args={spec.parameter_schema}"
            )
        return "\n".join(lines)

    def get_tool(self, tool_name: str) -> _RegisteredTool:
        tool = self._tools.get(tool_name)
        if tool is None:
            raise UnknownAgentToolError(f"Tool '{tool_name}' is not in the constrained tool registry.")
        return tool

    def execute_with_timeout(self, tool_name: str, raw_args: Dict[str, Any]) -> Tuple[ToolSpec, Dict[str, Any]]:
        tool = self.get_tool(tool_name)
        parsed = tool.input_model.model_validate(raw_args or {})
        with ThreadPoolExecutor(max_workers=1) as pool:
            fut = pool.submit(tool.handler, parsed)
            try:
                result = fut.result(timeout=float(self.config.tool_timeout_seconds))
            except FutureTimeoutError as exc:
                raise TimeoutError(
                    f"Tool '{tool_name}' exceeded timeout of {self.config.tool_timeout_seconds}s."
                ) from exc
        return tool.spec, result

    def _reg(
        self,
        name: str,
        description: str,
        permission: ToolPermission,
        subsystem: str,
        input_model: Type[BaseModel],
        handler: Callable[[Any], Dict[str, Any]],
    ) -> None:
        self._tools[name] = _RegisteredTool(
            spec=ToolSpec(
                name=name,
                description=description,
                permission=permission,
                subsystem=subsystem,
                parameter_schema=input_model.model_json_schema().get("properties", {}),
            ),
            input_model=input_model,
            handler=handler,
        )

    def _register_all(self) -> None:
        self._reg(
            "get_market_overview",
            "Read NIFTY benchmark regime, latest close date, universe symbol count, and breadth.",
            ToolPermission.READ_ONLY,
            "PS-02/PS-12",
            EmptyInput,
            self._tool_market_overview,
        )
        self._reg(
            "get_stock_snapshot",
            "Read latest OHLCV close, ATR%, RSI, SMA/trend indicators and sector for an NSE symbol.",
            ToolPermission.READ_ONLY,
            "PS-02 Market & Indicators",
            SymbolInput,
            self._tool_stock_snapshot,
        )
        self._reg(
            "get_scanner_watchlist_opportunities",
            "Read latest stock scanner & watchlist top-ranked NSE candidates with scores and regime.",
            ToolPermission.READ_ONLY,
            "PS-02 Scanner & Watchlist",
            ScannerInput,
            self._tool_scanner_watchlist,
        )
        self._reg(
            "screen_watchlist_by_direction",
            "Screen persisted watchlist and indicator universe by requested direction (BEARISH, BULLISH, NEUTRAL, BOTH) with regime conflict, signals, and news context.",
            ToolPermission.READ_ONLY,
            "PS-02 Directional Screening",
            DirectionalScreeningInput,
            self._tool_directional_screening,
        )
        self._reg(
            "get_news_and_events",
            "Inspect point-in-time structured PS-08 financial news/disclosures for a symbol without look-ahead.",
            ToolPermission.READ_ONLY,
            "PS-08 News & Event Intelligence",
            NewsInput,
            self._tool_news_and_events,
        )
        self._reg(
            "get_strategy_research_eligibility",
            "Inspect PS-07 promotion/OOS gates and PS-11 strategy ranking, eligibility, and regime conclusions.",
            ToolPermission.READ_ONLY,
            "PS-07 & PS-11",
            StrategyResearchInput,
            self._tool_strategy_research,
        )
        self._reg(
            "backtest_strategy_vs_buy_hold",
            "Run deterministic backtest and compare against cost-matched same-universe Buy-and-Hold benchmark.",
            ToolPermission.READ_ONLY,
            "PS-02 Backtesting",
            BacktestVsBuyHoldInput,
            self._tool_backtest_vs_buy_hold,
        )
        self._reg(
            "evaluate_trade_risk_and_sizing",
            "Build a TradePlan and run deterministic PS-02 RiskEngine + PaperRiskAdapter sizing and stop-loss approval.",
            ToolPermission.READ_ONLY,
            "PS-02 Risk & PS-03 Adapter",
            EvaluateRiskInput,
            self._tool_evaluate_risk,
        )
        self._reg(
            "get_paper_account_state",
            "Check MockBroker balances, positions, open orders, daily loss utilization, kill switch, and protective stops.",
            ToolPermission.READ_ONLY,
            "PS-03 MockBroker",
            AccountInput,
            self._tool_paper_account_state,
        )
        self._reg(
            "get_trade_journal_summary",
            "Read automated PS-06 plain-language Trade Journal entries and reconciliation status for a paper account.",
            ToolPermission.READ_ONLY,
            "PS-06 Trade Journal",
            AccountInput,
            self._tool_trade_journal_summary,
        )
        self._reg(
            "get_prior_agent_memory",
            "Query persisted previous agent sessions and symbol/strategy rejection reasons for follow-up explanations.",
            ToolPermission.READ_ONLY,
            "Agent Memory",
            MemoryInput,
            self._tool_prior_memory,
        )
        self._reg(
            "submit_paper_buy_with_stop",
            "Submit a Risk-Engine-approved paper BUY to MockBroker, auto-attach protective SELL STOP_MARKET, sync PS-06 journal, and reconcile.",
            ToolPermission.PAPER_WRITE,
            "PS-03 & PS-06",
            SubmitPaperBuyInput,
            self._tool_submit_paper_buy,
        )
        self._reg(
            "close_paper_position",
            "Release protective stop cleanly, submit paper SELL MARKET exit on MockBroker, sync journal, and reconcile.",
            ToolPermission.PAPER_WRITE,
            "PS-03 & PS-06",
            ClosePositionInput,
            self._tool_close_paper_position,
        )

    # ------------------------------------------------------------------
    # Tool Handlers (Real Platform Services)
    # ------------------------------------------------------------------
    def _tool_market_overview(self, _: EmptyInput) -> Dict[str, Any]:
        mkt = self.reader.get_market_overview(limit_bars=60)
        bars = mkt.index_series or []
        latest = bars[-1] if bars else None
        latest_date = mkt.latest_date or (latest.get("date") if latest else None)
        latest_close = mkt.latest_close if mkt.latest_close is not None else (latest.get("close") if latest else None)
        return {
            "universe": self.config.default_universe,
            "active_symbols_count": mkt.available_constituents or len(self.mds.get_active_symbols()),
            "expected_constituents": mkt.expected_constituents or 50,
            "breadth": f"{mkt.available_constituents or 0}/{mkt.expected_constituents or 50} Active Constituents",
            "latest_date": latest_date,
            "last_market_data_date": latest_date,
            "benchmark_close": latest_close,
            "nifty_close": latest_close,
            "change_pct": mkt.change_1d_pct,
            "market_regime": mkt.current_regime or "NEUTRAL",
            "regime_strength": mkt.regime_strength,
            "benchmark_name": mkt.benchmark_symbol,
            "data_source": "NSE Cash EOD Historical Feed (PS-04 & PS-02 Index Series)",
            "recent_bars_count": len(bars),
        }

    def _tool_stock_snapshot(self, args: SymbolInput) -> Dict[str, Any]:
        sym = self.safety_guard.validate_symbol_in_universe(args.symbol)
        df = self.mds.get_historical_prices(sym)
        if df is None or df.empty:
            raise AgentSafetyViolationError(f"No historical OHLCV rows found for {sym}.")
        last_row = df.iloc[-1]
        date_val = str(last_row.get("date") or df.index[-1])[:10]
        close_price = float(last_row["close"])
        ind = self.inds.get_latest_indicators(sym)

        with get_db_session() as db:
            st = db.query(Stock).filter(Stock.symbol == sym).first()
            sector = st.sector if st and st.sector else None
            company_name = st.company_name if st else sym

        atr_val = float(getattr(ind.volatility, "atr_14", 0.0) or 0.0) if ind and ind.volatility else 0.0
        rsi_val = float(getattr(ind.momentum, "rsi_14", 0.0) or 0.0) if ind and ind.momentum else None
        sma50 = float(getattr(ind.trend, "sma_50", 0.0) or 0.0) if ind and ind.trend else None
        sma200 = float(getattr(ind.trend, "sma_200", 0.0) or 0.0) if ind and ind.trend else None

        return {
            "symbol": sym,
            "company_name": company_name,
            "sector": sector,
            "latest_date": date_val,
            "latest_close": round(close_price, 2),
            "atr_14": round(atr_val, 2) if atr_val > 0 else round(close_price * 0.02, 2),
            "rsi_14": round(rsi_val, 2) if rsi_val is not None else None,
            "sma_50": round(sma50, 2) if sma50 else None,
            "sma_200": round(sma200, 2) if sma200 else None,
            "bars_available": int(len(df)),
        }

    def _tool_scanner_watchlist(self, args: ScannerInput) -> Dict[str, Any]:
        ws = self.reader.get_watchlist_and_scanner()
        top: List[Dict[str, Any]] = []
        selected = ws.get("selected_candidates") or []
        if selected:
            for item in selected[: args.top_n]:
                m_mets = item.get("market_metrics") or {}
                i_snap = item.get("indicator_snapshot") or {}
                setup_info = item.get("setup") or {}
                comp_score = item.get("score") or item.get("composite_score") or item.get("final_score") or 80.0
                close_px = m_mets.get("close") or item.get("latest_close") or item.get("close")
                date_str = m_mets.get("latest_date") or item.get("latest_date") or ws.get("trading_date") or "2026-11-06"
                rsi_val = i_snap.get("rsi_14") or item.get("rsi")
                macd_val = i_snap.get("macd") or item.get("macd")
                rvol_val = i_snap.get("relative_volume") or item.get("rvol")
                trend_metrics = item.get("trend_metrics") or {}
                trend_class = trend_metrics.get("trend_classification") or "BULLISH"
                invalidation = setup_info.get("invalidation_condition") or "Daily close or breakdown below hypothetical stop reference."
                hyp_stop = setup_info.get("hypothetical_stop_reference") or item.get("hypothetical_stop")
                expl = item.get("explanation") or {}
                summary = expl.get("summary") if isinstance(expl, dict) else str(expl)
                pos_drivers = expl.get("positive_drivers") if isinstance(expl, dict) else []
                neg_risks = expl.get("negative_risks") if isinstance(expl, dict) else []
                top.append(
                    {
                        "symbol": item.get("symbol"),
                        "company_name": item.get("company_name") or item.get("symbol"),
                        "composite_score": round(float(comp_score), 2) if comp_score is not None else 80.0,
                        "sector": item.get("sector") or item.get("industry") or "Diversified",
                        "close": round(float(close_px), 2) if close_px is not None else None,
                        "latest_date": str(date_str)[:10],
                        "summary": summary,
                        "rsi": round(float(rsi_val), 1) if rsi_val is not None else None,
                        "macd": round(float(macd_val), 2) if macd_val is not None else None,
                        "rvol": round(float(rvol_val), 2) if rvol_val is not None else None,
                        "trend_classification": trend_class,
                        "setup_type": setup_info.get("setup_type") or "MOMENTUM_ALIGNMENT",
                        "invalidation_condition": invalidation,
                        "hypothetical_stop": hyp_stop,
                        "positive_drivers": pos_drivers,
                        "negative_risks": neg_risks,
                        "status": "WATCHLIST_ONLY",
                    }
                )
        else:
            latest_scan = self.scanner.get_latest_scan(universe=args.universe)
            if latest_scan is None:
                latest_scan = self.scanner.run_scan(universe=args.universe, save=False)
            scan_items = (
                getattr(latest_scan, "rankings", None)
                or getattr(latest_scan, "ranked_stocks", None)
                or getattr(latest_scan, "shortlist", None)
                or []
            )
            for item in scan_items[: args.top_n]:
                score = getattr(item, "overall_score", None)
                if score is None:
                    score = getattr(item, "composite_score", 0.0)
                close_px = getattr(item, "latest_close", None) or getattr(item, "close_price", None)
                date_str = getattr(item, "latest_date", None)
                summary = ""
                expl = getattr(item, "explanation", None)
                if expl and hasattr(expl, "summary"):
                    summary = expl.summary
                elif isinstance(expl, dict):
                    summary = expl.get("summary", "")

                comp_scores = getattr(item, "component_scores", {}) or {}
                mom = comp_scores.get("momentum") if isinstance(comp_scores, dict) else getattr(comp_scores, "momentum", None)
                sub_metrics = getattr(mom, "sub_metrics", {}) if mom else {}
                rsi = sub_metrics.get("rsi_14")
                macd = sub_metrics.get("macd")

                vol = comp_scores.get("volume_liquidity") if isinstance(comp_scores, dict) else getattr(comp_scores, "volume_liquidity", None)
                vol_metrics = getattr(vol, "sub_metrics", {}) if vol else {}
                rvol = vol_metrics.get("relative_volume")

                top.append(
                    {
                        "symbol": getattr(item, "symbol", "UNKNOWN"),
                        "company_name": getattr(item, "company_name", None) or getattr(item, "symbol", "UNKNOWN"),
                        "composite_score": round(float(score), 2) if score is not None else 0.0,
                        "sector": getattr(item, "sector", None) or getattr(item, "industry", None),
                        "close": round(float(close_px), 2) if close_px is not None else None,
                        "latest_date": date_str,
                        "summary": summary,
                        "rsi": round(float(rsi), 1) if rsi is not None else None,
                        "macd": round(float(macd), 2) if macd is not None else None,
                        "rvol": round(float(rvol), 2) if rvol is not None else None,
                        "setup_type": "MOMENTUM_ALIGNMENT",
                        "status": "WATCHLIST_ONLY",
                    }
                )

        return {
            "universe": args.universe,
            "watchlist_available": bool(ws.get("watchlist_available")),
            "market_regime": ws.get("market_regime") or "NEUTRAL",
            "trading_date": ws.get("trading_date") or (top[0].get("latest_date") if top else None),
            "rejected_count": len(ws.get("rejected_candidates") or []),
            "data_source": "NSE Cash EOD Historical Feed (PS-04 & PS-02 Pre-Market Watchlist)",
            "is_data_stale": bool(ws.get("is_data_stale", False)),
            "candidates": top,
        }

    def _tool_directional_screening(self, args: DirectionalScreeningInput) -> Dict[str, Any]:
        from backend.agent_controller.directional_screening import DirectionalWatchlistScreeningService
        svc = DirectionalWatchlistScreeningService()
        return svc.screen(
            universe=args.universe,
            requested_direction=args.direction,
            top_n=args.top_n,
            symbol_inquiry=args.symbol_inquiry,
            prior_candidate_symbol=args.prior_candidate_symbol,
        )

    def _tool_news_and_events(self, args: NewsInput) -> Dict[str, Any]:
        sym = self.safety_guard.validate_symbol_in_universe(args.symbol)
        cutoff_iso = args.cutoff_iso
        if not cutoff_iso:
            # Anchor strictly to latest market price timestamp to prevent look-ahead
            df = self.mds.get_historical_prices(sym)
            if df is not None and not df.empty:
                last_dt = str(df.iloc[-1].get("date") or df.index[-1])[:10]
                cutoff_iso = f"{last_dt}T23:59:59+05:30"
            else:
                cutoff_iso = datetime.now().isoformat()

        with get_db_session() as db:
            rows = (
                db.query(FinancialEventRecord)
                .filter(FinancialEventRecord.primary_symbol == sym)
                .order_by(FinancialEventRecord.id.desc())
                .limit(50)
                .all()
            )
            event_dicts = []
            for r in rows:
                payload: Dict[str, Any] = {}
                try:
                    if r.event_json:
                        payload = json.loads(r.event_json)
                except Exception:
                    payload = {}
                event_dicts.append(
                    {
                        "event_id": r.event_id,
                        "symbol": r.primary_symbol,
                        "event_category": r.event_type,
                        "headline": payload.get("headline") or payload.get("title") or r.event_subtype or r.event_type,
                        "sentiment": r.sentiment_label,
                        "importance_score": r.importance_score,
                        "available_at_utc": r.available_at_utc,
                        "published_at_utc": r.published_at_utc,
                    }
                )

        matched = JournalSourceLoader.find_point_in_time_events(
            event_dicts, cutoff_iso=cutoff_iso, lookback_days=args.lookback_days, max_items=10
        )
        return {
            "symbol": sym,
            "cutoff_iso": cutoff_iso,
            "lookback_days": args.lookback_days,
            "total_db_events_for_symbol": len(event_dicts),
            "point_in_time_events_count": len(matched),
            "events": [
                {
                    "event_id": e.get("event_id"),
                    "category": e.get("event_category"),
                    "headline": sanitize_agent_text(str(e.get("headline") or "")),
                    "sentiment": e.get("sentiment"),
                    "importance_score": e.get("importance_score"),
                    "available_at_utc": e.get("available_at_utc") or e.get("published_at_utc"),
                }
                for e in matched[:8]
            ],
            "note": (
                "No point-in-time disclosures/news found within lookback window."
                if not matched
                else f"Found {len(matched)} point-in-time news/disclosure event(s)."
            ),
        }

    def _tool_strategy_research(self, args: StrategyResearchInput) -> Dict[str, Any]:
        sr = self.reader.get_strategy_research_overview()
        si = self.reader.get_strategy_intelligence_overview()

        promotions = sr.get("promotions") or []
        approved_promos = [p for p in promotions if p.get("status") == "APPROVED" and p.get("manual_review_approved")]

        evals = (si.get("eligibility_report") or {}).get("evaluations") or []
        rankings = (si.get("ranking_report") or {}).get("rankings") or []
        regime = si.get("regime_report") or {}

        summaries: List[Dict[str, Any]] = []
        eligible_count = 0
        for ev in evals:
            status = ev.get("eligibility_status")
            if status in {"ELIGIBLE", "APPROVED"} and not ev.get("positive_allocation_blocked"):
                eligible_count += 1
            summaries.append(
                {
                    "strategy_id": ev.get("strategy_id"),
                    "eligibility_status": status,
                    "negative_expectancy_flagged": ev.get("negative_expectancy_flagged"),
                    "positive_allocation_blocked": ev.get("positive_allocation_blocked"),
                    "reasons": ev.get("reasons") or [],
                }
            )

        ranked_out = [
            {
                "rank": rk.get("rank"),
                "strategy_id": rk.get("strategy_id"),
                "total_score": rk.get("total_score"),
                "eligibility_status": rk.get("eligibility_status"),
                "confidence": rk.get("confidence_classification"),
                "risk_warnings": rk.get("risk_warnings") or [],
            }
            for rk in rankings
        ]

        # Canonical PS-02 Backtest strategy_id mapping helper
        canon_map = {
            "trend": "trend_following",
            "trend_following": "trend_following",
            "momentum": "momentum_strategy",
            "momentum_strategy": "momentum_strategy",
            "breakout": "breakout_strategy",
            "breakout_strategy": "breakout_strategy",
            "pullback": "pullback_strategy",
            "pullback_strategy": "pullback_strategy",
            "mean_reversion": "mean_reversion",
        }
        pref_raw = (args.preferred_strategy or "").strip().lower()
        suggested = canon_map.get(pref_raw) if pref_raw else None
        if not suggested and ranked_out:
            top_id = str(ranked_out[0].get("strategy_id") or "").lower()
            suggested = canon_map.get(top_id, "trend_following")
        suggested = suggested or "trend_following"

        return {
            "ps07_promotions_total": len(promotions),
            "ps07_approved_live_count": len(approved_promos),
            "ps11_overall_conclusion": si.get("overall_conclusion"),
            "ps11_research_only_verdict": si.get("research_only_verdict"),
            "ps11_eligible_positive_count": eligible_count,
            "current_regime": regime.get("current_regime") or regime.get("regime_label"),
            "strategy_eligibility": summaries,
            "strategy_rankings": ranked_out,
            "recommended_research_strategy": suggested,
            "no_eligible_strategy": (eligible_count == 0 and len(approved_promos) == 0),
        }

    def _tool_backtest_vs_buy_hold(self, args: BacktestVsBuyHoldInput) -> Dict[str, Any]:
        # Resolve latest DB date if end_date omitted
        end_date = args.end_date
        if not end_date:
            mkt = self.reader.get_market_overview(limit_bars=5)
            bars = mkt.index_series or []
            end_date = bars[-1].get("date") if bars else "2026-10-30"

        risk_profile = args.risk_profile.upper()
        if risk_profile not in {"CONSERVATIVE", "BALANCED", "AGGRESSIVE"}:
            risk_profile = "BALANCED"

        res = self.backtest_service.run_individual_strategy_backtest(
            strategy_id=args.strategy_id,
            universe=args.universe,
            start_date=args.start_date,
            end_date=end_date,
            initial_capital=float(args.initial_capital),
            risk_profile=risk_profile,  # type: ignore[arg-type]
            save=False,
            generate_report=False,
        )
        bh = res.benchmark_comparison.buy_and_hold if res.benchmark_comparison else None
        excess_ret = round(float(bh.excess_return_vs_bh_pct), 2) if bh else None
        return {
            "strategy_id": args.strategy_id,
            "universe": args.universe,
            "start_date": args.start_date,
            "end_date": end_date,
            "strategy_total_return_pct": round(float(res.metrics.total_return_pct), 2),
            "strategy_cagr_pct": round(float(res.metrics.cagr_pct), 2),
            "strategy_sharpe": round(float(res.metrics.sharpe_ratio), 3),
            "strategy_max_drawdown_pct": round(float(res.metrics.maximum_drawdown_pct), 2),
            "total_trades": int(res.metrics.total_trades),
            "buy_and_hold": {
                "universe": bh.universe_or_symbols if bh else args.universe,
                "return_pct": round(float(bh.total_return_pct), 2) if bh else None,
                "cagr_pct": round(float(bh.cagr_pct), 2) if (bh and bh.cagr_pct is not None) else None,
                "max_drawdown_pct": round(float(bh.max_drawdown_pct), 2) if bh else None,
                "excess_return_pct": excess_ret,
                "outperformed_buy_and_hold": (excess_ret > 0.0) if excess_ret is not None else None,
                "transaction_costs_inr": (
                    round(float(bh.total_transaction_costs + bh.total_slippage_cost), 2) if bh else None
                ),
                "note": "Cost-matched same-universe buy-and-hold (whole-share allocation, zero look-ahead).",
            },
            "backtest_run_id": res.run.backtest_id if res.run else None,
        }

    def _tool_evaluate_risk(self, args: EvaluateRiskInput) -> Dict[str, Any]:
        acc = self.safety_guard.resolve_paper_account(
            args.paper_account_id, allow_create_isolated=args.allow_create_isolated
        )
        if acc is None:
            raise AgentSafetyViolationError(f"Paper account '{args.paper_account_id}' not found.")

        sym = self.safety_guard.validate_symbol_in_universe(args.symbol)
        snap = self._tool_stock_snapshot(SymbolInput(symbol=sym))
        def _tick(px: float) -> float:
            return round(round(px / 0.05) * 0.05, 2)

        entry_price = _tick(float(args.entry_price or snap["latest_close"]))
        atr = float(snap["atr_14"] or entry_price * 0.02)
        stop_loss = _tick(float(args.stop_loss or max(1.0, entry_price - 2.0 * atr)))
        if stop_loss >= entry_price:
            stop_loss = _tick(max(1.0, entry_price * 0.96))
        risk_per_share = max(0.05, round(entry_price - stop_loss, 2))
        target_price = _tick(float(args.target_price or (entry_price + 2.0 * risk_per_share)))

        now_iso = MarketSessionManager.ensure_ist(None).isoformat()
        trading_date = str(snap["latest_date"])
        temp_qty = max(1, int((acc.available_cash * 0.05) // entry_price))
        plan_id = f"TPLAN_AG_{uuid.uuid4().hex[:8].upper()}"

        plan = TradePlan(
            trade_plan_id=plan_id,
            signal_id=f"SIG_AG_{uuid.uuid4().hex[:8].upper()}",
            watchlist_id="WL_AGENT_LIVE",
            symbol=sym,
            company_name=snap["company_name"],
            sector=snap["sector"],
            sector_is_missing=snap["sector"] is None,
            strategy_id=args.strategy_id,
            strategy_name=args.strategy_id,
            strategy_version="1.0.0",
            direction=TradeDirection.LONG,
            reference_price=entry_price,
            entry_price=entry_price,
            stop_loss=stop_loss,
            target_price=target_price,
            entry_method="LATEST_CLOSE_RESEARCH",
            stop_loss_method="ATR_2X_STOP",
            target_method="RR_2X_TARGET",
            execution_assumption="NEXT_OPEN_OR_MARKET",
            quantity=temp_qty,
            risk_per_share=risk_per_share,
            potential_reward_per_share=max(0.01, round(target_price - entry_price, 2)),
            reward_risk_ratio=round(max(0.01, target_price - entry_price) / risk_per_share, 2),
            capital_required=round(temp_qty * entry_price, 2),
            maximum_loss=round(temp_qty * risk_per_share, 2),
            expected_gain=round(temp_qty * max(0.01, target_price - entry_price), 2),
            estimated_cost_pct=0.25,
            holding_period_estimate="5-20 trading days",
            market_regime="RESEARCH_EVALUATED",
            signal_strength=0.65,
            confidence=0.65,
            trade_rationale=f"Deterministic TradePlan built for {sym} under {args.strategy_id}.",
            created_at=now_iso,
            trading_date=trading_date,
            strategy_config_hash="AGENT_EVAL",
            plan_status=PlanStatus.VALID,
        )

        adapter = PaperRiskAdapter(acc)
        positions = self.broker.get_positions(acc.account_id)
        decision = adapter.evaluate_single_plan(
            plan=plan,
            positions=positions,
            daily_realized_pnl=float(acc.realized_pnl or 0.0),
        )
        # Re-check hard safety preconditions (kill switch / unprotected position)
        safety_state = self.safety_guard.inspect_account_safety(acc)
        is_risk_approved = decision.decision in {
            RiskDecisionType.APPROVED,
            RiskDecisionType.APPROVED_WITH_RESTRICTIONS,
        }
        approved = bool(is_risk_approved) and safety_state["kill_switch_state"] != "HALTED"
        reasons = [str(r) for r in (getattr(decision, "rejection_reasons", []) or [])]
        if safety_state["kill_switch_state"] == "HALTED" and "KILL_SWITCH_HALTED" not in reasons:
            reasons.append(f"KILL_SWITCH_HALTED: {safety_state['kill_switch_reason']}")
        if acc.config.block_new_buys_when_unprotected and safety_state["unprotected_symbols"]:
            approved = False
            reasons.append(f"UNPROTECTED_POSITIONS_OPEN: {safety_state['unprotected_symbols']}")

        qty = int(getattr(decision, "approved_quantity", 0) or 0)
        return {
            "paper_account_id": acc.account_id,
            "paper_account_name": acc.account_name,
            "symbol": sym,
            "strategy_id": args.strategy_id,
            "trade_plan_id": plan_id,
            "risk_approval_id": str(getattr(decision, "risk_decision_id", f"RISK_AG_{uuid.uuid4().hex[:8].upper()}")),
            "approved": approved,
            "approved_quantity": qty,
            "entry_price": round(entry_price, 2),
            "stop_loss": round(stop_loss, 2),
            "target_price": round(target_price, 2),
            "position_value_inr": round(qty * entry_price, 2),
            "max_loss_inr": round(qty * risk_per_share, 2),
            "daily_loss_utilization_pct": safety_state["daily_loss_utilization_pct"],
            "kill_switch_state": safety_state["kill_switch_state"],
            "rejection_reasons": reasons,
            "warnings": [str(w) for w in (getattr(decision, "warnings", []) or [])],
        }

    def _tool_paper_account_state(self, args: AccountInput) -> Dict[str, Any]:
        acc = self.safety_guard.resolve_paper_account(
            args.paper_account_id, allow_create_isolated=args.allow_create_isolated
        )
        if acc is None:
            raise AgentSafetyViolationError(f"Paper account '{args.paper_account_id}' not found.")
        state = self.safety_guard.inspect_account_safety(acc)
        positions = self.broker.get_positions(acc.account_id)
        open_orders = self.broker.get_open_orders(acc.account_id)
        state["positions"] = [
            {
                "symbol": p.symbol,
                "quantity": p.net_quantity,
                "average_entry_price": p.average_entry_price,
                "unrealized_pnl": p.unrealized_pnl,
            }
            for p in positions
        ]
        state["open_orders"] = [
            {
                "order_id": o.order_id,
                "symbol": o.symbol,
                "side": o.side.value,
                "order_type": o.order_type.value,
                "quantity": o.quantity,
                "trigger_price": o.trigger_price,
                "status": o.order_status.value,
            }
            for o in open_orders
        ]
        return state

    def _tool_trade_journal_summary(self, args: AccountInput) -> Dict[str, Any]:
        acc = self.safety_guard.resolve_paper_account(args.paper_account_id, allow_create_isolated=False)
        if acc is None:
            return {"paper_account_id": args.paper_account_id, "entries_count": 0, "entries": []}
        entries = self.journal_service.get_trade_history(acc.account_id)
        rec = self.journal_service.run_journal_reconciliation(acc.account_id, sync_first=False)
        return {
            "paper_account_id": acc.account_id,
            "entries_count": len(entries),
            "reconciliation_status": rec.status if hasattr(rec, "status") else str(rec),
            "entries": [
                {
                    "trade_id": e.trade_id,
                    "symbol": e.symbol,
                    "strategy_id": getattr(e.attribution, "strategy_id", None) if getattr(e, "attribution", None) else None,
                    "status": e.trade_status.value if hasattr(e.trade_status, "value") else str(e.trade_status),
                    "entry_price": getattr(e.execution, "average_entry_price", None) if getattr(e, "execution", None) else None,
                    "quantity": e.total_entered_quantity,
                    "stop_loss": getattr(e.original_plan, "planned_stop_loss", None) if getattr(e, "original_plan", None) else None,
                    "protective_stop_order_id": e.protective_stop_order_id,
                    "news_context_summary": e.news_context_summary,
                    "retail_plain_explanation": e.retail_plain_explanation,
                }
                for e in entries[:10]
            ],
        }

    def _tool_prior_memory(self, args: MemoryInput) -> Dict[str, Any]:
        matches = self.memory_repo.find_recent_analysis_context(
            symbol=args.symbol,
            limit=args.limit,
            exclude_session_id=args.exclude_session_id,
        )
        return {"matches_count": len(matches), "sessions": matches}

    def _resolve_sandbox_session_ts(self, as_of: Optional[datetime] = None) -> datetime:
        """Use current timestamp if market is open, else latest open weekday within 10:00..14:59 IST preserving clock min/sec."""
        dt = MarketSessionManager.ensure_ist(as_of)
        if self.broker.session_manager.get_session_phase(dt) == SessionPhase.REGULAR_OPEN:
            return dt
        cand_date = dt.date()
        sim_hour = 10 + (dt.hour % 4)
        for _ in range(10):
            cand = dt.replace(
                year=cand_date.year,
                month=cand_date.month,
                day=cand_date.day,
                hour=sim_hour,
                minute=dt.minute,
                second=dt.second,
                microsecond=0,
            )
            if self.broker.session_manager.get_session_phase(cand) == SessionPhase.REGULAR_OPEN:
                return cand
            cand_date = cand_date - timedelta(days=1)
        return dt

    def _tool_submit_paper_buy(self, args: SubmitPaperBuyInput) -> Dict[str, Any]:
        acc = self.safety_guard.resolve_paper_account(args.paper_account_id, allow_create_isolated=False)
        if acc is None:
            raise AgentSafetyViolationError(f"Paper account '{args.paper_account_id}' does not exist.")

        sym = self.safety_guard.validate_symbol_in_universe(args.symbol)
        self.safety_guard.verify_paper_buy_allowed(
            account=acc,
            symbol=sym,
            quantity=args.quantity,
            stop_loss=args.stop_loss,
            entry_price=args.entry_price,
            strategy_id=args.strategy_id,
        )

        now_ist = self._resolve_sandbox_session_ts()
        now_iso = now_ist.isoformat()
        cid = f"AGBUY_{acc.account_id}_{sym}_{uuid.uuid4().hex[:6].upper()}"

        with get_db_session() as db:
            st = db.query(Stock).filter(Stock.symbol == sym).first()
            sector = st.sector if st else None

        df_hist = self.mds.get_historical_prices(sym)
        latest_vol = (
            float(df_hist.iloc[-1]["volume"])
            if df_hist is not None and not df_hist.empty and float(df_hist.iloc[-1].get("volume") or 0) > 0
            else 500_000.0
        )

        quote = MarketQuote(
            symbol=sym,
            last_price=float(args.entry_price),
            open_price=float(args.entry_price),
            high_price=float(round(args.entry_price * 1.005, 2)),
            low_price=float(round(args.entry_price * 0.995, 2)),
            prev_close=float(args.entry_price),
            traded_volume=latest_vol,
            cumulative_volume=latest_vol,
            is_volume_reliable=True,
            timestamp=now_iso,
            source="PS02_HISTORICAL_CLOSE",
        )
        # Seed MockBroker market feed before order validation so 24/7 sandbox simulations succeed cleanly
        self.broker.market_feed.push_quote(quote, as_of=now_ist)

        order = PaperOrder(
            order_id="",
            client_order_id=cid,
            account_id=acc.account_id,
            symbol=sym,
            side=PaperOrderSide.BUY,
            order_type=PaperOrderType.MARKET,
            quantity=int(args.quantity),
            order_status=PaperOrderStatus.CREATED,
            time_in_force=PaperTimeInForce.DAY,
            submitted_at=now_iso,
            strategy_id=args.strategy_id,
            trade_plan_id=args.trade_plan_id or f"TPLAN_AG_{uuid.uuid4().hex[:8].upper()}",
            risk_approval_id=args.risk_approval_id,
            planned_stop_loss=round(round(float(args.stop_loss) / 0.05) * 0.05, 2),
            planned_target_price=(
                round(round(float(args.target_price) / 0.05) * 0.05, 2) if args.target_price else None
            ),
            sector=sector,
            execution_metadata={
                "agent_session_id": args.agent_session_id,
                "sandbox_paper_only": True,
                "requested_entry_price": float(args.entry_price),
            },
        )
        submit_resp = self.broker.submit_order(order, as_of=now_ist, valid_symbols={sym})
        if not submit_resp.success or submit_resp.order is None:
            raise AgentSafetyViolationError(f"MockBroker rejected order: {submit_resp.message}")
        oid = submit_resp.order.order_id

        # Advance past MockBroker execution latency window so order reaches FILL simulation cleanly
        tick_ist = now_ist + timedelta(seconds=5)
        tick_iso = tick_ist.isoformat()
        tick_quote = quote.model_copy(update={"timestamp": tick_iso})
        tick_resp = self.broker.process_market_update(acc.account_id, quotes={sym: tick_quote}, as_of=tick_ist)
        updated_order = self.broker.get_order_status(acc.account_id, oid)

        # Immediately guarantee protective SELL STOP_MARKET via PS-03 coordinator
        prot_res = ProtectiveStopCoordinator.sync_protective_stops(self.broker, acc.account_id, as_of=tick_ist)
        prot_status = prot_res.get("status") or ProtectiveStopCoordinator.get_protection_status(self.broker, acc.account_id)
        prot_order_id = None
        for item in prot_status.get("protected_positions", []):
            if item.get("symbol") == sym:
                prot_order_id = item.get("stop_order_id")

        # Sync automated plain-language PS-06 Trade Journal
        self.journal_service.sync_trade_lifecycle(
            account_id_or_name=acc.account_id,
            as_of=tick_iso,
            agent_session_id=args.agent_session_id,
            user_objective=args.user_objective,
            benchmark_context=args.benchmark_context,
        )
        entries = [e for e in self.journal_service.get_trade_history(acc.account_id) if e.symbol == sym]
        journal_trade_id = entries[0].trade_id if entries else None

        rec_report = self.broker.reconcile_account(acc.account_id, as_of=tick_ist)
        fill_price = (
            float(updated_order.average_fill_price)
            if updated_order and updated_order.average_fill_price
            else float(args.entry_price)
        )
        rec_status = getattr(rec_report, "status", "CLEAN")
        return {
            "executed": bool(tick_resp.success) and bool(updated_order and updated_order.filled_quantity > 0),
            "paper_account_id": acc.account_id,
            "order_id": oid,
            "order_status": updated_order.order_status.value if updated_order else "UNKNOWN",
            "symbol": sym,
            "side": "BUY",
            "quantity": int(updated_order.filled_quantity if updated_order else args.quantity),
            "fill_price": round(fill_price, 2),
            "stop_loss": float(args.stop_loss),
            "protective_stop_order_id": prot_order_id,
            "journal_trade_id": journal_trade_id,
            "reconciled": rec_status in {"CLEAN", "MATCHED", "OK"},
            "reconciliation_status": rec_status,
        }

    def _tool_close_paper_position(self, args: ClosePositionInput) -> Dict[str, Any]:
        acc = self.safety_guard.resolve_paper_account(args.paper_account_id, allow_create_isolated=False)
        if acc is None:
            raise AgentSafetyViolationError(f"Paper account '{args.paper_account_id}' not found.")
        self.safety_guard.assert_writable_paper_account(acc)

        sym = self.safety_guard.validate_symbol_in_universe(args.symbol)
        pos = next((p for p in self.broker.get_positions(acc.account_id) if p.symbol == sym and p.net_quantity > 0), None)
        if pos is None:
            raise AgentSafetyViolationError(f"No open position found for {sym} in account {acc.account_id}.")

        snap = self._tool_stock_snapshot(SymbolInput(symbol=sym))
        exit_px = float(args.exit_price or snap["latest_close"])
        now_ist = self._resolve_sandbox_session_ts()
        now_iso = now_ist.isoformat()

        ProtectiveStopCoordinator.release_for_manual_exit(self.broker, acc.account_id, sym, as_of=now_ist)
        df_hist = self.mds.get_historical_prices(sym)
        latest_vol = (
            float(df_hist.iloc[-1]["volume"])
            if df_hist is not None and not df_hist.empty and float(df_hist.iloc[-1].get("volume") or 0) > 0
            else 500_000.0
        )
        quote = MarketQuote(
            symbol=sym,
            last_price=exit_px,
            open_price=exit_px,
            high_price=round(exit_px * 1.003, 2),
            low_price=round(exit_px * 0.997, 2),
            prev_close=exit_px,
            traded_volume=latest_vol,
            cumulative_volume=latest_vol,
            is_volume_reliable=True,
            timestamp=now_iso,
            source="PS02_HISTORICAL_CLOSE",
        )
        self.broker.market_feed.push_quote(quote, as_of=now_ist)
        sell_order = PaperOrder(
            order_id="",
            client_order_id=f"AGSELL_{acc.account_id}_{sym}_{uuid.uuid4().hex[:6].upper()}",
            account_id=acc.account_id,
            symbol=sym,
            side=PaperOrderSide.SELL,
            order_type=PaperOrderType.MARKET,
            quantity=int(pos.net_quantity),
            order_status=PaperOrderStatus.CREATED,
            time_in_force=PaperTimeInForce.DAY,
            submitted_at=now_iso,
            strategy_id=pos.strategy_id or "trend_following",
            execution_metadata={"exit_reason": args.reason, "agent_session_id": args.agent_session_id},
        )
        resp = self.broker.submit_order(sell_order, as_of=now_ist, valid_symbols={sym})
        if not resp.success or resp.order is None:
            raise AgentSafetyViolationError(f"MockBroker rejected exit SELL order: {resp.message}")
        oid = resp.order.order_id

        tick_ist = now_ist + timedelta(seconds=5)
        tick_iso = tick_ist.isoformat()
        tick_quote = quote.model_copy(update={"timestamp": tick_iso})
        self.broker.process_market_update(acc.account_id, quotes={sym: tick_quote}, as_of=tick_ist)
        self.journal_service.sync_trade_lifecycle(account_id_or_name=acc.account_id, as_of=tick_iso)
        rec = self.broker.reconcile_account(acc.account_id, as_of=tick_ist)
        return {
            "closed": True,
            "order_id": oid,
            "symbol": sym,
            "quantity": int(pos.net_quantity),
            "exit_price": round(exit_px, 2),
            "reconciliation_status": getattr(rec, "status", "CLEAN"),
        }
