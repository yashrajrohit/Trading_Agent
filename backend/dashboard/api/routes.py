"""
FastAPI Router for PS-12 Quant Research Dashboard & System Observability (Strictly Read-Only).
Zero state-mutating endpoints for trading, allocation, promotion, or backtest execution.
"""

from typing import Optional
import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request

from backend.dashboard.exceptions import UnsafePathError
from backend.dashboard.schemas import DashboardEnvelope
from backend.dashboard.services.dashboard_service import DashboardService

_default_service: Optional[DashboardService] = None


def get_dashboard_service() -> DashboardService:
    global _default_service
    if _default_service is None:
        _default_service = DashboardService()
    return _default_service


def verify_optional_token(
    x_dashboard_token: Optional[str] = Header(default=None),
    svc: DashboardService = Depends(get_dashboard_service),
) -> None:
    expected = svc.config.configured_token()
    if expected and x_dashboard_token != expected:
        raise HTTPException(status_code=401, detail="Unauthorized: invalid or missing X-Dashboard-Token.")


def _wrap(request: Request, svc: DashboardService, data: object, cache_meta: Optional[dict] = None) -> DashboardEnvelope:
    rid = getattr(request.state, "request_id", None) or f"REQ_{uuid.uuid4().hex[:8].upper()}"
    return DashboardEnvelope(
        request_id=rid,
        operating_mode=svc.config.operating_mode,
        platform_name=svc.config.platform_name,
        safety_flags=svc.config.safety_flags(),
        generated_at_utc=datetime.now(timezone.utc).isoformat(),
        cache_meta=cache_meta or {},
        data=data,
    )


router = APIRouter(prefix="/api/dashboard", dependencies=[Depends(verify_optional_token)])


@router.get("/overview", response_model=DashboardEnvelope)
def api_overview(request: Request, refresh: bool = False, svc: DashboardService = Depends(get_dashboard_service)):
    data, meta = svc.get_overview(force_refresh=refresh)
    return _wrap(request, svc, data, meta)


@router.get("/market", response_model=DashboardEnvelope)
def api_market(request: Request, limit_bars: int = Query(default=180, ge=10, le=1000), refresh: bool = False, svc: DashboardService = Depends(get_dashboard_service)):
    data, meta = svc.get_market(limit_bars=limit_bars, force_refresh=refresh)
    return _wrap(request, svc, data, meta)


@router.get("/watchlist", response_model=DashboardEnvelope)
def api_watchlist(request: Request, refresh: bool = False, svc: DashboardService = Depends(get_dashboard_service)):
    data, meta = svc.get_watchlist_scanner(force_refresh=refresh)
    return _wrap(request, svc, data, meta)


@router.get("/scanner", response_model=DashboardEnvelope)
def api_scanner(request: Request, refresh: bool = False, svc: DashboardService = Depends(get_dashboard_service)):
    data, meta = svc.get_watchlist_scanner(force_refresh=refresh)
    return _wrap(request, svc, data, meta)


@router.get("/backtests", response_model=DashboardEnvelope)
def api_backtests(
    request: Request,
    strategy: Optional[str] = Query(default=None, max_length=64),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    svc: DashboardService = Depends(get_dashboard_service),
):
    data, meta = svc.get_backtests(strategy=strategy, limit=limit, offset=offset)
    return _wrap(request, svc, data, meta)


@router.get("/backtests/{backtest_id}", response_model=DashboardEnvelope)
def api_backtest_detail(request: Request, backtest_id: str, svc: DashboardService = Depends(get_dashboard_service)):
    data, meta = svc.get_backtest_detail(backtest_id)
    if data is None:
        raise HTTPException(status_code=404, detail=f"Backtest '{backtest_id}' not found.")
    return _wrap(request, svc, data, meta)


@router.get("/strategy-research", response_model=DashboardEnvelope)
def api_strategy_research(request: Request, refresh: bool = False, svc: DashboardService = Depends(get_dashboard_service)):
    data, meta = svc.get_strategy_research(force_refresh=refresh)
    return _wrap(request, svc, data, meta)


@router.get("/paper-trading", response_model=DashboardEnvelope)
def api_paper_trading(request: Request, refresh: bool = False, svc: DashboardService = Depends(get_dashboard_service)):
    data, meta = svc.get_paper_trading(force_refresh=refresh)
    return _wrap(request, svc, data, meta)


@router.get("/portfolio", response_model=DashboardEnvelope)
def api_portfolio(request: Request, refresh: bool = False, svc: DashboardService = Depends(get_dashboard_service)):
    data, meta = svc.get_portfolio(force_refresh=refresh)
    return _wrap(request, svc, data, meta)


@router.get("/trade-journal", response_model=DashboardEnvelope)
def api_trade_journal(
    request: Request,
    strategy: Optional[str] = Query(default=None, max_length=64),
    symbol: Optional[str] = Query(default=None, max_length=32),
    limit: int = Query(default=100, ge=1, le=200),
    svc: DashboardService = Depends(get_dashboard_service),
):
    data, meta = svc.get_trade_journal(strategy=strategy, symbol=symbol, limit=limit)
    return _wrap(request, svc, data, meta)


@router.get("/execution-research", response_model=DashboardEnvelope)
def api_execution_research(request: Request, refresh: bool = False, svc: DashboardService = Depends(get_dashboard_service)):
    data, meta = svc.get_execution_research(force_refresh=refresh)
    return _wrap(request, svc, data, meta)


@router.get("/news-events", response_model=DashboardEnvelope)
def api_news_events(
    request: Request,
    symbol: Optional[str] = Query(default=None, max_length=32),
    limit: int = Query(default=50, ge=1, le=200),
    svc: DashboardService = Depends(get_dashboard_service),
):
    data, meta = svc.get_news_events(symbol=symbol, limit=limit)
    return _wrap(request, svc, data, meta)


@router.get("/strategy-intelligence", response_model=DashboardEnvelope)
def api_strategy_intelligence(request: Request, refresh: bool = False, svc: DashboardService = Depends(get_dashboard_service)):
    data, meta = svc.get_strategy_intelligence(force_refresh=refresh)
    return _wrap(request, svc, data, meta)


@router.get("/experiments", response_model=DashboardEnvelope)
def api_experiments(
    request: Request,
    subsystem: Optional[str] = Query(default=None, max_length=64),
    limit: int = Query(default=100, ge=1, le=200),
    svc: DashboardService = Depends(get_dashboard_service),
):
    data, meta = svc.get_experiments(subsystem=subsystem, limit=limit)
    return _wrap(request, svc, data, meta)


@router.get("/experiments/compare", response_model=DashboardEnvelope)
def api_compare_experiments(
    request: Request,
    exp_a: str = Query(..., min_length=3, max_length=80),
    exp_b: str = Query(..., min_length=3, max_length=80),
    svc: DashboardService = Depends(get_dashboard_service),
):
    data = svc.compare_experiments(exp_a, exp_b)
    if not data.get("found"):
        raise HTTPException(status_code=404, detail=data.get("error", "Experiment not found."))
    return _wrap(request, svc, data)


@router.get("/search", response_model=DashboardEnvelope)
def api_search(request: Request, q: str = Query(..., min_length=1, max_length=64), limit: int = Query(default=30, ge=1, le=100), svc: DashboardService = Depends(get_dashboard_service)):
    return _wrap(request, svc, svc.global_search(q, limit=limit))


# ------------------------------------------------------------------
# Observability Routes
# ------------------------------------------------------------------
@router.get("/system/health", response_model=DashboardEnvelope)
def api_system_health(
    request: Request,
    severity: Optional[str] = Query(default=None, max_length=16),
    subsystem: Optional[str] = Query(default=None, max_length=64),
    search: Optional[str] = Query(default=None, max_length=64),
    log_limit: int = Query(default=100, ge=1, le=200),
    persist: bool = False,
    svc: DashboardService = Depends(get_dashboard_service),
):
    snap = svc.observability.get_observability_snapshot(
        severity=severity, subsystem=subsystem, search=search, log_limit=log_limit, persist_snapshot=persist
    )
    return _wrap(request, svc, snap)


@router.get("/system/logs", response_model=DashboardEnvelope)
def api_system_logs(
    request: Request,
    severity: Optional[str] = Query(default=None, max_length=16),
    subsystem: Optional[str] = Query(default=None, max_length=64),
    search: Optional[str] = Query(default=None, max_length=64),
    limit: int = Query(default=100, ge=1, le=200),
    svc: DashboardService = Depends(get_dashboard_service),
):
    sz, logs = svc.observability.read_sanitized_logs(severity=severity, subsystem=subsystem, search=search, limit=limit)
    return _wrap(request, svc, {"log_file_size_bytes": sz, "count": len(logs), "logs": [l.model_dump() for l in logs]})


# ------------------------------------------------------------------
# Reports Explorer (Strict Path Traversal Jail)
# ------------------------------------------------------------------
@router.get("/reports", response_model=DashboardEnvelope)
def api_reports_list(
    request: Request,
    subsystem: Optional[str] = Query(default=None, max_length=64),
    fmt: Optional[str] = Query(default=None, pattern="^(md|json|csv)$"),
    svc: DashboardService = Depends(get_dashboard_service),
):
    items = svc.reader.list_reports(subsystem=subsystem, fmt=fmt)
    return _wrap(request, svc, {"total": len(items), "items": [i.model_dump() for i in items]})


@router.get("/reports/{report_id:path}", response_model=DashboardEnvelope)
def api_report_read(
    request: Request,
    report_id: str,
    csv_page: int = Query(default=1, ge=1),
    csv_page_size: int = Query(default=50, ge=1, le=200),
    svc: DashboardService = Depends(get_dashboard_service),
):
    try:
        data = svc.reader.read_report_safe(report_id, csv_page=csv_page, csv_page_size=csv_page_size)
        return _wrap(request, svc, data)
    except UnsafePathError as exc:
        raise HTTPException(status_code=403, detail=str(exc))
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))

