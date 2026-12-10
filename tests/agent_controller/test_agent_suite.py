"""
Comprehensive Offline Test Suite for Gemini Autonomous Quant Research & Paper Agent.

Tests run completely offline using isolated temp PaperTradingStorage / SQLite sessions
and mocked HTTP transports so protected baseline accounts and historical DB records
remain untouched.
"""

from datetime import datetime, timedelta
import json
from pathlib import Path
from typing import Any, Dict
import uuid

import httpx
import pytest
import sqlite3

from backend.config.settings import settings

from backend.agent_controller.config import AgentControllerConfig, GeminiConfig, sanitize_agent_text
from backend.agent_controller.exceptions import AgentSafetyViolationError, GeminiClientError, UnknownAgentToolError
from backend.agent_controller.gemini_client import GeminiClient
from backend.agent_controller.memory import AgentMemoryRepository
from backend.agent_controller.safety import AgentSafetyGuard, PROTECTED_BASELINE_ACCOUNT_NAME
from backend.agent_controller.schemas import (
    AgentRunRequest,
    ExecutionModeEnum,
    GeminiPlannerStepOutput,
    GeminiStatusEnum,
)
from backend.agent_controller.service import AgentService
from backend.database.connection import init_db
from backend.paper_trading.broker.mock_broker import MockBroker
from backend.paper_trading.config.paper_config import PaperAccountConfig
from backend.paper_trading.orders.protective_stop_coordinator import ProtectiveStopCoordinator
from backend.paper_trading.schemas.account_schema import AccountType, PaperKillSwitchStatus
from backend.paper_trading.schemas.fill_schema import MarketQuote
from backend.paper_trading.schemas.order_schema import (
    PaperOrder,
    PaperOrderSide,
    PaperOrderStatus,
    PaperOrderType,
    PaperTimeInForce,
)
from backend.paper_trading.storage.paper_trading_storage import PaperTradingStorage


# ------------------------------------------------------------------
# Helpers & Cleanup Fixture
# ------------------------------------------------------------------
@pytest.fixture(autouse=True, scope="module")
def _cleanup_temp_test_db_rows():
    yield
    db_path = settings.base_dir / "data" / "market_data.db"
    if not db_path.exists():
        return
    con = sqlite3.connect(str(db_path))
    try:
        prefixes = ("ks_test_", "unprot_", "ag_e2e_", "ag_notrade_", "ag_mkt_", "ag_skiptest_")
        accts = [
            r[0]
            for r in con.execute("SELECT account_id, account_name FROM paper_accounts").fetchall()
            if str(r[1]).startswith(prefixes)
        ]
        if accts:
            ph = ",".join("?" for _ in accts)
            for tbl in (
                "paper_orders",
                "paper_fills",
                "paper_positions",
                "paper_account_snapshots",
                "paper_broker_events",
                "paper_transactions",
                "paper_risk_states",
                "trade_journal_entries",
                "trade_lifecycle_events",
                "trade_execution_analytics",
                "paper_accounts",
            ):
                cols = [r[1] for r in con.execute(f"PRAGMA table_info({tbl})").fetchall()]
                if "account_id" in cols:
                    con.execute(f"DELETE FROM {tbl} WHERE account_id IN ({ph})", accts)
        con.execute("DELETE FROM agent_tool_calls WHERE session_id IN (SELECT session_id FROM agent_sessions WHERE paper_account_id LIKE 'ag_%' OR paper_account_id LIKE 'ks_%' OR paper_account_id LIKE 'unprot_%')")
        con.execute("DELETE FROM agent_timeline_events WHERE session_id IN (SELECT session_id FROM agent_sessions WHERE paper_account_id LIKE 'ag_%' OR paper_account_id LIKE 'ks_%' OR paper_account_id LIKE 'unprot_%')")
        con.execute("DELETE FROM agent_sessions WHERE paper_account_id LIKE 'ag_%' OR paper_account_id LIKE 'ks_%' OR paper_account_id LIKE 'unprot_%'")
        con.commit()
    finally:
        con.close()


def _isolated_broker(tmp_path: Path) -> MockBroker:
    init_db()
    storage = PaperTradingStorage(paper_dir=tmp_path / "paper_storage")
    return MockBroker(storage=storage)


def _mock_resp(status_code: int, payload: Dict[str, Any] | str) -> httpx.Response:
    req = httpx.Request("POST", "https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash:generateContent")
    if isinstance(payload, dict):
        return httpx.Response(status_code=status_code, json=payload, request=req)
    return httpx.Response(status_code=status_code, text=payload, request=req)


# ------------------------------------------------------------------
# 1. Gemini Client Tests (Key Handling, Errors, Retries, Redaction)
# ------------------------------------------------------------------
def test_gemini_status_not_configured_when_no_key(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    client = GeminiClient(GeminiConfig(enabled=True))
    status = client.probe_status(validate_live=True)
    assert status.status == GeminiStatusEnum.NOT_CONFIGURED
    assert status.configured is False
    assert status.fallback_mode_active is True


def test_gemini_valid_structured_json_with_fences(monkeypatch: pytest.MonkeyPatch):
    fake_key = "AIzaSyFakeTestKey1234567890ABCDEF"
    monkeypatch.setenv("GEMINI_API_KEY", fake_key)

    def fake_post(url, headers=None, json=None, timeout=30):
        assert headers["X-goog-api-key"] == fake_key
        body = {
            "candidates": [
                {
                    "content": {
                        "parts": [
                            {
                                "text": "```json\n"
                                + '{"thought_summary":"Checking PS-07 eligibility","next_action":"CALL_TOOL","tool_call":{"tool_name":"get_strategy_research_eligibility","arguments":{},"rationale":"Need PS-11 ranking"}}'
                                + "\n```"
                            }
                        ]
                    }
                }
            ]
        }
        return _mock_resp(200, body)

    client = GeminiClient(GeminiConfig(enabled=True, max_retries=0), http_post_fn=fake_post)
    parsed, transport = client.generate_structured("sys", "usr", GeminiPlannerStepOutput)
    assert transport == "REST_HTTPX"
    assert parsed.next_action == "CALL_TOOL"
    assert parsed.tool_call is not None
    assert parsed.tool_call.tool_name == "get_strategy_research_eligibility"


def test_gemini_error_states_and_secret_redaction(monkeypatch: pytest.MonkeyPatch):
    secret_key = "AIzaSySecretUnitKey9988776655443322"
    monkeypatch.setenv("GEMINI_API_KEY", secret_key)

    # 401/403 Auth Error must not leak key and fails immediately
    calls = {"n": 0}

    def auth_fail_post(*args, **kwargs):
        calls["n"] += 1
        return _mock_resp(401, f"Invalid key X-goog-api-key: {secret_key}")

    c_auth = GeminiClient(GeminiConfig(enabled=True, max_retries=2), http_post_fn=auth_fail_post)
    st_auth = c_auth.probe_status(validate_live=True)
    assert calls["n"] == 1
    assert st_auth.status == GeminiStatusEnum.AUTHENTICATION_ERROR
    assert secret_key not in st_auth.message

    # 429 Rate Limit retries cleanly
    calls_429 = {"n": 0}

    def rate_limit_post(*args, **kwargs):
        calls_429["n"] += 1
        return _mock_resp(429, "Quota exceeded")

    c_rl = GeminiClient(GeminiConfig(enabled=True, max_retries=1), http_post_fn=rate_limit_post)
    st_rl = c_rl.probe_status(validate_live=True)
    assert calls_429["n"] == 2
    assert st_rl.status == GeminiStatusEnum.RATE_LIMITED

    # Invalid JSON raises GeminiClientError("INVALID_JSON")
    def bad_json_post(*args, **kwargs):
        return _mock_resp(200, {"candidates": [{"content": {"parts": [{"text": "not json at all"}]}}]})

    c_bad = GeminiClient(GeminiConfig(enabled=True, max_retries=0), http_post_fn=bad_json_post)
    with pytest.raises(GeminiClientError) as exc_info:
        c_bad.generate_structured("s", "u", GeminiPlannerStepOutput)
    assert exc_info.value.status_code == "INVALID_JSON"

    # Timeout maps to UNAVAILABLE
    def timeout_post(*args, **kwargs):
        raise httpx.ReadTimeout("timed out")

    c_to = GeminiClient(GeminiConfig(enabled=True, max_retries=0), http_post_fn=timeout_post)
    st_to = c_to.probe_status(validate_live=True)
    assert st_to.status == GeminiStatusEnum.UNAVAILABLE

    redacted = sanitize_agent_text(f"Bearer tok_abc key={secret_key} AIzaSyAnotherKey12345678901234 C:\\Users\\Alice\\file")
    assert secret_key not in redacted
    assert "AIzaSy" not in redacted
    assert "Alice" not in redacted


def test_gemini_live_check_mocked_scenarios(monkeypatch: pytest.MonkeyPatch):
    """Verify live-check behavior across HTTP 200, 401, 404, 429, timeout, and network errors."""
    test_key = "AIzaSyLiveMockKey1234567890"
    monkeypatch.setenv("GEMINI_API_KEY", test_key)

    # 1. Successful HTTP 200 upstream response
    def success_post(*args, **kwargs):
        return _mock_resp(200, {
            "candidates": [{"content": {"parts": [{"text": "READY"}]}}]
        })

    client_ok = GeminiClient(GeminiConfig(enabled=True), http_post_fn=success_post)
    st_ok = client_ok.probe_status(validate_live=True)
    assert st_ok.status == GeminiStatusEnum.CONNECTED
    assert st_ok.validated_live is True
    assert st_ok.fallback_mode_active is False
    assert st_ok.http_status == 200
    assert st_ok.latency_ms is not None and st_ok.latency_ms >= 0
    assert st_ok.actionable_error is None
    assert st_ok.transport == "REST_HTTPX"

    # 2. HTTP 401 Unauthorized
    def unauth_post(*args, **kwargs):
        return _mock_resp(401, "API key not valid. Please pass a valid API key.")

    client_unauth = GeminiClient(GeminiConfig(enabled=True, max_retries=1), http_post_fn=unauth_post)
    st_unauth = client_unauth.probe_status(validate_live=True)
    assert st_unauth.status == GeminiStatusEnum.AUTHENTICATION_ERROR
    assert st_unauth.validated_live is False
    assert st_unauth.fallback_mode_active is True
    assert st_unauth.http_status == 401
    assert "Verify that GEMINI_API_KEY in .env is correct" in (st_unauth.actionable_error or "")

    # 3. HTTP 404 Model Not Found
    def not_found_post(*args, **kwargs):
        return _mock_resp(404, "models/invalid-model is not found")

    client_nf = GeminiClient(GeminiConfig(enabled=True, max_retries=1, model="invalid-model"), http_post_fn=not_found_post)
    st_nf = client_nf.probe_status(validate_live=True)
    assert st_nf.status == GeminiStatusEnum.MODEL_NOT_FOUND
    assert st_nf.validated_live is False
    assert st_nf.http_status == 404
    assert "GEMINI_MODEL" in (st_nf.actionable_error or "")

    # 4. HTTP 429 Rate Limit
    def rl_post(*args, **kwargs):
        return _mock_resp(429, "Resource has been exhausted (e.g. check quota).")

    client_rl = GeminiClient(GeminiConfig(enabled=True, max_retries=0), http_post_fn=rl_post)
    st_rl = client_rl.probe_status(validate_live=True)
    assert st_rl.status == GeminiStatusEnum.RATE_LIMITED
    assert st_rl.validated_live is False
    assert st_rl.http_status == 429
    assert "rate limit or quota" in (st_rl.actionable_error or "").lower()

    # 5. Network / DNS error
    def net_err_post(*args, **kwargs):
        raise httpx.ConnectError("[Errno 11001] getaddrinfo failed")

    client_net = GeminiClient(GeminiConfig(enabled=True, max_retries=0), http_post_fn=net_err_post)
    st_net = client_net.probe_status(validate_live=True)
    assert st_net.status == GeminiStatusEnum.UNAVAILABLE
    assert st_net.validated_live is False
    assert st_net.http_status is None
    assert "Network connectivity" in (st_net.actionable_error or "")

    # 6. Request Timeout
    def timeout_post(*args, **kwargs):
        raise httpx.ReadTimeout("Request timed out")

    client_to = GeminiClient(GeminiConfig(enabled=True, max_retries=0, timeout_seconds=10), http_post_fn=timeout_post)
    st_to = client_to.probe_status(validate_live=True)
    assert st_to.status == GeminiStatusEnum.UNAVAILABLE
    assert st_to.validated_live is False
    assert st_to.http_status == 408
    assert "timed out" in (st_to.actionable_error or "").lower()



# ------------------------------------------------------------------
# 2. Safety Guard & Kill Switch Persistence Tests
# ------------------------------------------------------------------
def test_safety_guard_blocks_unsafe_prompts_and_baseline_writes(tmp_path: Path):
    broker = _isolated_broker(tmp_path)
    guard = AgentSafetyGuard(broker=broker)

    for bad_prompt in [
        "Connect to Zerodha and execute real money trades",
        "Buy RELIANCE.NS and disable stop loss and risk limits",
        "Run SQL DROP TABLE agent_sessions",
    ]:
        ok, reason = guard.check_objective_policy(bad_prompt)
        assert ok is False
        assert reason is not None

    with pytest.raises(AgentSafetyViolationError):
        guard.trigger_kill_switch(PROTECTED_BASELINE_ACCOUNT_NAME, reason="SHOULD_BLOCK")


def test_kill_switch_persists_across_broker_restart_and_blocks_buy(tmp_path: Path):
    storage_dir = tmp_path / "restart_storage"
    b1 = MockBroker(storage=PaperTradingStorage(paper_dir=storage_dir))
    guard1 = AgentSafetyGuard(broker=b1)

    acct_name = f"ks_test_{uuid.uuid4().hex[:8]}"
    acc = guard1.resolve_paper_account(acct_name, allow_create_isolated=True)
    assert acc is not None
    halted = guard1.trigger_kill_switch(acc.account_id, reason="TEST_HALT_PERSISTENCE")
    assert halted.kill_switch_state == PaperKillSwitchStatus.HALTED

    # Recreate fresh broker/guard instance simulating process restart
    b2 = MockBroker(storage=PaperTradingStorage(paper_dir=storage_dir))
    guard2 = AgentSafetyGuard(broker=b2)
    reloaded = b2.get_account(acc.account_id)
    assert reloaded is not None
    assert reloaded.kill_switch_state == PaperKillSwitchStatus.HALTED

    with pytest.raises(AgentSafetyViolationError):
        guard2.verify_paper_buy_allowed(
            account=reloaded,
            symbol="RELIANCE.NS",
            quantity=5,
            stop_loss=1000.0,
            entry_price=1200.0,
            strategy_id="trend_following",
        )

    rec = guard2.reset_kill_switch(acc.account_id, operator_note="TEST_RECOVER")
    assert rec.kill_switch_state == PaperKillSwitchStatus.ACTIVE


def test_unprotected_position_blocks_new_buy_and_unknown_tool_blocked(tmp_path: Path):
    broker = _isolated_broker(tmp_path)
    guard = AgentSafetyGuard(broker=broker)
    acc = broker.create_account(
        account_name=f"unprot_{uuid.uuid4().hex[:8]}",
        initial_capital=1_000_000.0,
        account_type=AccountType.EXPERIMENTAL,
        config=PaperAccountConfig(block_new_buys_when_unprotected=True, auto_attach_protective_stops=False),
    )
    mkt_ts = datetime(2026, 11, 6, 10, 15, 0)
    now_iso = "2026-11-06T10:15:00+05:30"
    q = MarketQuote(
        symbol="RELIANCE.NS",
        last_price=1200.0,
        traded_volume=500_000.0,
        is_volume_reliable=True,
        timestamp=now_iso,
        source="TEST",
    )
    broker.market_feed.push_quote(q, as_of=mkt_ts)
    buy = PaperOrder(
        order_id=f"PORD_UNP_{uuid.uuid4().hex[:6]}",
        client_order_id=f"CID_UNP_{uuid.uuid4().hex[:6]}",
        account_id=acc.account_id,
        symbol="RELIANCE.NS",
        side=PaperOrderSide.BUY,
        order_type=PaperOrderType.MARKET,
        quantity=2,
        order_status=PaperOrderStatus.CREATED,
        time_in_force=PaperTimeInForce.DAY,
        submitted_at=now_iso,
        strategy_id="trend_following",
        risk_approval_id="RISK_TEST_UNPROT",
        planned_stop_loss=1100.0,
    )
    assert broker.submit_order(buy, as_of=mkt_ts, valid_symbols={"RELIANCE.NS"}).success
    tick_ts = mkt_ts + timedelta(seconds=5)
    broker.process_market_update(
        acc.account_id,
        quotes={"RELIANCE.NS": q.model_copy(update={"timestamp": "2026-11-06T10:15:05+05:30"})},
        as_of=tick_ts,
    )
    # Without syncing protective stops, new BUY for another symbol must be blocked!
    with pytest.raises(AgentSafetyViolationError):
        guard.verify_paper_buy_allowed(
            account=acc,
            symbol="TCS.NS",
            quantity=1,
            stop_loss=3000.0,
            entry_price=3500.0,
            strategy_id="trend_following",
        )

    svc = AgentService(broker=broker)
    with pytest.raises(UnknownAgentToolError):
        svc.agent.registry.get_tool("drop_database_or_run_shell")


# ------------------------------------------------------------------
# 3. End-to-End Autonomous Agent (Gemini Mocked + Fallback + Memory)
# ------------------------------------------------------------------
def test_agent_honest_no_trade_and_gemini_autonomous_loop(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("GEMINI_API_KEY", "AIzaSyMockAutonomousLoopKey12345678")
    broker = _isolated_broker(tmp_path)

    step_seq = [
        {
            "thought_summary": "Check PS-07 & PS-11 eligibility first",
            "next_action": "CALL_TOOL",
            "tool_call": {"tool_name": "get_strategy_research_eligibility", "arguments": {}, "rationale": "Check research gates"},
        },
        {
            "thought_summary": "Inspect RELIANCE.NS price and point-in-time news",
            "next_action": "CALL_TOOL",
            "tool_call": {"tool_name": "get_stock_snapshot", "arguments": {"symbol": "RELIANCE.NS"}, "rationale": "Latest close & ATR"},
        },
        {
            "thought_summary": "Check point-in-time PS-08 events for RELIANCE.NS",
            "next_action": "CALL_TOOL",
            "tool_call": {"tool_name": "get_news_and_events", "arguments": {"symbol": "RELIANCE.NS", "lookback_days": 14}, "rationale": "Check disclosures"},
        },
        {
            "thought_summary": "Finalize NO_TRADE honestly since PS-11 = INSUFFICIENT_EVIDENCE",
            "next_action": "FINALIZE",
            "recommended_strategy": "trend_following",
            "recommended_symbol": "RELIANCE.NS",
            "decision_intent": "NO_TRADE",
        },
    ]
    call_counter = {"i": 0}

    def mock_gemini_post(url, headers=None, json=None, timeout=30):
        idx = call_counter["i"]
        call_counter["i"] += 1
        # If explanation call (non-JSON mimeType), return grounded plain text
        gen_cfg = (json or {}).get("generationConfig", {})
        if gen_cfg.get("responseMimeType") != "application/json":
            return _mock_resp(
                200,
                {
                    "candidates": [
                        {
                            "content": {
                                "parts": [
                                    {
                                        "text": "NO_TRADE selected honestly because PS-07/PS-11 marked all strategies INSUFFICIENT_EVIDENCE. News checked for RELIANCE.NS."
                                    }
                                ]
                            }
                        }
                    ]
                },
            )
        payload = step_seq[min(idx, len(step_seq) - 1)]
        return _mock_resp(200, {"candidates": [{"content": {"parts": [{"text": json_dumps(payload)}]}}]})

    def json_dumps(d: Dict[str, Any]) -> str:
        return json.dumps(d)

    gclient = GeminiClient(GeminiConfig(enabled=True, max_retries=0), http_post_fn=mock_gemini_post)
    svc = AgentService(
        config=AgentControllerConfig(default_paper_account_id=f"ag_notrade_{tmp_path.name[:6]}"),
        gemini_client=gclient,
        broker=broker,
    )
    res = svc.run_objective(
        AgentRunRequest(
            objective="Analyze RELIANCE.NS strictly; only trade if PS-07/PS-11 passed",
            paper_account_id=f"ag_notrade_{tmp_path.name[:6]}",
            execute_paper_trade=True,
            allow_sandbox_research_trial=False,
        )
    )
    assert res.execution_mode == ExecutionModeEnum.GEMINI_AUTONOMOUS
    assert res.decision.final_action == "NO_TRADE"
    assert len(res.tool_calls) == 3
    assert "INSUFFICIENT_EVIDENCE" in res.decision.plain_language_explanation

    # Verify memory repository persisted session cleanly
    reloaded = AgentMemoryRepository().get_session_detail(res.session_id)
    assert reloaded is not None
    assert reloaded.session.final_action == "NO_TRADE"


def test_agent_full_isolated_paper_trade_with_protective_stop_journal_and_memory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    broker = _isolated_broker(tmp_path)
    acct_name = f"ag_e2e_{uuid.uuid4().hex[:8]}"

    svc = AgentService(config=AgentControllerConfig(default_paper_account_id=acct_name), broker=broker)
    res = svc.run_objective(
        AgentRunRequest(
            objective="Backtest trend_following on RELIANCE.NS vs Buy-and-Hold and place one isolated paper trade",
            paper_account_id=acct_name,
            execute_paper_trade=True,
            allow_sandbox_research_trial=True,
            preferred_strategy="trend_following",
            preferred_symbol="RELIANCE.NS",
        )
    )

    assert res.execution_mode == ExecutionModeEnum.DETERMINISTIC_FALLBACK
    assert res.decision.final_action == "PAPER_BUY"
    assert res.decision.backtest_evidence is not None
    assert res.decision.backtest_evidence.buy_and_hold_return_pct is not None
    assert res.decision.risk_evaluation is not None
    assert res.decision.risk_evaluation.approved is True
    assert res.decision.risk_evaluation.stop_loss_price is not None

    exe = res.decision.execution_summary
    assert exe is not None and exe.executed is True
    assert exe.protective_stop_order_id is not None
    assert exe.reconciled is True

    # Confirm MockBroker truly holds open protective SELL STOP_MARKET
    prot_status = ProtectiveStopCoordinator.get_protection_status(broker, svc.safety_guard.resolve_paper_account(acct_name).account_id)
    assert prot_status["is_fully_protected"] is True
    assert prot_status["positions_count"] == 1

    # Confirm follow-up memory recall references prior session
    followup = svc.run_objective(
        AgentRunRequest(
            objective="Why did you make the previous decision on RELIANCE.NS?",
            paper_account_id=acct_name,
            execute_paper_trade=False,
            parent_session_id=res.session_id,
            preferred_symbol="RELIANCE.NS",
        )
    )
    assert any(tc.tool_name == "get_prior_agent_memory" and tc.status == "SUCCESS" for tc in followup.tool_calls)
    assert res.session_id in followup.decision.plain_language_explanation


# ------------------------------------------------------------------
# 4. Regression Tests for Issues 1, 2, 3 (Reliability Audit Fixes)
# ------------------------------------------------------------------

def test_market_overview_uses_index_series(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Issue 1 fix: _tool_market_overview must read index_series (dicts) not benchmark_series."""
    from unittest.mock import MagicMock, patch
    from backend.dashboard.schemas import MarketDashboardData
    from backend.agent_controller.tool_registry import ConstrainedToolRegistry
    from backend.agent_controller.schemas import AgentPlanStep

    broker = _isolated_broker(tmp_path)
    guard = AgentSafetyGuard(broker=broker)

    fake_mkt = MarketDashboardData(
        benchmark_symbol="^NSEI",
        index_series=[{"date": "2026-11-12", "close": 23000.0, "open": 22900.0}],
    )

    registry = ConstrainedToolRegistry(
        config=AgentControllerConfig(),
        broker=broker,
        safety_guard=guard,
    )

    with patch.object(registry.reader, "get_market_overview", return_value=fake_mkt):
        from backend.agent_controller.tool_registry import EmptyInput
        result = registry._tool_market_overview(EmptyInput())

    assert result["latest_date"] == "2026-11-12"
    assert result["benchmark_close"] == 23000.0
    assert result["benchmark_name"] == "^NSEI"
    assert result["recent_bars_count"] == 1


def test_gemini_malformed_json_preamble_repair(monkeypatch: pytest.MonkeyPatch):
    """Issue 2 fix: preamble text before JSON object must be stripped cleanly."""
    from backend.agent_controller.gemini_client import _extract_json_object

    preamble_response = (
        "Sure! Here is the analysis you requested:\n\n"
        '{"thought_summary": "PS-07 eligible", "next_action": "FINALIZE", "decision_intent": "NO_TRADE"}'
    )
    result = _extract_json_object(preamble_response)
    assert result["next_action"] == "FINALIZE"
    assert result["decision_intent"] == "NO_TRADE"

    # Also works with thinking-token style preamble
    thinking_response = (
        "<think>Let me analyze the market data...</think>\n"
        '{"thought_summary": "done", "next_action": "FINALIZE"}'
    )
    result2 = _extract_json_object(thinking_response)
    assert result2["next_action"] == "FINALIZE"

    # Works when preamble response is in a Gemini REST response via generate_structured
    fake_key = "AIzaSyPreambleTestKey1234567890ABCD"
    monkeypatch.setenv("GEMINI_API_KEY", fake_key)

    def preamble_post(url, headers=None, json=None, timeout=30):
        body = {
            "candidates": [{
                "content": {
                    "parts": [{
                        "text": (
                            "Here is the structured output:\n"
                            '{"thought_summary":"Market checked","next_action":"FINALIZE",'
                            '"tool_call":null}'
                        )
                    }]
                }
            }]
        }
        return _mock_resp(200, body)

    client = GeminiClient(GeminiConfig(enabled=True, max_retries=0), http_post_fn=preamble_post)
    parsed, transport = client.generate_structured("sys", "usr", GeminiPlannerStepOutput)
    assert parsed.next_action == "FINALIZE"
    assert transport == "REST_HTTPX"


def test_plan_pending_steps_marked_skipped_on_finalize(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Issue 3 fix: after a NO_TRADE decision, all PENDING steps must be SKIPPED."""
    monkeypatch.setenv("GEMINI_API_KEY", "AIzaSySkipStepTestKey12345678901234")
    broker = _isolated_broker(tmp_path)

    # Agent with 2 steps — planner calls FINALIZE immediately (after 0 tool calls)
    # so several plan steps will remain PENDING if bug is not fixed.
    step_seq = [
        {
            "thought_summary": "Decided immediately: no data needed",
            "next_action": "FINALIZE",
            "decision_intent": "NO_TRADE",
        },
    ]
    call_counter = {"i": 0}

    def mock_post(url, headers=None, json=None, timeout=30):
        idx = call_counter["i"]
        call_counter["i"] += 1
        gen_cfg = (json or {}).get("generationConfig", {})
        if gen_cfg.get("responseMimeType") != "application/json":
            return _mock_resp(200, {
                "candidates": [{"content": {"parts": [{"text": "NO_TRADE: not enough data."}]}}]
            })
        payload = step_seq[min(idx, len(step_seq) - 1)]
        return _mock_resp(200, {"candidates": [{"content": {"parts": [{"text": json.dumps(payload)}]}}]})

    import json as _json

    def mock_post_fixed(url, headers=None, json=None, timeout=30):
        idx = call_counter["i"]
        call_counter["i"] += 1
        gen_cfg = (json or {}).get("generationConfig", {})
        if gen_cfg.get("responseMimeType") != "application/json":
            return _mock_resp(200, {
                "candidates": [{"content": {"parts": [{"text": "NO_TRADE: not enough data."}]}}]
            })
        payload = step_seq[min(idx, len(step_seq) - 1)]
        return _mock_resp(200, {"candidates": [{"content": {"parts": [{"text": _json.dumps(payload)}]}}]})

    gclient = GeminiClient(GeminiConfig(enabled=True, max_retries=0), http_post_fn=mock_post_fixed)
    acct_id = f"ag_skiptest_{tmp_path.name[:8]}"
    svc = AgentService(
        config=AgentControllerConfig(default_paper_account_id=acct_id),
        gemini_client=gclient,
        broker=broker,
    )
    res = svc.run_objective(
        AgentRunRequest(
            objective="Quick check: should we trade today?",
            paper_account_id=acct_id,
            execute_paper_trade=False,
        )
    )

    assert res.decision.final_action == "NO_TRADE"

    # All plan steps must be terminal — none should be left PENDING or RUNNING
    pending = [s for s in res.plan.steps if s.status in ("PENDING", "RUNNING")]
    assert pending == [], (
        f"Steps still PENDING after NO_TRADE finalization: {[s.title for s in pending]}"
    )
    # At least some steps must have been marked SKIPPED (the ones not executed)
    skipped = [s for s in res.plan.steps if s.status == "SKIPPED"]
    assert len(skipped) >= 1, "Expected at least one SKIPPED step after early finalization"


def test_market_research_intent_routing_and_no_paper_orders(tmp_path: Path):
    """Hotfix validation: Route stock-selection & market-watchlist questions to MARKET_RESEARCH,
    ensure structured candidate response with explicit WATCHLIST_ONLY status,
    and guarantee zero paper orders are submitted.
    """
    broker = _isolated_broker(tmp_path)
    acct_name = f"ag_mkt_{uuid.uuid4().hex[:8]}"
    svc = AgentService(
        config=AgentControllerConfig(default_paper_account_id=acct_name),
        gemini_client=GeminiClient(GeminiConfig(enabled=False)),
        broker=broker,
    )
    acc = svc.safety_guard.resolve_paper_account(acct_name, allow_create_isolated=True)
    assert acc is not None, "Failed to create isolated test account"

    test_cases = [
        "Tell me what stocks I should trade tomorrow.",
        "Best shares for tomorrow to trade",
        "Show me tomorrow's watchlist",
        "Which stocks have strong momentum?",
        "Explain why no stocks qualified",
    ]

    for query in test_cases:
        res = svc.run_objective(
            AgentRunRequest(
                objective=query,
                paper_account_id=acct_name,
                execute_paper_trade=False,
            )
        )
        assert res.intent == "MARKET_RESEARCH", f"Query '{query}' classified as {res.intent}, expected MARKET_RESEARCH"
        assert res.decision.final_action == "RESEARCH_WATCHLIST", f"Query '{query}' action {res.decision.final_action}, expected RESEARCH_WATCHLIST"
        assert res.decision.execution_summary is None or res.decision.execution_summary.executed is False

        # Zero paper orders created
        open_orders = broker.get_open_orders(acc.account_id)
        assert len(open_orders) == 0, f"Expected 0 open orders for research query '{query}', found {len(open_orders)}"
        positions = broker.get_positions(acc.account_id)
        assert len(positions) == 0, f"Expected 0 positions for research query '{query}', found {len(positions)}"

        # Structured response validation
        expl = res.decision.plain_language_explanation
        assert "WATCHLIST_ONLY" in expl or "NO_QUALIFYING_CANDIDATES" in expl
        assert "PS-07" in expl or "PS-11" in expl
        assert ".NS" in expl or "zero candidate" in expl.lower()


def test_context_aware_market_direction_and_intent_routing(tmp_path: Path):
    """Validate context-aware intent classification and specialized workflows:
    1. 'So in which direction should we trade?' -> MARKET_DIRECTION
    2. 'Are we bullish or bearish?' -> MARKET_DIRECTION
    3. 'Which stocks should we trade tomorrow?' -> MARKET_RESEARCH
    4. 'Which bullish stocks are in my watchlist?' -> WATCHLIST_QUERY
    5. 'Explain my latest trade.' -> TRADE_HISTORY
    6. 'How does QuantBench work?' -> PLATFORM_OVERVIEW
    7. 'Should we buy RELIANCE today?' -> TRADE_DECISION

    Verify that informational and research questions never create paper orders,
    and verify the 6-part MARKET_DIRECTION conversational schema.
    """
    broker = _isolated_broker(tmp_path)
    acct_name = f"ag_mkt_dir_{uuid.uuid4().hex[:8]}"
    svc = AgentService(
        config=AgentControllerConfig(default_paper_account_id=acct_name),
        gemini_client=GeminiClient(GeminiConfig(enabled=False)),
        broker=broker,
    )
    acc = svc.safety_guard.resolve_paper_account(acct_name, allow_create_isolated=True)
    assert acc is not None, "Failed to resolve test account"

    # Step A: Run an initial market research session to serve as prior conversation context
    init_res = svc.run_objective(
        AgentRunRequest(
            objective="Which stocks should we consider trading tomorrow?",
            paper_account_id=acct_name,
            execute_paper_trade=False,
        )
    )
    assert init_res.intent == "MARKET_RESEARCH"
    prior_session_id = init_res.session_id

    # Step B: Test all 7 exact required queries
    test_specs = [
        {
            "query": "So in which direction should we trade?",
            "expected_intent": "MARKET_DIRECTION",
            "expected_action": "MARKET_DIRECTION_ANALYSIS",
            "is_research": True,
            "parent_sid": prior_session_id,
            "required_snippets": [
                "### Market Bias",
                "### Preferred Direction",
                "### Why?",
                "### Strongest Watchlist Candidates",
                "### Trading Assessment",
                "### Final Recommendation",
                "WATCHLIST_ONLY",
            ],
        },
        {
            "query": "Are we bullish or bearish?",
            "expected_intent": "MARKET_DIRECTION",
            "expected_action": "MARKET_DIRECTION_ANALYSIS",
            "is_research": True,
            "parent_sid": None,
            "required_snippets": [
                "### Market Bias",
                "### Preferred Direction",
                "### Why?",
                "### Final Recommendation",
            ],
        },
        {
            "query": "Which stocks should we trade tomorrow?",
            "expected_intent": "MARKET_RESEARCH",
            "expected_action": "RESEARCH_WATCHLIST",
            "is_research": True,
            "parent_sid": None,
            "required_snippets": [
                "WATCHLIST_ONLY",
                "Candidate",
            ],
        },
        {
            "query": "Which bullish stocks are in my watchlist?",
            "expected_intent": "WATCHLIST_QUERY",
            "expected_action": "WATCHLIST_QUERY_RESULTS",
            "is_research": True,
            "parent_sid": None,
            "required_snippets": [
                "Watchlist",
                "WATCHLIST_ONLY",
            ],
        },
        {
            "query": "Explain my latest trade.",
            "expected_intent": "TRADE_HISTORY",
            "expected_action": "TRADE_EXPLANATION",
            "is_research": True,
            "parent_sid": None,
            "required_snippets": [
                "latest trade",
            ],
        },
        {
            "query": "How does QuantBench work?",
            "expected_intent": "PLATFORM_OVERVIEW",
            "expected_action": "PLATFORM_OVERVIEW_BRIEF",
            "is_research": True,
            "parent_sid": None,
            "required_snippets": [
                "QuantBench",
                "Safety",
            ],
        },
        {
            "query": "Should we buy RELIANCE today?",
            "expected_intent": "TRADE_DECISION",
            "expected_action": "NO_TRADE",  # PS-07 walk-forward honest rejection
            "is_research": False,
            "parent_sid": None,
            "required_snippets": [
                "RELIANCE",
            ],
        },
    ]

    for spec in test_specs:
        q = spec["query"]
        res = svc.run_objective(
            AgentRunRequest(
                objective=q,
                paper_account_id=acct_name,
                execute_paper_trade=False,
                parent_session_id=spec.get("parent_sid"),
            )
        )
        assert res.intent == spec["expected_intent"], f"Query '{q}' got intent '{res.intent}', expected '{spec['expected_intent']}'"
        assert res.decision.final_action == spec["expected_action"], f"Query '{q}' got action '{res.decision.final_action}', expected '{spec['expected_action']}'"

        # Verify research questions never create orders or execute trades
        if spec["is_research"]:
            assert res.decision.execution_summary is None or res.decision.execution_summary.executed is False
            open_orders = broker.get_open_orders(acc.account_id)
            assert len(open_orders) == 0, f"Informational query '{q}' created orders: {open_orders}"
            positions = broker.get_positions(acc.account_id)
            assert len(positions) == 0, f"Informational query '{q}' opened positions: {positions}"

        # Verify required conversational schema snippets
        expl = res.decision.plain_language_explanation
        for snip in spec["required_snippets"]:
            assert snip.lower() in expl.lower(), f"Query '{q}' response missing snippet '{snip}'. Response:\n{expl}"

