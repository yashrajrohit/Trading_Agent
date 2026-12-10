"""
PS-12 System Observability, Security, Read-Only Enforcement & Log Sanitization Tests.
"""

from pathlib import Path
from types import SimpleNamespace

from fastapi import HTTPException
import pytest

from backend.dashboard.adapters.platform_reader import PlatformReadOnlyReader
from backend.dashboard.api.app import create_dashboard_app
from backend.dashboard.api.routes import (
    api_overview,
    api_report_read,
    api_reports_list,
    api_system_health,
    verify_optional_token,
)
from backend.dashboard.config import DashboardConfig
from backend.dashboard.enums import SubsystemHealthStatus
from backend.dashboard.exceptions import UnsafePathError
from backend.dashboard.observability.observability_service import (
    SystemObservabilityService,
    redact_sensitive_text,
)
from backend.dashboard.services.dashboard_service import DashboardService


def test_secret_and_user_path_redaction():
    raw = (
        r"Error in C:\Users\Yashraj Rohit\secret\file.py with api_key=abc123SECRET "
        r"and Authorization: Bearer topsecretToken99 and password=hunter2"
    )
    cleaned = redact_sensitive_text(raw)
    assert "Yashraj Rohit" not in cleaned
    assert "abc123SECRET" not in cleaned
    assert "topsecretToken99" not in cleaned
    assert "hunter2" not in cleaned
    assert "[REDACTED_USER_PATH]" in cleaned
    assert "[REDACTED]" in cleaned


def test_observability_snapshot_and_log_filters():
    obs = SystemObservabilityService()
    snap = obs.get_observability_snapshot(log_limit=25, persist_snapshot=False)
    assert snap.database.connected is True
    assert snap.database.accessible_tables_count >= 100
    assert snap.database.journal_mode in {"WAL", "DELETE", "TRUNCATE", "PERSIST", "MEMORY", "OFF"}
    assert len(snap.subsystems) >= 13
    assert any(s.subsystem == "dashboard_api" and s.status == SubsystemHealthStatus.RESEARCH_ONLY for s in snap.subsystems)
    assert len(snap.freshness) == 3
    assert len(snap.background_jobs) == 5

    # Filtering logs works without error
    _, errs = obs.read_sanitized_logs(severity="ERROR", limit=10)
    assert all(e.severity == "ERROR" for e in errs)
    for e in errs:
        assert "C:\\Users\\" not in e.message


def test_reports_path_traversal_jail_and_hidden_file_block(tmp_path: Path):
    reports_dir = tmp_path / "reports"
    sub = reports_dir / "backtesting"
    sub.mkdir(parents=True)
    ok_file = sub / "sample.md"
    ok_file.write_text("# Sample Report\nOK", encoding="utf-8")

    # Forbidden outside & hidden targets
    secret_env = tmp_path / ".env"
    secret_env.write_text("SECRET_KEY=do_not_leak", encoding="utf-8")
    hidden_rep = reports_dir / ".hidden.json"
    hidden_rep.write_text("{}", encoding="utf-8")

    reader = PlatformReadOnlyReader()
    reader.reports_root = reports_dir.resolve()

    items = reader.list_reports()
    assert len(items) == 1
    assert items[0].report_id == "backtesting__sample.md"

    read_ok = reader.read_report_safe("backtesting__sample.md")
    assert "# Sample Report" in read_ok["content"]

    for bad_id in ["../.env", r"..\..\.env", ".hidden.json", "backtesting/.hidden.json", "/etc/passwd", "x\x00y"]:
        with pytest.raises(UnsafePathError):
            reader.read_report_safe(bad_id)


def test_optional_token_auth_and_read_only_routes():
    cfg = DashboardConfig(api_token="super-secret-dashboard-token")
    svc = DashboardService(config=cfg)

    with pytest.raises(HTTPException) as exc:
        verify_optional_token(x_dashboard_token=None, svc=svc)
    assert exc.value.status_code == 401

    with pytest.raises(HTTPException) as exc2:
        verify_optional_token(x_dashboard_token="wrong", svc=svc)
    assert exc2.value.status_code == 401

    # Valid token passes cleanly
    verify_optional_token(x_dashboard_token="super-secret-dashboard-token", svc=svc)

    # Confirm strict READ-ONLY flags & zero mutating HTTP methods
    flags = cfg.safety_flags()
    assert flags == {
        "research_only": True,
        "allow_real_money": False,
        "allow_broker_execution": False,
        "allow_paper_execution": False,
        "enable_production_suppression": False,
    }

    app = create_dashboard_app(cfg)
    for route in app.routes:
        methods = getattr(route, "methods", set()) or set()
        assert not (methods & {"POST", "PUT", "PATCH", "DELETE"}), f"Mutating HTTP method on {route.path}: {methods}"

    # Direct FastAPI route calls verify envelope + 403 error mapping
    fake_req = SimpleNamespace(state=SimpleNamespace(request_id="REQ_TEST_001"))
    env = api_overview(request=fake_req, refresh=False, svc=svc)
    assert env.operating_mode == "RESEARCH_ONLY"
    assert env.safety_flags["allow_paper_execution"] is False

    h_env = api_system_health(request=fake_req, severity=None, subsystem=None, search=None, log_limit=10, persist=False, svc=svc)
    assert h_env.data.database.connected is True

    rep_list = api_reports_list(request=fake_req, subsystem=None, fmt=None, svc=svc)
    assert rep_list.data["total"] >= 0

    with pytest.raises(HTTPException) as exc403:
        api_report_read(request=fake_req, report_id="../.env", csv_page=1, csv_page_size=50, svc=svc)
    assert exc403.value.status_code == 403
