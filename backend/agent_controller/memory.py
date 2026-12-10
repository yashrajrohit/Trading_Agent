"""
Persistent SQLite Research & Execution Memory Repository for the Autonomous Agent.
Stores sessions, typed tool-call traces, ordered timeline events, and supports
cross-session follow-up recall (e.g. explaining prior symbol/strategy rejections).
"""

from datetime import datetime, timezone
import json
from typing import Any, Dict, List, Optional
import uuid

from backend.agent_controller.config import sanitize_agent_text
from backend.agent_controller.schemas import (
    AgentDecision,
    AgentPlan,
    AgentSessionDetail,
    AgentSessionSummary,
    AgentTimelineEvent,
    ToolCallRecord,
    ToolPermission,
)
from backend.database.connection import get_db_session
from backend.database.models import (
    AgentSessionRecord,
    AgentTimelineEventRecord,
    AgentToolCallRecord,
)


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _safe_json_dumps(payload: Any) -> str:
    try:
        return sanitize_agent_text(json.dumps(payload, default=str))
    except Exception:
        return "{}"


def _safe_json_loads(raw: Optional[str]) -> Any:
    if not raw:
        return None
    try:
        return json.loads(raw)
    except Exception:
        return None


class AgentMemoryRepository:
    """SQLite-backed persistent agent session & cognitive trace repository."""

    def create_session(
        self,
        user_objective: str,
        paper_account_id: str,
        execution_mode: str,
        gemini_status: str,
        gemini_model: Optional[str] = None,
        parent_session_id: Optional[str] = None,
        selected_universe: str = "NIFTY_50",
    ) -> str:
        session_id = f"AGSESS_{uuid.uuid4().hex[:12].upper()}"
        with get_db_session() as db:
            rec = AgentSessionRecord(
                session_id=session_id,
                parent_session_id=parent_session_id,
                user_objective=sanitize_agent_text(user_objective),
                execution_mode=execution_mode,
                status="RUNNING",
                gemini_status=gemini_status,
                gemini_model=gemini_model,
                paper_account_id=paper_account_id,
                selected_universe=selected_universe,
                created_at_utc=_utc_now(),
            )
            db.add(rec)
            db.commit()
        return session_id

    def update_plan(self, session_id: str, plan: AgentPlan, execution_mode: Optional[str] = None) -> None:
        with get_db_session() as db:
            rec = db.query(AgentSessionRecord).filter(AgentSessionRecord.session_id == session_id).first()
            if rec is None:
                return
            rec.plan_json = _safe_json_dumps(plan.model_dump())
            if execution_mode:
                rec.execution_mode = execution_mode
            db.commit()

    def record_tool_call(self, session_id: str, trace: ToolCallRecord) -> None:
        with get_db_session() as db:
            rec = AgentToolCallRecord(
                call_id=trace.call_id,
                session_id=session_id,
                step_index=trace.step_index,
                tool_name=trace.tool_name,
                permission=trace.permission.value,
                status=trace.status,
                arguments_json=_safe_json_dumps(trace.arguments),
                result_summary_json=_safe_json_dumps(trace.result_summary),
                error_message=sanitize_agent_text(trace.error_message) if trace.error_message else None,
                duration_ms=trace.duration_ms,
                created_at_utc=trace.created_at_utc,
            )
            db.add(rec)
            db.commit()

    def record_timeline_event(self, session_id: str, evt: AgentTimelineEvent) -> None:
        with get_db_session() as db:
            rec = AgentTimelineEventRecord(
                event_id=evt.event_id,
                session_id=session_id,
                seq_no=evt.seq_no,
                event_type=evt.event_type,
                title=sanitize_agent_text(evt.title)[:160],
                detail_json=_safe_json_dumps(evt.detail),
                created_at_utc=evt.created_at_utc,
            )
            db.add(rec)
            db.commit()

    def finalize_session(
        self,
        session_id: str,
        status: str,
        plan: AgentPlan,
        decision: AgentDecision,
        gemini_status: str,
        execution_mode: str,
        symbols_evaluated: Optional[List[str]] = None,
        error_message: Optional[str] = None,
    ) -> None:
        with get_db_session() as db:
            rec = db.query(AgentSessionRecord).filter(AgentSessionRecord.session_id == session_id).first()
            if rec is None:
                return
            rec.status = status
            rec.execution_mode = execution_mode
            rec.gemini_status = gemini_status
            rec.selected_strategy = decision.selected_strategy
            rec.symbols_evaluated_json = _safe_json_dumps(symbols_evaluated or [])
            rec.plan_json = _safe_json_dumps(plan.model_dump())
            rec.decision_summary_json = _safe_json_dumps(decision.model_dump())
            rec.final_action = decision.final_action
            rec.explanation_text = sanitize_agent_text(decision.plain_language_explanation)
            rec.error_message = sanitize_agent_text(error_message) if error_message else None
            rec.completed_at_utc = _utc_now()
            db.commit()

    def list_sessions(self, limit: int = 20, paper_account_id: Optional[str] = None) -> List[AgentSessionSummary]:
        with get_db_session() as db:
            q = db.query(AgentSessionRecord)
            if paper_account_id:
                q = q.filter(AgentSessionRecord.paper_account_id == paper_account_id)
            rows = q.order_by(AgentSessionRecord.id.desc()).limit(max(1, min(100, limit))).all()
            return [
                AgentSessionSummary(
                    session_id=r.session_id,
                    parent_session_id=r.parent_session_id,
                    user_objective=r.user_objective,
                    execution_mode=r.execution_mode,
                    status=r.status,
                    gemini_status=r.gemini_status,
                    paper_account_id=r.paper_account_id,
                    selected_strategy=r.selected_strategy,
                    final_action=r.final_action,
                    created_at_utc=r.created_at_utc,
                    completed_at_utc=r.completed_at_utc,
                )
                for r in rows
            ]

    def get_session_detail(self, session_id: str) -> Optional[AgentSessionDetail]:
        with get_db_session() as db:
            r = db.query(AgentSessionRecord).filter(AgentSessionRecord.session_id == session_id).first()
            if r is None:
                return None

            tool_rows = (
                db.query(AgentToolCallRecord)
                .filter(AgentToolCallRecord.session_id == session_id)
                .order_by(AgentToolCallRecord.step_index.asc(), AgentToolCallRecord.id.asc())
                .all()
            )
            timeline_rows = (
                db.query(AgentTimelineEventRecord)
                .filter(AgentTimelineEventRecord.session_id == session_id)
                .order_by(AgentTimelineEventRecord.seq_no.asc(), AgentTimelineEventRecord.id.asc())
                .all()
            )

            plan_dict = _safe_json_loads(r.plan_json)
            dec_dict = _safe_json_loads(r.decision_summary_json)

            return AgentSessionDetail(
                session=AgentSessionSummary(
                    session_id=r.session_id,
                    parent_session_id=r.parent_session_id,
                    user_objective=r.user_objective,
                    execution_mode=r.execution_mode,
                    status=r.status,
                    gemini_status=r.gemini_status,
                    paper_account_id=r.paper_account_id,
                    selected_strategy=r.selected_strategy,
                    final_action=r.final_action,
                    created_at_utc=r.created_at_utc,
                    completed_at_utc=r.completed_at_utc,
                ),
                plan=AgentPlan.model_validate(plan_dict) if isinstance(plan_dict, dict) else None,
                decision=AgentDecision.model_validate(dec_dict) if isinstance(dec_dict, dict) else None,
                tool_calls=[
                    ToolCallRecord(
                        call_id=t.call_id,
                        step_index=t.step_index,
                        tool_name=t.tool_name,
                        permission=ToolPermission(t.permission),
                        status=t.status,
                        arguments=_safe_json_loads(t.arguments_json) or {},
                        result_summary=_safe_json_loads(t.result_summary_json) or {},
                        error_message=t.error_message,
                        duration_ms=int(t.duration_ms or 0),
                        created_at_utc=t.created_at_utc,
                    )
                    for t in tool_rows
                ],
                timeline=[
                    AgentTimelineEvent(
                        event_id=e.event_id,
                        seq_no=e.seq_no,
                        event_type=e.event_type,
                        title=e.title,
                        detail=_safe_json_loads(e.detail_json) or {},
                        created_at_utc=e.created_at_utc,
                    )
                    for e in timeline_rows
                ],
                explanation_text=r.explanation_text,
                error_message=r.error_message,
            )

    def mark_stale_running_sessions_failed(self, older_than_hours: int = 2) -> int:
        """
        Mark sessions stuck in RUNNING state older than `older_than_hours` as FAILED.
        These are zombie sessions from interrupted processes that never called finalize_session.
        Records are updated in-place; nothing is deleted.
        Returns the count of sessions updated.
        """
        from datetime import timedelta
        cutoff_utc = datetime.now(timezone.utc) - timedelta(hours=older_than_hours)
        cutoff_iso = cutoff_utc.isoformat()
        updated = 0
        with get_db_session() as db:
            rows = (
                db.query(AgentSessionRecord)
                .filter(
                    AgentSessionRecord.status == "RUNNING",
                    AgentSessionRecord.created_at_utc <= cutoff_iso,
                )
                .all()
            )
            for rec in rows:
                rec.status = "FAILED"
                rec.error_message = "SESSION_TIMEOUT_ZOMBIE"
                rec.completed_at_utc = _utc_now()
                updated += 1
            if updated:
                db.commit()
        return updated

    def find_recent_analysis_context(
        self,
        symbol: Optional[str] = None,
        limit: int = 5,
        exclude_session_id: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        """Query past sessions & tool outputs for follow-up explanations."""
        with get_db_session() as db:
            q = db.query(AgentSessionRecord).order_by(AgentSessionRecord.id.desc())
            if exclude_session_id:
                q = q.filter(AgentSessionRecord.session_id != exclude_session_id)
            rows = q.limit(max(limit * 3, 15)).all()

            matches: List[Dict[str, Any]] = []
            sym_upper = symbol.upper() if symbol else None
            for r in rows:
                dec = _safe_json_loads(r.decision_summary_json) or {}
                eval_syms = [str(s).upper() for s in (_safe_json_loads(r.symbols_evaluated_json) or [])]
                dec_sym = str(dec.get("selected_symbol") or "").upper()
                if sym_upper:
                    in_obj = sym_upper in (r.user_objective or "").upper()
                    in_syms = sym_upper in eval_syms or sym_upper == dec_sym
                    in_expl = sym_upper in (r.explanation_text or "").upper()
                    if not (in_obj or in_syms or in_expl):
                        continue
                matches.append(
                    {
                        "session_id": r.session_id,
                        "created_at_utc": r.created_at_utc,
                        "user_objective": r.user_objective,
                        "selected_strategy": r.selected_strategy,
                        "final_action": r.final_action,
                        "selected_symbol": dec.get("selected_symbol"),
                        "symbols_evaluated": eval_syms,
                        "risk_evaluation": dec.get("risk_evaluation"),
                        "explanation_text": r.explanation_text,
                    }
                )
                if len(matches) >= limit:
                    break
            return matches

