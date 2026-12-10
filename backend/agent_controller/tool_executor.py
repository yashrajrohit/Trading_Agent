"""
Validated Tool Execution Runtime with Budget Enforcement & Memory Audit Logging.
"""

from __future__ import annotations

from datetime import datetime, timezone
import time
from typing import Any, Dict, List
import uuid

from pydantic import ValidationError

from backend.agent_controller.config import AgentControllerConfig, sanitize_agent_text
from backend.agent_controller.exceptions import (
    AgentSafetyViolationError,
    ToolExecutionLimitError,
    UnknownAgentToolError,
)
from backend.agent_controller.memory import AgentMemoryRepository
from backend.agent_controller.schemas import AgentTimelineEvent, ToolCallRecord, ToolPermission
from backend.agent_controller.tool_registry import ConstrainedToolRegistry


class ToolExecutor:
    """Executes registered tools under strict step/budget limits & logs every call."""

    def __init__(
        self,
        registry: ConstrainedToolRegistry,
        memory_repo: AgentMemoryRepository,
        config: AgentControllerConfig,
    ):
        self.registry = registry
        self.memory_repo = memory_repo
        self.config = config

    def run_tool(
        self,
        session_id: str,
        step_index: int,
        seq_counter: List[int],
        tool_name: str,
        arguments: Dict[str, Any],
    ) -> TupleResult:
        calls_used = step_index
        if calls_used >= self.config.max_tool_calls:
            raise ToolExecutionLimitError(
                f"Reached max_tool_calls limit ({self.config.max_tool_calls}) in session {session_id}."
            )

        call_id = f"AGCALL_{uuid.uuid4().hex[:10].upper()}"
        created_at = datetime.now(timezone.utc).isoformat()
        t0 = time.perf_counter()

        permission = ToolPermission.READ_ONLY
        try:
            tool = self.registry.get_tool(tool_name)
            permission = tool.spec.permission
            _, result = self.registry.execute_with_timeout(tool_name, arguments)
            duration_ms = int((time.perf_counter() - t0) * 1000)

            trace = ToolCallRecord(
                call_id=call_id,
                step_index=step_index,
                tool_name=tool_name,
                permission=permission,
                status="SUCCESS",
                arguments=arguments,
                result_summary=self._compact_summary(result),
                duration_ms=duration_ms,
                created_at_utc=created_at,
            )
            self.memory_repo.record_tool_call(session_id, trace)
            self._append_timeline(
                session_id=session_id,
                seq_counter=seq_counter,
                event_type="TOOL_CALL",
                title=f"Tool `{tool_name}` completed ({duration_ms} ms)",
                detail={"tool_name": tool_name, "status": "SUCCESS", "summary": trace.result_summary},
            )
            return TupleResult(ok=True, trace=trace, data=result)

        except (UnknownAgentToolError, ValidationError, AgentSafetyViolationError) as exc:
            duration_ms = int((time.perf_counter() - t0) * 1000)
            msg = sanitize_agent_text(str(exc))
            status = "BLOCKED" if isinstance(exc, AgentSafetyViolationError) else "FAILED"
            trace = ToolCallRecord(
                call_id=call_id,
                step_index=step_index,
                tool_name=tool_name,
                permission=permission,
                status=status,
                arguments=arguments,
                result_summary={},
                error_message=msg,
                duration_ms=duration_ms,
                created_at_utc=created_at,
            )
            self.memory_repo.record_tool_call(session_id, trace)
            self._append_timeline(
                session_id=session_id,
                seq_counter=seq_counter,
                event_type="SAFETY_CHECK" if status == "BLOCKED" else "TOOL_CALL",
                title=f"Tool `{tool_name}` {status.lower()}",
                detail={"tool_name": tool_name, "status": status, "error": msg},
            )
            return TupleResult(ok=False, trace=trace, error=msg)

        except Exception as exc:
            duration_ms = int((time.perf_counter() - t0) * 1000)
            msg = sanitize_agent_text(str(exc))
            trace = ToolCallRecord(
                call_id=call_id,
                step_index=step_index,
                tool_name=tool_name,
                permission=permission,
                status="FAILED",
                arguments=arguments,
                result_summary={},
                error_message=msg,
                duration_ms=duration_ms,
                created_at_utc=created_at,
            )
            self.memory_repo.record_tool_call(session_id, trace)
            self._append_timeline(
                session_id=session_id,
                seq_counter=seq_counter,
                event_type="TOOL_CALL",
                title=f"Tool `{tool_name}` failed",
                detail={"tool_name": tool_name, "status": "FAILED", "error": msg},
            )
            return TupleResult(ok=False, trace=trace, error=msg)

    def _append_timeline(
        self,
        session_id: str,
        seq_counter: List[int],
        event_type: str,
        title: str,
        detail: Dict[str, Any],
    ) -> AgentTimelineEvent:
        seq_counter[0] += 1
        evt = AgentTimelineEvent(
            event_id=f"AGEVT_{uuid.uuid4().hex[:10].upper()}",
            seq_no=seq_counter[0],
            event_type=event_type,
            title=title,
            detail=detail,
            created_at_utc=datetime.now(timezone.utc).isoformat(),
        )
        self.memory_repo.record_timeline_event(session_id, evt)
        return evt

    @staticmethod
    def _compact_summary(payload: Dict[str, Any]) -> Dict[str, Any]:
        """Keep stored tool summaries clean and bounded while preserving key metrics."""
        summary: Dict[str, Any] = {}
        for k, v in payload.items():
            if isinstance(v, list) and len(v) > 8:
                summary[k] = v[:8]
                summary[f"{k}_truncated_total"] = len(v)
            else:
                summary[k] = v
        return summary


class TupleResult:
    """Lightweight typed return wrapper for tool execution outcomes."""

    def __init__(
        self,
        ok: bool,
        trace: ToolCallRecord,
        data: Dict[str, Any] | None = None,
        error: str | None = None,
    ):
        self.ok = ok
        self.trace = trace
        self.data = data or {}
        self.error = error

    @property
    def duration_ms(self) -> int:
        return int(getattr(self.trace, "duration_ms", 0) or 0)
