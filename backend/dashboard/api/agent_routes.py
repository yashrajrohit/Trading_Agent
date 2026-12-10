"""
FastAPI Router for Gemini Autonomous Quantitative Research & Paper Trading Agent.

All endpoints obey existing X-Dashboard-Token auth and audit middleware.
Zero real-money or external broker capabilities exist anywhere in this router;
automated paper execution is strictly restricted to isolated paper accounts
and gated by the deterministic Risk Engine and AgentSafetyGuard.
"""

from datetime import datetime, timezone
import logging
import threading
import time
from typing import Any, Dict, Optional, Tuple
import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field

from backend.agent_controller.exceptions import AgentSafetyViolationError
from backend.agent_controller.schemas import AgentRunRequest
from backend.agent_controller.service import AgentService
from backend.dashboard.api.routes import get_dashboard_service, verify_optional_token
from backend.dashboard.schemas import DashboardEnvelope
from backend.dashboard.services.dashboard_service import DashboardService

logger = logging.getLogger("backend.dashboard.api.agent_routes")

_default_agent_service: Optional[AgentService] = None

# In-memory thread-safe idempotency cache for deduplicating accidental double-submits
_IDEMPOTENCY_LOCK = threading.Lock()
_IDEMPOTENT_CACHE: Dict[str, Tuple[float, Any]] = {}
_IDEMPOTENCY_TTL_SECONDS = 60.0


def get_agent_service() -> AgentService:
    global _default_agent_service
    if _default_agent_service is None:
        _default_agent_service = AgentService()
    return _default_agent_service


def _wrap(request: Request, svc: DashboardService, data: object) -> DashboardEnvelope:
    rid = getattr(request.state, "request_id", None) or f"REQ_{uuid.uuid4().hex[:8].upper()}"
    return DashboardEnvelope(
        request_id=rid,
        operating_mode=svc.config.operating_mode,
        platform_name=svc.config.platform_name,
        safety_flags={
            **svc.config.safety_flags(),
            "paper_trading_sandbox_only": True,
            "allow_external_broker": False,
        },
        generated_at_utc=datetime.now(timezone.utc).isoformat(),
        cache_meta={},
        data=data,
    )


class KillSwitchActionRequest(BaseModel):
    paper_account_id: str = Field(default="paper_hackathon_demo", min_length=3, max_length=64)
    action: str = Field(default="TRIP", pattern="^(TRIP|RESET)$")
    reason: str = Field(default="UI_EMERGENCY_STOP", max_length=200)


agent_router = APIRouter(
    prefix="/api/dashboard/agent",
    dependencies=[Depends(verify_optional_token)],
)


@agent_router.get("/status", response_model=DashboardEnvelope)
def api_agent_status(
    request: Request,
    svc: DashboardService = Depends(get_dashboard_service),
    agent_svc: AgentService = Depends(get_agent_service),
):
    health = agent_svc.get_gemini_status(validate_live=False)
    tools = [t.model_dump() for t in agent_svc.list_tools()]
    return _wrap(
        request,
        svc,
        {
            "gemini": health.model_dump(),
            "tools_count": len(tools),
            "tools": tools,
            "safety": {
                "paper_trading_only": True,
                "allow_real_money": False,
                "allow_external_broker": False,
                "protected_baseline_account": "paper_nifty50_default",
                "default_isolated_account": agent_svc.config.default_paper_account_id,
            },
        },
    )


@agent_router.post("/validate-key", response_model=DashboardEnvelope)
def api_agent_validate_key(
    request: Request,
    svc: DashboardService = Depends(get_dashboard_service),
    agent_svc: AgentService = Depends(get_agent_service),
):
    health = agent_svc.get_gemini_status(validate_live=True)
    return _wrap(request, svc, {"gemini": health.model_dump()})


@agent_router.get("/sessions", response_model=DashboardEnvelope)
def api_agent_sessions(
    request: Request,
    limit: int = Query(default=20, ge=1, le=100),
    paper_account_id: Optional[str] = Query(default=None, max_length=64),
    svc: DashboardService = Depends(get_dashboard_service),
    agent_svc: AgentService = Depends(get_agent_service),
):
    items = [s.model_dump() for s in agent_svc.list_sessions(limit=limit, paper_account_id=paper_account_id)]
    return _wrap(request, svc, {"total": len(items), "sessions": items})


@agent_router.get("/sessions/{session_id}", response_model=DashboardEnvelope)
def api_agent_session_detail(
    request: Request,
    session_id: str,
    svc: DashboardService = Depends(get_dashboard_service),
    agent_svc: AgentService = Depends(get_agent_service),
):
    detail = agent_svc.get_session(session_id)
    if detail is None:
        raise HTTPException(status_code=404, detail=f"Agent session '{session_id}' not found.")
    return _wrap(request, svc, detail.model_dump())


@agent_router.get("/paper-account", response_model=DashboardEnvelope)
def api_agent_paper_account(
    request: Request,
    paper_account_id: str = Query(default="paper_hackathon_demo", min_length=3, max_length=64),
    svc: DashboardService = Depends(get_dashboard_service),
    agent_svc: AgentService = Depends(get_agent_service),
):
    state = agent_svc.get_paper_account_overview(paper_account_id)
    if state is None:
        return _wrap(
            request,
            svc,
            {
                "exists": False,
                "paper_account_id": paper_account_id,
                "account": None,
                "journal": {"entries_count": 0, "entries": []},
            },
        )
    journal = agent_svc.agent.registry._tool_trade_journal_summary(
        type("_A", (), {"paper_account_id": paper_account_id, "allow_create_isolated": False})()
    )
    return _wrap(
        request,
        svc,
        {
            "exists": True,
            "paper_account_id": paper_account_id,
            "account": state,
            "journal": journal,
        },
    )


@agent_router.post("/run", response_model=DashboardEnvelope)
def api_agent_run(
    request: Request,
    payload: AgentRunRequest,
    svc: DashboardService = Depends(get_dashboard_service),
    agent_svc: AgentService = Depends(get_agent_service),
):
    req_id = payload.request_id or getattr(request.state, "request_id", None) or f"REQ_{uuid.uuid4().hex[:8].upper()}"

    # Check idempotency cache if request_id provided
    if payload.request_id:
        now_ts = time.time()
        with _IDEMPOTENCY_LOCK:
            if payload.request_id in _IDEMPOTENT_CACHE:
                cached_ts, cached_payload = _IDEMPOTENT_CACHE[payload.request_id]
                if now_ts - cached_ts <= _IDEMPOTENCY_TTL_SECONDS:
                    logger.info(
                        "[agent_routes] Idempotent hit | request_id=%s | returning cached response",
                        payload.request_id,
                    )
                    return _wrap(request, svc, cached_payload)
                else:
                    _IDEMPOTENT_CACHE.pop(payload.request_id, None)

    logger.info(
        "[agent_routes] Agent run started | request_id=%s | objective='%s' | paper_account_id=%s",
        req_id,
        payload.objective,
        payload.paper_account_id,
    )

    try:
        result = agent_svc.run_objective(payload)
        acct_state = agent_svc.get_paper_account_overview(payload.paper_account_id)
        journal = agent_svc.agent.registry._tool_trade_journal_summary(
            type("_A", (), {"paper_account_id": payload.paper_account_id, "allow_create_isolated": False})()
        )

        response_data = {
            "result": result.model_dump(),
            "paper_account": acct_state,
            "journal": journal,
        }

        # Cache response for idempotency
        if payload.request_id:
            with _IDEMPOTENCY_LOCK:
                _IDEMPOTENT_CACHE[payload.request_id] = (time.time(), response_data)
                # Trim expired entries if cache grows
                if len(_IDEMPOTENT_CACHE) > 200:
                    cutoff = time.time() - _IDEMPOTENCY_TTL_SECONDS
                    for k in list(_IDEMPOTENT_CACHE.keys()):
                        if _IDEMPOTENT_CACHE[k][0] < cutoff:
                            _IDEMPOTENT_CACHE.pop(k, None)

        logger.info(
            "[agent_routes] Agent run succeeded | request_id=%s | session_id=%s | intent=%s | action=%s | mode=%s",
            req_id,
            result.session_id,
            result.intent,
            result.decision.final_action,
            result.execution_mode.value if hasattr(result.execution_mode, "value") else str(result.execution_mode),
        )

        return _wrap(request, svc, response_data)
    except AgentSafetyViolationError as exc:
        logger.warning(
            "[agent_routes] Agent run safety violation | request_id=%s | error=%s",
            req_id,
            str(exc),
        )
        raise HTTPException(status_code=403, detail=str(exc))
    except Exception as exc:
        logger.error(
            "[agent_routes] Agent run unhandled exception | request_id=%s | error=%s",
            req_id,
            str(exc),
            exc_info=True,
        )
        raise


@agent_router.post("/kill-switch", response_model=DashboardEnvelope)
def api_agent_kill_switch(
    request: Request,
    payload: KillSwitchActionRequest,
    svc: DashboardService = Depends(get_dashboard_service),
    agent_svc: AgentService = Depends(get_agent_service),
):
    try:
        if payload.action == "TRIP":
            res = agent_svc.trigger_kill_switch(payload.paper_account_id, reason=payload.reason)
        else:
            res = agent_svc.reset_kill_switch(payload.paper_account_id, operator_note=payload.reason)
        acct_state = agent_svc.get_paper_account_overview(payload.paper_account_id)
        return _wrap(request, svc, {"kill_switch": res, "paper_account": acct_state})
    except AgentSafetyViolationError as exc:
        raise HTTPException(status_code=403, detail=str(exc))

