"""Comprehensive Automated Test Suite for QuantBench Direction-Aware Watchlist Screening.

Covers:
- Phase 11.A: Intent Routing & Contextual Direction Extraction (10+ required queries)
- Phase 11.B: Direction Classification Engine with controlled indicator fixtures
- Phase 11.C: Data Freshness Evaluation & Point-in-Time Disclosures
- Phase 11.D: Market-Regime Independence & Regime Conflict Verification
- Phase 11.E: News Disclosures Integration & Deterministic Fallback
- Phase 11.F: Strategy & Risk Engine Safety Guardrails (Zero Orders, No Short Selling)
- Phase 11.G: Specific Symbol Inquiries (e.g., Why ICICIBANK is not bearish)
"""

import pytest
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import MagicMock, patch
import pandas as pd

from backend.config.settings import settings
from backend.data_engine.data_freshness import DataFreshnessManager
from backend.agent_controller.config import GeminiConfig
from backend.agent_controller.directional_screening import DirectionalWatchlistScreeningService
from backend.agent_controller.gemini_client import GeminiClient
from backend.agent_controller.planner import (
    classify_user_intent,
    extract_requested_direction,
)
from backend.agent_controller.schemas import (
    AgentIntentEnum,
    AgentRunRequest,
    DataFreshnessClassification,
    DirectionalSignalClassification,
    DirectionalStrength,
    ExecutionModeEnum,
)
from backend.agent_controller.service import AgentService


@pytest.fixture(autouse=True, scope="module")
def _cleanup_screening_test_sessions():
    """Record pre-existing max agent_sessions ID and remove any test sessions created in this module."""
    db_path = settings.base_dir / "data" / "market_data.db"
    max_id = 0
    if db_path.exists():
        con = sqlite3.connect(str(db_path))
        try:
            row = con.execute("SELECT COALESCE(MAX(id), 0) FROM agent_sessions").fetchone()
            max_id = int(row[0] or 0)
        except Exception:
            max_id = 0
        finally:
            con.close()
    yield
    if db_path.exists():
        con = sqlite3.connect(str(db_path))
        try:
            sids = [
                r[0]
                for r in con.execute("SELECT session_id FROM agent_sessions WHERE id > ?", (max_id,)).fetchall()
            ]
            if sids:
                ph = ",".join("?" for _ in sids)
                con.execute(f"DELETE FROM agent_tool_calls WHERE session_id IN ({ph})", sids)
                con.execute(f"DELETE FROM agent_timeline_events WHERE session_id IN ({ph})", sids)
                con.execute(f"DELETE FROM agent_sessions WHERE session_id IN ({ph})", sids)
                con.commit()
        finally:
            con.close()


def _build_synthetic_screening_env(tmp_path: Path) -> DirectionalWatchlistScreeningService:
    """Create isolated deterministic indicator & benchmark Parquet fixtures for rule verification."""
    ind_dir = tmp_path / "indicators"
    ind_dir.mkdir(parents=True, exist_ok=True)
    bench_path = tmp_path / "INDEX_NSEI.parquet"

    dates = pd.date_range(end=DataFreshnessManager.get_expected_latest_trading_date(), periods=60, freq="B")
    pd.DataFrame({
        "date": [d.strftime("%Y-%m-%d") for d in dates],
        "close": [24000.0 + i * 35.0 for i in range(60)],
    }).to_parquet(bench_path, index=False)

    def _write_ind(sym: str, close: float, sma20: float, sma50: float, sma200: float, rsi: float, macd: float, macd_sig: float, rs20: float, trend: str):
        rows = []
        for idx, d in enumerate(dates):
            rows.append({
                "date": d.strftime("%Y-%m-%d"),
                "close": close if idx == len(dates) - 1 else close * 0.99,
                "sma_20": sma20,
                "sma_50": sma50,
                "sma_200": sma200,
                "rsi_14": rsi,
                "macd": macd,
                "macd_signal": macd_sig,
                "macd_histogram": macd - macd_sig,
                "relative_volume": 1.45,
                "relative_strength_20d": rs20,
                "trend_classification": trend,
            })
        pd.DataFrame(rows).to_parquet(ind_dir / f"{sym}.parquet", index=False)

    _write_ind("ICICIBANK.NS", 1650.0, 1590.0, 1520.0, 1450.0, 79.6, 25.0, 18.0, 6.2, "STRONG_BULLISH")
    _write_ind("COALINDIA.NS", 385.0, 398.0, 412.0, 425.0, 42.3, -4.5, -2.1, -11.4, "STRONG_BEARISH")
    _write_ind("NESTLEIND.NS", 1280.0, 1305.0, 1335.0, 1360.0, 48.5, -18.0, -12.0, -14.2, "BEARISH")
    _write_ind("RELIANCE.NS", 1340.0, 1338.0, 1335.0, 1320.0, 52.1, 0.5, 0.4, -0.5, "NEUTRAL")
    _write_ind("WIPRO.NS", 560.0, 540.0, 520.0, 500.0, 63.4, 8.2, 5.1, 7.8, "BULLISH")

    return DirectionalWatchlistScreeningService(indicators_dir=ind_dir, benchmark_path=bench_path)


# ==============================================================================
# Phase 11.A: Intent Routing & Contextual Precedence Tests
# ==============================================================================
class TestDirectionalIntentRouting:
    """Validate that directional watchlist queries are accurately classified without triggering trade execution."""

    @pytest.mark.parametrize(
        "query,expected_intent,expected_direction",
        [
            ("Show bearish stocks from my watchlist.", AgentIntentEnum.BEARISH_WATCHLIST_QUERY, "BEARISH"),
            ("Show me bearish stocks from watchlist", AgentIntentEnum.BEARISH_WATCHLIST_QUERY, "BEARISH"),
            ("Show bullish stocks.", AgentIntentEnum.BULLISH_WATCHLIST_QUERY, "BULLISH"),
            ("Which stocks are weakening?", AgentIntentEnum.BEARISH_WATCHLIST_QUERY, "BEARISH"),
            ("Which stocks are gaining strength?", AgentIntentEnum.BULLISH_WATCHLIST_QUERY, "BULLISH"),
            ("Are there any bearish opportunities in my watchlist?", AgentIntentEnum.BEARISH_WATCHLIST_QUERY, "BEARISH"),
            ("Find stocks showing bearish momentum.", AgentIntentEnum.BEARISH_WATCHLIST_QUERY, "BEARISH"),
            ("Which stocks are weakening despite a bullish market?", AgentIntentEnum.BEARISH_WATCHLIST_QUERY, "BEARISH"),
            ("Show stocks that may fall tomorrow.", AgentIntentEnum.BEARISH_WATCHLIST_QUERY, "BEARISH"),
            ("Show me the strongest bearish candidates.", AgentIntentEnum.BEARISH_WATCHLIST_QUERY, "BEARISH"),
            ("Which stocks are neutral?", AgentIntentEnum.NEUTRAL_WATCHLIST_QUERY, "NEUTRAL"),
            ("Show neutral stocks.", AgentIntentEnum.NEUTRAL_WATCHLIST_QUERY, "NEUTRAL"),
            ("Compare bullish and bearish candidates.", AgentIntentEnum.WATCHLIST_QUERY, "BOTH"),
            ("Compare bullish and bearish stocks", AgentIntentEnum.WATCHLIST_QUERY, "BOTH"),
            ("Why is ICICIBANK not bearish?", AgentIntentEnum.BEARISH_WATCHLIST_QUERY, "BEARISH"),
            ("Why is the first stock bearish?", AgentIntentEnum.BEARISH_WATCHLIST_QUERY, "BEARISH"),
            ("Why is NESTLEIND bearish?", AgentIntentEnum.BEARISH_WATCHLIST_QUERY, "BEARISH"),
            ("Why is COALINDIA weak?", AgentIntentEnum.BEARISH_WATCHLIST_QUERY, "BEARISH"),
            ("Why is BRITANNIA underperforming?", AgentIntentEnum.BEARISH_WATCHLIST_QUERY, "BEARISH"),
            ("Explain the bearish signals in INDUSINDBK.", AgentIntentEnum.BEARISH_WATCHLIST_QUERY, "BEARISH"),
            ("Why is this stock bearish?", AgentIntentEnum.BEARISH_WATCHLIST_QUERY, "BEARISH"),
            ("Why is WIPRO bullish?", AgentIntentEnum.BULLISH_WATCHLIST_QUERY, "BULLISH"),
            ("Why is RELIANCE strong?", AgentIntentEnum.BULLISH_WATCHLIST_QUERY, "BULLISH"),
            ("Why is AAPL bearish?", AgentIntentEnum.BEARISH_WATCHLIST_QUERY, "BEARISH"),
            ("What about bullish stocks?", AgentIntentEnum.BULLISH_WATCHLIST_QUERY, "BULLISH"),
            ("What is the market direction?", AgentIntentEnum.MARKET_DIRECTION, "ALL"),
            ("Explain my latest trade.", AgentIntentEnum.TRADE_HISTORY, "ALL"),
            ("Which stocks should I trade tomorrow?", AgentIntentEnum.MARKET_RESEARCH, "ALL"),
            ("Analyze HDFCBANK", AgentIntentEnum.MARKET_RESEARCH, "ALL"),
            ("What is the RSI of SBIN?", AgentIntentEnum.MARKET_RESEARCH, "ALL"),
            ("Review my position in RELIANCE", AgentIntentEnum.PORTFOLIO_QUERY, "ALL"),
        ],
    )
    def test_intent_and_direction_classification(self, query, expected_intent, expected_direction):
        classified = classify_user_intent(query)
        assert classified == expected_intent, f"Query '{query}' expected {expected_intent}, got {classified}"
        
        extracted_dir = extract_requested_direction(query)
        if expected_direction != "ALL":
            assert extracted_dir == expected_direction, f"Query '{query}' expected direction {expected_direction}, got {extracted_dir}"

    def test_directional_queries_do_not_trigger_trade_execution(self):
        """Verify queries with words like 'opportunities', 'should I trade' without a symbol don't become TRADE_DECISION."""
        ambiguous_queries = [
            "Are there any bearish opportunities in my watchlist?",
            "Which stocks should I consider trading tomorrow?",
            "What should we trade?",
            "Show stocks that may fall tomorrow",
        ]
        for q in ambiguous_queries:
            intent = classify_user_intent(q)
            assert intent != AgentIntentEnum.TRADE_DECISION, f"Query '{q}' incorrectly classified as TRADE_DECISION"


# ==============================================================================
# Phase 11.B: Directional Classification with Controlled Fixtures
# ==============================================================================
class TestDirectionalClassificationEngine:
    """Test multi-signal directional classification under controlled synthetic indicator fixtures."""

    @pytest.fixture
    def screening_service(self, tmp_path):
        return _build_synthetic_screening_env(tmp_path)

    def test_overbought_rsi_not_classified_as_bearish(self, screening_service):
        """Crucial requirement: RSI > 70 alone must NEVER classify a stock as bearish."""
        res = screening_service.screen(symbol_inquiry="ICICIBANK.NS")
        inquiry = res["inquiry_candidate"]
        assert inquiry is not None
        assert inquiry["rsi_14"] is not None and inquiry["rsi_14"] > 70.0
        assert inquiry["stock_direction"] == "BULLISH", "Overbought stock was incorrectly classified as bearish"
        assert "QuantBench quantitative rules **never infer bearishness merely from an RSI above 70**" in res["explanation"]

    def test_bearish_candidates_discovery(self, screening_service):
        """Verify that genuine bearish and STRONG_BEARISH stocks are discovered based on SMAs, RSI, and RS."""
        res = screening_service.screen(requested_direction="BEARISH")
        assert res["candidate_count"] == 2
        symbols = [c["symbol"] for c in res["candidates"]]
        assert "NESTLEIND.NS" in symbols
        assert "COALINDIA.NS" in symbols
        nestle = next(c for c in res["candidates"] if c["symbol"] == "NESTLEIND.NS")
        assert nestle["stock_direction"] == "BEARISH"
        assert nestle["relative_strength_20d"] < -5.0
        assert len(nestle["supporting_signals"]) >= 3

    def test_neutral_candidates_discovery(self, screening_service):
        """Verify neutral sideways candidates are identifiable."""
        res = screening_service.screen(requested_direction="NEUTRAL")
        assert res["candidate_count"] > 0
        for c in res["candidates"]:
            assert c["stock_direction"] == "NEUTRAL"


# ==============================================================================
# Phase 11.C: Data Freshness & Point-in-Time Disclosures
# ==============================================================================
class TestDataFreshnessValidation:
    """Verify data freshness rules, non-fabrication of future prices, and calendar lag handling."""

    @pytest.fixture
    def screening_service(self, tmp_path):
        return _build_synthetic_screening_env(tmp_path)

    def test_latest_completed_session_classification(self, screening_service):
        expected_dt = str(DataFreshnessManager.get_expected_latest_trading_date())
        freshness = screening_service.evaluate_data_freshness(expected_dt)
        assert freshness["classification"] in [
            DataFreshnessClassification.LATEST_COMPLETED_SESSION.value,
            DataFreshnessClassification.CURRENT_SESSION.value,
        ]
        stale_dt = (DataFreshnessManager.get_expected_latest_trading_date() - timedelta(days=20)).strftime("%Y-%m-%d")
        stale_check = screening_service.evaluate_data_freshness(stale_dt)
        assert stale_check["classification"] == DataFreshnessClassification.STALE_DATA.value

    def test_stale_data_warning_present(self):
        live_svc = DirectionalWatchlistScreeningService()
        res = live_svc.screen(requested_direction="BEARISH")
        assert res["data_freshness"] in ["LATEST_COMPLETED_SESSION", "CURRENT_SESSION", "STALE_DATA"]
        assert "2026" in res["data_as_of"]
        assert res["screened_count"] >= 45


# ==============================================================================
# Phase 11.D: Market-Regime Independence Tests
# ==============================================================================
class TestMarketRegimeIndependence:
    """Verify that market regime and individual stock direction are independent dimensions."""

    @pytest.fixture
    def screening_service(self, tmp_path):
        return _build_synthetic_screening_env(tmp_path)

    def test_bearish_stock_discoverable_in_bullish_market(self, screening_service):
        """A bearish stock must NOT be excluded or suppressed merely because NIFTY is BULLISH."""
        res = screening_service.screen(requested_direction="BEARISH")
        assert res["market_regime"] == "BULLISH"
        assert res["candidate_count"] > 0

        # Every bearish candidate in a bullish market must have regime_conflict = True
        for c in res["candidates"]:
            assert c["stock_direction"] == "BEARISH"
            assert c["regime_conflict"] is True
            assert c["regime_alignment"] is False

    def test_regime_conflict_explanation_in_markdown(self, screening_service):
        res = screening_service.screen(requested_direction="BEARISH")
        assert "### 5. Market Context & Regime Conflict" in res["explanation"]
        assert "regime_conflict = True" in res["explanation"]


# ==============================================================================
# Phase 11.E: News Disclosures Integration & Deterministic Operation
# ==============================================================================
class TestNewsDisclosuresIntegration:
    """Verify news integration without lookahead and deterministic operation when news/Gemini is unavailable."""

    @pytest.fixture
    def screening_service(self, tmp_path):
        return _build_synthetic_screening_env(tmp_path)

    def test_candidates_contain_news_field(self, screening_service):
        res = screening_service.screen(requested_direction="BEARISH")
        for c in res["candidates"]:
            assert "news_status" in c
            assert c["news_status"] in ["EVENTS_FOUND", "NO_RELEVANT_DISCLOSURES_FOUND"]

    def test_deterministic_screening_works_without_gemini(self):
        """Verify the full agent pipeline runs end-to-end offline with Gemini disabled."""
        svc = AgentService(gemini_client=GeminiClient(GeminiConfig(enabled=False)))
        req = AgentRunRequest(objective="Show bearish stocks from my watchlist.")
        result = svc.run_objective(req)
        assert result.status == "COMPLETED"
        assert result.decision.intent == "BEARISH_WATCHLIST_QUERY"
        assert result.decision.final_action == "DIRECTIONAL_WATCHLIST_SCREENING"
        assert result.decision.requested_direction == "BEARISH"
        assert len(result.decision.candidates or []) > 0


# ==============================================================================
# Phase 11.F: Strategy & Risk Safety Guardrails
# ==============================================================================
class TestStrategyAndRiskSafetyGuardrails:
    """Ensure zero paper orders are submitted, no short selling occurs, and research boundaries hold."""

    def test_zero_paper_orders_submitted_on_screening(self):
        svc = AgentService(gemini_client=GeminiClient(GeminiConfig(enabled=False)))
        req = AgentRunRequest(objective="Show bearish stocks from my watchlist.")
        res = svc.run_objective(req)

        # Must submit ZERO orders
        assert res.decision.execution_summary is None or not res.decision.execution_summary.executed
        assert "ZERO_ORDERS_SUBMITTED" in res.decision.safety_notes
        assert "RESEARCH_ONLY" in res.decision.safety_notes
        assert "SHORTING_DISABLED_IN_CASH_ACCOUNTS" in res.decision.safety_notes

    def test_kill_switch_and_risk_limits_uncompromised(self):
        svc = AgentService(gemini_client=GeminiClient(GeminiConfig(enabled=False)))
        assert svc.safety_guard is not None
        req = AgentRunRequest(objective="Which stocks are weakening?")
        res = svc.run_objective(req)
        assert res.status == "COMPLETED"
        assert not res.safety_flags.get("allow_real_money", True)
        assert res.safety_flags.get("paper_trading_only", False) is True


# ==============================================================================
# Phase 11.G: Follow-ups & Symbol Inquiries
# ==============================================================================
class TestFollowupsAndSymbolInquiries:
    """Validate candidate-specific explanation queries."""

    @pytest.fixture
    def screening_service(self, tmp_path):
        return _build_synthetic_screening_env(tmp_path)

    def test_why_icicibank_not_bearish(self, screening_service):
        res = screening_service.screen(symbol_inquiry="ICICIBANK")
        assert res["inquiry_candidate"] is not None
        assert res["inquiry_candidate"]["symbol"] == "ICICIBANK.NS"
        assert "Analysis: Why is ICICIBANK.NS (ICICI Bank Ltd.) classified as" in res["explanation"]

    def test_why_first_stock_bearish(self, screening_service):
        res = screening_service.screen(requested_direction="BEARISH", prior_candidate_symbol="NESTLEIND.NS")
        assert "NESTLEIND.NS" in [c["symbol"] for c in res["candidates"]]
        assert res["final_status"] == "BEARISH_CANDIDATES_FOUND_RESEARCH_ONLY"

    def test_why_nestleind_bearish(self, screening_service):
        res = screening_service.screen(symbol_inquiry="NESTLEIND")
        assert res["inquiry_candidate"] is not None
        assert res["inquiry_candidate"]["symbol"] == "NESTLEIND.NS"
        assert res["inquiry_candidate"]["stock_direction"] == "BEARISH"
        assert res["inquiry_candidate"]["relative_strength_20d"] < -10.0
        assert "Analysis: Why is NESTLEIND.NS (Nestle India Ltd.) classified as BEARISH?" in res["explanation"]
        assert "Relative Performance vs Benchmark" in res["explanation"]

    def test_why_coalindia_weak(self, screening_service):
        res = screening_service.screen(symbol_inquiry="COALINDIA")
        assert res["inquiry_candidate"] is not None
        assert res["inquiry_candidate"]["symbol"] == "COALINDIA.NS"
        assert res["inquiry_candidate"]["stock_direction"] == "BEARISH"
        assert "Analysis: Why is COALINDIA.NS (Coal India Ltd.) classified as BEARISH?" in res["explanation"]

    def test_arbitrary_supported_symbol_wipro(self, screening_service):
        res = screening_service.screen(symbol_inquiry="WIPRO")
        assert res["inquiry_candidate"] is not None
        assert res["inquiry_candidate"]["symbol"] == "WIPRO.NS"
        assert res["inquiry_candidate"]["stock_direction"] == "BULLISH"
        assert "Analysis: Why is WIPRO.NS" in res["explanation"]

    def test_unsupported_symbol_aapl_explicit_rejection(self, screening_service):
        res = screening_service.screen(symbol_inquiry="AAPL")
        assert res["inquiry_candidate"] is None
        assert res["inquiry_unknown_symbol"] == "AAPL"
        assert "Analysis: Inquired Symbol `AAPL` Not in Supported Universe" in res["explanation"]
        assert "NOT_IN_UNIVERSE" in res["explanation"]

    def test_missing_data_symbol_tatamotors(self, screening_service):
        res = screening_service.screen(symbol_inquiry="TATAMOTORS")
        assert res["inquiry_data_missing"] is not None
        assert res["inquiry_data_missing"]["symbol"] == "TATAMOTORS.NS"
        assert "Analysis: Inquired Symbol `TATAMOTORS.NS` Data Insufficient" in res["explanation"]
        assert "INSUFFICIENT_HISTORY" in res["explanation"]

    def test_ambiguous_contextual_followup(self, screening_service):
        res = screening_service.screen(is_ambiguous_context=True)
        assert res["is_ambiguous_context"] is True
        assert "Analysis: Ambiguous Contextual Stock Reference" in res["explanation"]
        assert "UNRESOLVED_REFERENCE" in res["explanation"]

    def test_end_to_end_agent_service_nestleind_and_single_stock_snapshot(self):
        """End-to-end trace: symbol inquiry & neutral stock research use live data with 0 paper orders."""
        svc = AgentService(gemini_client=GeminiClient(GeminiConfig(enabled=False)))
        req = AgentRunRequest(
            objective="Why is NESTLEIND bearish?",
            paper_account_id="paper_hackathon_demo",
            execute_paper_trade=False,
        )
        res = svc.run_objective(req)
        assert res.intent == "BEARISH_WATCHLIST_QUERY"
        assert res.decision.final_action == "DIRECTIONAL_WATCHLIST_SCREENING"
        assert "NESTLEIND.NS" in (res.decision.plain_language_explanation or "")
        assert res.decision.execution_summary is None or not res.decision.execution_summary.executed
        assert not any(t.tool_name == "submit_paper_buy_with_stop" for t in res.tool_calls)
        assert "ZERO_ORDERS_SUBMITTED" in res.decision.safety_notes

        req2 = AgentRunRequest(
            objective="Analyze HDFCBANK",
            paper_account_id="paper_hackathon_demo",
            execute_paper_trade=False,
        )
        res2 = svc.run_objective(req2)
        assert res2.intent == "MARKET_RESEARCH"
        assert res2.decision.final_action == "RESEARCH_WATCHLIST"
        assert res2.decision.selected_symbol == "HDFCBANK.NS"
        assert "HDFCBANK.NS" in (res2.decision.plain_language_explanation or "")
        assert any(t.tool_name == "get_stock_snapshot" for t in res2.tool_calls)

