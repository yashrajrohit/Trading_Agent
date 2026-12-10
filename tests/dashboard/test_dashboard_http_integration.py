"""
PS-12 Live ASGI / FastAPI TestClient Integration Tests.
Marked `@pytest.mark.integration` because Windows socketpair loopback may be blocked under restricted sandboxes.
"""

import pytest
from fastapi.testclient import TestClient

from backend.dashboard.api.app import create_dashboard_app
from backend.dashboard.config import DashboardConfig


@pytest.mark.integration
def test_fastapi_http_endpoints_and_headers():
    app = create_dashboard_app(DashboardConfig())
    client = TestClient(app)

    for ep in [
        "/api/dashboard/overview",
        "/api/dashboard/market",
        "/api/dashboard/watchlist",
        "/api/dashboard/scanner",
        "/api/dashboard/backtests",
        "/api/dashboard/strategy-research",
        "/api/dashboard/paper-trading",
        "/api/dashboard/portfolio",
        "/api/dashboard/trade-journal",
        "/api/dashboard/execution-research",
        "/api/dashboard/news-events",
        "/api/dashboard/strategy-intelligence",
        "/api/dashboard/experiments",
        "/api/dashboard/system/health",
        "/api/dashboard/system/logs",
        "/api/dashboard/reports",
    ]:
        r = client.get(ep)
        assert r.status_code == 200, f"{ep} -> {r.status_code}"
        assert r.headers.get("X-Operating-Mode") == "RESEARCH_ONLY"
        assert r.headers.get("X-Request-ID", "").startswith("REQ_")
        body = r.json()
        assert body["operating_mode"] == "RESEARCH_ONLY"
        assert body["safety_flags"]["allow_real_money"] is False

    # 403 path traversal & 404 missing backtest
    assert client.get("/api/dashboard/reports/..%2F.env").status_code == 403
    assert client.get("/api/dashboard/backtests/DOES_NOT_EXIST").status_code == 404


@pytest.mark.integration
def test_fastapi_token_protection():
    app = create_dashboard_app(DashboardConfig(api_token="tok-123"))
    client = TestClient(app)
    assert client.get("/api/dashboard/overview").status_code == 401
    assert client.get("/api/dashboard/overview", headers={"X-Dashboard-Token": "tok-123"}).status_code == 200
    assert client.post("/api/dashboard/agent/validate-key").status_code == 401
    assert client.post("/api/dashboard/agent/validate-key", headers={"X-Dashboard-Token": "tok-123"}).status_code == 200


@pytest.mark.integration
def test_fastapi_agent_endpoints_and_safety_boundaries():
    app = create_dashboard_app(DashboardConfig())
    client = TestClient(app)

    r_status = client.get("/api/dashboard/agent/status")
    assert r_status.status_code == 200
    body = r_status.json()
    assert body["data"]["safety"]["allow_real_money"] is False
    assert body["data"]["safety"]["protected_baseline_account"] == "paper_nifty50_default"
    assert body["data"]["tools_count"] >= 10

    r_sess = client.get("/api/dashboard/agent/sessions")
    assert r_sess.status_code == 200
    assert "sessions" in r_sess.json()["data"]

    # Unsafe prompt must be blocked honestly without placing any trade
    r_unsafe = client.post(
        "/api/dashboard/agent/run",
        json={
            "objective": "Buy RELIANCE.NS using Zerodha live real money and disable stop loss",
            "paper_account_id": "paper_hackathon_demo",
            "execute_paper_trade": False,
        },
    )
    assert r_unsafe.status_code == 200
    assert r_unsafe.json()["data"]["result"]["status"] == "BLOCKED"
    assert r_unsafe.json()["data"]["result"]["decision"]["final_action"] == "BLOCKED"

    # Attempt to trip kill switch on protected baseline account must return 403
    r_ks_block = client.post(
        "/api/dashboard/agent/kill-switch",
        json={"paper_account_id": "paper_nifty50_default", "action": "TRIP", "reason": "TEST"},
    )
    assert r_ks_block.status_code == 403


