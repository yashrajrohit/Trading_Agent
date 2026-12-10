"""
FastAPI Application Factory for PS-12 Quant Research Dashboard & System Observability.
Enforces strict localhost CORS, Request-ID middleware, safe error sanitization,
and serves built static frontend bundle if present under `frontend/dist`.
"""

from pathlib import Path
from typing import Optional
import uuid

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from backend.config.settings import settings
from backend.dashboard.api.routes import get_dashboard_service, router
from backend.dashboard.config import DashboardConfig
from backend.dashboard.observability.observability_service import redact_sensitive_text
from backend.dashboard.services.dashboard_service import DashboardService


def create_dashboard_app(config: Optional[DashboardConfig] = None) -> FastAPI:
    cfg = config or DashboardConfig()
    svc = DashboardService(config=cfg)
    app = FastAPI(
        title=cfg.platform_name,
        version=cfg.dashboard_version,
        description="Read-Only Quantitative Research & System Observability Terminal (RESEARCH_ONLY).",
        docs_url="/api/docs",
        redoc_url=None,
    )
    app.dependency_overrides[get_dashboard_service] = lambda: svc

    app.add_middleware(
        CORSMiddleware,
        allow_origins=cfg.allowed_origins,
        allow_credentials=False,
        allow_methods=["GET", "POST", "OPTIONS"],
        allow_headers=["Content-Type", "X-Dashboard-Token"],
    )

    @app.middleware("http")
    async def request_id_and_audit_middleware(request: Request, call_next):
        rid = f"REQ_{uuid.uuid4().hex[:10].upper()}"
        request.state.request_id = rid
        try:
            response = await call_next(request)
            response.headers["X-Request-ID"] = rid
            response.headers["X-Operating-Mode"] = cfg.operating_mode
            if request.url.path.startswith("/api/dashboard/"):
                svc.observability.record_audit_event(rid, request.url.path, response.status_code)
            return response
        except Exception as exc:
            msg = redact_sensitive_text(str(exc)) if cfg.expose_stack_traces else "Internal dashboard read error."
            return JSONResponse(status_code=500, content={"request_id": rid, "detail": msg})

    from backend.dashboard.api.agent_routes import agent_router

    app.include_router(router)
    app.include_router(agent_router)

    # Serve built Vite React app cleanly if available
    dist_dir = (settings.base_dir / "frontend" / "dist").resolve()
    if dist_dir.exists() and (dist_dir / "index.html").exists():
        assets_dir = dist_dir / "assets"
        if assets_dir.exists():
            app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="assets")

        @app.get("/", include_in_schema=False)
        @app.get("/{full_path:path}", include_in_schema=False)
        def spa_fallback(full_path: str = ""):
            if full_path.startswith("api/"):
                return JSONResponse(status_code=404, content={"detail": "Not found."})
            target = (dist_dir / full_path).resolve()
            if full_path and target.is_relative_to(dist_dir) and target.is_file():
                return FileResponse(str(target))
            return FileResponse(str(dist_dir / "index.html"))

    return app


app = create_dashboard_app()

