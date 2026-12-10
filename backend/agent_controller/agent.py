"""
Autonomous Quantitative Research & Paper Trading Agent Orchestrator.

Connects Gemini planning (with automatic `DETERMINISTIC_FALLBACK`), constrained
PS-02..PS-12 tool execution, hard deterministic Risk & Kill-Switch safety guards,
MockBroker paper execution + protective stops, automated PS-06 plain-language
journaling, and persistent SQLite research memory.
"""

from datetime import datetime, timezone
import logging
from typing import Any, Dict, List, Optional
import uuid

from backend.agent_controller.config import AgentControllerConfig, sanitize_agent_text
from backend.agent_controller.decision_engine import AgentDecisionEngine
from backend.agent_controller.exceptions import ToolExecutionLimitError
from backend.agent_controller.gemini_client import GeminiClient
from backend.agent_controller.memory import AgentMemoryRepository
from backend.agent_controller.planner import (
    AgentPlanner,
    classify_user_intent,
    extract_requested_direction,
    extract_symbol_hint,
)
from backend.agent_controller.safety import AgentSafetyGuard
from backend.agent_controller.schemas import (
    AgentDecision,
    AgentRunRequest,
    AgentRunResult,
    AgentTimelineEvent,
    ExecutionModeEnum,
    GeminiStatusEnum,
    ToolCallRecord,
)
from backend.agent_controller.tool_executor import ToolExecutor
from backend.agent_controller.tool_registry import ConstrainedToolRegistry

logger = logging.getLogger("backend.agent_controller.agent")
from backend.paper_trading.broker.mock_broker import MockBroker
from backend.utils.logger import get_logger

logger = get_logger("autonomous_quant_agent")


def _finalize_plan_steps(plan: Any, final_action: str, blocking_reason: Optional[str] = None) -> None:
    """Mark every PENDING or RUNNING plan step as SKIPPED (or BLOCKED when
    ``blocking_reason`` is supplied).  This prevents sessions from being
    recorded as COMPLETED while steps silently remain PENDING.

    Mutates ``plan.steps`` in-place so the caller only needs to persist the
    plan afterwards.
    """
    terminal_statuses = {"COMPLETED", "FAILED", "SKIPPED", "BLOCKED"}
    skipped_titles = []
    for step in plan.steps:
        if step.status not in terminal_statuses:
            if blocking_reason:
                step.status = "BLOCKED"
            else:
                step.status = "SKIPPED"
            skipped_titles.append(step.title)
    if skipped_titles:
        reason_note = (
            f"Finalized early ({final_action}): steps marked SKIPPED — {', '.join(skipped_titles)}"
            if not blocking_reason
            else f"Blocked ({blocking_reason}): steps marked BLOCKED — {', '.join(skipped_titles)}"
        )
        plan.notes.append(reason_note)


def _tool_observation_key(tool_name: str) -> str:
    mapping = {
        "get_prior_agent_memory": "memory",
        "get_paper_account_state": "account_state",
        "get_strategy_research_eligibility": "strategy_research",
        "get_scanner_watchlist_opportunities": "scanner",
        "screen_watchlist_by_direction": "directional_screening",
        "get_market_overview": "market_overview",
        "get_stock_snapshot": "stock_snapshot",
        "get_news_and_events": "news_events",
        "backtest_strategy_vs_buy_hold": "backtest",
        "evaluate_trade_risk_and_sizing": "risk_evaluation",
        "submit_paper_buy_with_stop": "execution",
        "close_paper_position": "close_execution",
        "get_trade_journal_summary": "trade_journal",
    }
    return mapping.get(tool_name, tool_name)


class AutonomousQuantAgent:
    """End-to-end research & paper-trading agent orchestrator."""

    def __init__(
        self,
        config: Optional[AgentControllerConfig] = None,
        gemini_client: Optional[GeminiClient] = None,
        broker: Optional[MockBroker] = None,
        memory_repo: Optional[AgentMemoryRepository] = None,
    ):
        self.config = config or AgentControllerConfig.from_env()
        self.gemini_client = gemini_client or GeminiClient()
        self.broker = broker or MockBroker()
        self.memory_repo = memory_repo or AgentMemoryRepository()
        self.safety_guard = AgentSafetyGuard(config=self.config, broker=self.broker)
        self.registry = ConstrainedToolRegistry(
            config=self.config,
            broker=self.broker,
            safety_guard=self.safety_guard,
            memory_repo=self.memory_repo,
        )
        self.executor = ToolExecutor(
            registry=self.registry,
            memory_repo=self.memory_repo,
            config=self.config,
        )
        self.planner = AgentPlanner(gemini_client=self.gemini_client)
        self.decision_engine = AgentDecisionEngine(gemini_client=self.gemini_client, memory_repo=self.memory_repo)

    def run(self, request: AgentRunRequest) -> AgentRunResult:
        created_at = datetime.now(timezone.utc).isoformat()
        health = self.gemini_client.probe_status(validate_live=False)
        initial_mode = (
            ExecutionModeEnum.GEMINI_AUTONOMOUS
            if health.status == GeminiStatusEnum.CONNECTED
            else ExecutionModeEnum.DETERMINISTIC_FALLBACK
        )

        session_id = self.memory_repo.create_session(
            user_objective=request.objective,
            paper_account_id=request.paper_account_id,
            execution_mode=initial_mode.value,
            gemini_status=health.status.value,
            gemini_model=health.model,
            parent_session_id=request.parent_session_id,
            selected_universe=request.universe,
        )

        intent = classify_user_intent(request.objective, request.intent, execute_paper_trade=request.execute_paper_trade)
        req_dir = extract_requested_direction(request.objective)
        sym_hint = extract_symbol_hint(request.objective, request.preferred_symbol)
        logger.info(
            "[Agent Execution Start] session_id=%s | request_id=%s | objective='%s' | classified_intent=%s | requested_direction=%s | extracted_symbol=%s | initial_mode=%s",
            session_id,
            request.request_id or "NONE",
            request.objective,
            intent.value,
            req_dir,
            sym_hint or "NONE",
            initial_mode.value,
        )

        seq_counter = [0]
        plan = self.planner.build_initial_plan(request=request, mode=initial_mode)
        self.memory_repo.update_plan(session_id, plan, execution_mode=initial_mode.value)
        self._log_event(
            session_id,
            seq_counter,
            "PLAN",
            f"Initialized research & execution plan ({initial_mode.value})",
            {"steps": [s.title for s in plan.steps], "paper_account_id": request.paper_account_id},
        )

        # Policy gate BEFORE any tool calls
        allowed, block_reason = self.safety_guard.check_objective_policy(request.objective)
        if not allowed:
            assert block_reason is not None
            self._log_event(session_id, seq_counter, "SAFETY_CHECK", "Objective blocked by safety policy", {"reason": block_reason})
            decision = self.decision_engine.build_decision(request, initial_mode, {}, blocked_reason=block_reason)
            _finalize_plan_steps(plan, "BLOCKED", blocking_reason=block_reason)
            self.memory_repo.finalize_session(
                session_id=session_id,
                status="BLOCKED",
                plan=plan,
                decision=decision,
                gemini_status=health.status.value,
                execution_mode=initial_mode.value,
                error_message=block_reason,
            )
            detail = self.memory_repo.get_session_detail(session_id)
            return self._to_run_result(
                session_id, request, initial_mode, "BLOCKED", health.status, plan, decision,
                detail.tool_calls if detail else [], detail.timeline if detail else [], created_at,
            )

        active_mode = initial_mode
        effective_gemini_status = health.status
        observations: Dict[str, Any] = {}
        tools_catalog = self.registry.format_catalog_for_prompt()
        evaluated_symbols: List[str] = []

        for step_idx in range(self.config.max_agent_steps):
            remaining_tools = max(0, self.config.max_tool_calls - step_idx)
            step_out, step_mode, notice = self.planner.next_step(
                request=request,
                mode=active_mode,
                tools_catalog=tools_catalog,
                observations=observations,
                steps_used=step_idx,
                max_steps=self.config.max_agent_steps,
                remaining_tools=remaining_tools,
            )
            if notice:
                active_mode = step_mode
                effective_gemini_status = GeminiStatusEnum.UNAVAILABLE
                plan.mode = active_mode
                plan.notes.append(notice)
                logger.warning(
                    "[Agent Fallback Active] session_id=%s | notice='%s' | active_mode=%s",
                    session_id,
                    notice,
                    active_mode.value,
                )
                self._log_event(session_id, seq_counter, "GEMINI_STEP", notice, {"fallback_active": True})

            if step_out.next_action == "FINALIZE" or step_out.tool_call is None:
                self._log_event(
                    session_id,
                    seq_counter,
                    "DECISION",
                    "Planner finalized evidence gathering",
                    {"thought": step_out.thought_summary},
                )
                break

            call = step_out.tool_call
            args = dict(call.arguments or {})
            # Inject safety-bound parameters cleanly for execution/memory tools
            if call.tool_name in {"submit_paper_buy_with_stop", "close_paper_position"}:
                args["paper_account_id"] = request.paper_account_id
                args["agent_session_id"] = session_id
                re_obs = observations.get("risk_evaluation") or {}
                if re_obs:
                    args.setdefault("quantity", int(re_obs.get("approved_quantity") or 1))
                    args.setdefault("entry_price", float(re_obs.get("entry_price") or 100.0))
                    args.setdefault("stop_loss", float(re_obs.get("stop_loss") or 95.0))
                    if re_obs.get("target_price"):
                        args.setdefault("target_price", float(re_obs["target_price"]))
                    args.setdefault("risk_approval_id", str(re_obs.get("risk_approval_id") or f"RISK_AG_{uuid.uuid4().hex[:8].upper()}"))
                    if re_obs.get("trade_plan_id"):
                        args.setdefault("trade_plan_id", re_obs["trade_plan_id"])
            elif call.tool_name == "get_prior_agent_memory":
                args["exclude_session_id"] = session_id
            elif call.tool_name in {"evaluate_trade_risk_and_sizing", "get_paper_account_state", "get_trade_journal_summary"}:
                args.setdefault("paper_account_id", request.paper_account_id)

            # Prevent Gemini LLM from forcing execution when caller did not request paper trade
            if call.tool_name == "submit_paper_buy_with_stop":
                sr_obs = observations.get("strategy_research") or {}
                no_elig = bool(sr_obs.get("no_eligible_strategy", True))
                if not request.execute_paper_trade:
                    self._log_event(
                        session_id,
                        seq_counter,
                        "SAFETY_CHECK",
                        "Skipped paper order because `execute_paper_trade=False`",
                        {},
                    )
                    break
                if no_elig and not request.allow_sandbox_research_trial:
                    self._log_event(
                        session_id,
                        seq_counter,
                        "SAFETY_CHECK",
                        "Blocked paper BUY because all PS-07/PS-11 strategies are ineligible & sandbox trial not opted-in",
                        {},
                    )
                    break

            try:
                res = self.executor.run_tool(
                    session_id=session_id,
                    step_index=step_idx,
                    seq_counter=seq_counter,
                    tool_name=call.tool_name,
                    arguments=args,
                )
                logger.info(
                    "[Agent Tool Result] session_id=%s | step=%d | tool_name=%s | ok=%s | duration_ms=%d",
                    session_id,
                    step_idx,
                    call.tool_name,
                    res.ok,
                    int(res.trace.duration_ms or 0),
                )
            except ToolExecutionLimitError as exc:
                self._log_event(session_id, seq_counter, "SAFETY_CHECK", str(exc), {})
                break

            obs_key = _tool_observation_key(call.tool_name)
            if res.ok:
                observations[obs_key] = res.data
                if res.data.get("symbol"):
                    sym = str(res.data["symbol"]).upper()
                    if sym not in evaluated_symbols:
                        evaluated_symbols.append(sym)
                for ps in plan.steps:
                    if ps.tool_name == call.tool_name:
                        ps.status = "COMPLETED"
            else:
                observations[f"{obs_key}_error"] = res.error
                for ps in plan.steps:
                    if ps.tool_name == call.tool_name:
                        ps.status = "FAILED"
                if call.tool_name == "submit_paper_buy_with_stop":
                    # Do not retry failed/blocked execution infinitely
                    break

        decision = self.decision_engine.build_decision(
            request=request,
            mode=active_mode,
            observations=observations,
        )
        logger.info(
            "[Agent Decision Finalized] session_id=%s | request_id=%s | final_action=%s | intent=%s | response_type=%s | candidates_count=%d",
            session_id,
            request.request_id or "NONE",
            decision.final_action,
            decision.intent,
            decision.final_action,
            len(decision.candidates or []),
        )
        self._log_event(
            session_id,
            seq_counter,
            "MEMORY",
            f"Saved agent decision `{decision.final_action}` to persistent research memory",
            {"selected_strategy": decision.selected_strategy, "selected_symbol": decision.selected_symbol},
        )
        _finalize_plan_steps(plan, decision.final_action)
        self.memory_repo.finalize_session(
            session_id=session_id,
            status="COMPLETED",
            plan=plan,
            decision=decision,
            gemini_status=effective_gemini_status.value,
            execution_mode=active_mode.value,
            symbols_evaluated=evaluated_symbols,
        )

        detail = self.memory_repo.get_session_detail(session_id)
        return self._to_run_result(
            session_id=session_id,
            request=request,
            mode=active_mode,
            status="COMPLETED",
            gemini_status=effective_gemini_status,
            plan=plan,
            decision=decision,
            tool_calls=detail.tool_calls if detail else [],
            timeline=detail.timeline if detail else [],
            created_at=created_at,
        )

    def _log_event(
        self,
        session_id: str,
        seq_counter: List[int],
        event_type: str,
        title: str,
        detail: Dict[str, Any],
    ) -> None:
        seq_counter[0] += 1
        evt = AgentTimelineEvent(
            event_id=f"AGEVT_{uuid.uuid4().hex[:10].upper()}",
            seq_no=seq_counter[0],
            event_type=event_type,
            title=sanitize_agent_text(title),
            detail=detail,
            created_at_utc=datetime.now(timezone.utc).isoformat(),
        )
        self.memory_repo.record_timeline_event(session_id, evt)

    def _to_run_result(
        self,
        session_id: str,
        request: AgentRunRequest,
        mode: ExecutionModeEnum,
        status: str,
        gemini_status: GeminiStatusEnum,
        plan: Any,
        decision: AgentDecision,
        tool_calls: List[ToolCallRecord],
        timeline: List[AgentTimelineEvent],
        created_at: str,
    ) -> AgentRunResult:
        return AgentRunResult(
            session_id=session_id,
            request_id=request.request_id,
            parent_session_id=request.parent_session_id,
            user_objective=request.objective,
            execution_mode=mode,
            intent=decision.intent or getattr(plan, "intent", None),
            status=status,
            gemini_status=gemini_status,
            gemini_model=self.gemini_client.config.model,
            paper_account_id=request.paper_account_id,
            plan=plan,
            decision=decision,
            tool_calls=tool_calls,
            timeline=timeline,
            safety_flags={
                "research_only": True,
                "paper_trading_only": True,
                "allow_real_money": False,
                "allow_external_broker": False,
                "hard_risk_guardrails": True,
            },
            created_at_utc=created_at,
            completed_at_utc=datetime.now(timezone.utc).isoformat(),
        )

