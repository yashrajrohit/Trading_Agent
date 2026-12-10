"""
PS-12 Dashboard Service, Caching, Integrity & Graceful Degradation Tests.
Runs strictly read-only offline in standard sandbox without modifying PS-02..PS-11 tables.
"""

from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import MagicMock

import pandas as pd
import pytest

from backend.dashboard.adapters.platform_reader import PlatformReadOnlyReader
from backend.dashboard.cache.cache_service import DashboardCacheService
from backend.dashboard.config import DashboardConfig
from backend.dashboard.schemas import MarketDashboardData
from backend.dashboard.services.dashboard_service import DashboardService
from backend.database.connection import get_db_session
from backend.database.models import (
    BacktestRunRecord,
    ExecutionResearchExperimentRecord,
    FinancialEventRecord,
    PaperAccountRecord,
    PaperOrderRecord,
    PortfolioConstructionRunRecord,
    PortfolioSnapshotRecord,
    ResearchExperimentRecord,
    Stock,
    StrategyIntelligenceExperimentRecord,
)


def _snapshot_protected_counts() -> dict[str, int]:
    with get_db_session() as db:
        baseline = (
            db.query(PaperAccountRecord)
            .filter(PaperAccountRecord.account_name == "paper_nifty50_default")
            .first()
        )
        baseline_orders = (
            db.query(PaperOrderRecord).filter(PaperOrderRecord.account_id == baseline.account_id).count()
            if baseline is not None
            else 0
        )
        return {
            "stocks": db.query(Stock).count(),
            "backtest_runs": db.query(BacktestRunRecord).count(),
            "paper_accounts": db.query(PaperAccountRecord).count(),
            "paper_orders": db.query(PaperOrderRecord).count(),
            "baseline_orders": baseline_orders,
            "portfolio_snapshots": db.query(PortfolioSnapshotRecord).count(),
            "research_experiments": db.query(ResearchExperimentRecord).count(),
            "financial_events": db.query(FinancialEventRecord).count(),
            "portfolio_construction_runs": db.query(PortfolioConstructionRunRecord).count(),
            "execution_research_experiments": db.query(ExecutionResearchExperimentRecord).count(),
            "strategy_intelligence_experiments": db.query(StrategyIntelligenceExperimentRecord).count(),
        }


def test_dashboard_overview_and_views_live_read_only():
    before = _snapshot_protected_counts()
    svc = DashboardService()

    ov, meta = svc.get_overview()
    assert meta["cache_hit"] is False
    assert ov.overall_health is not None
    assert len(ov.cards) == 8
    assert any(c.key == "ps11_verdict" and "INSUFFICIENT_EVIDENCE" in c.value for c in ov.cards)
    assert any("RESEARCH_ONLY" in w for w in ov.key_findings_warnings)

    # Second call uses bounded TTL cache
    ov2, meta2 = svc.get_overview()
    assert meta2["cache_hit"] is True
    assert ov2.cards == ov.cards

    # Market overview integrity (handles missing/inactive constituents transparently)
    mkt, _ = svc.get_market()
    assert mkt.expected_constituents == 50
    assert mkt.available_constituents >= 0

    # Watchlist / Scanner
    wl, _ = svc.get_watchlist_scanner()
    assert "selected_candidates" in wl and "rankings" in wl

    # Backtests list + detail integrity (negative returns must remain visible)
    bts, _ = svc.get_backtests()
    assert bts["total"] == before["backtest_runs"]
    if bts["items"]:
        det, _ = svc.get_backtest_detail(bts["items"][0]["backtest_id"])
        assert det is not None
        assert det["backtest_id"] == bts["items"][0]["backtest_id"]
        assert "Non-survivorship-free" in " ".join(det["limitations"])

    # Separation & Honesty across PS-03 / PS-05 / PS-06 / PS-09 / PS-10 / PS-11
    pt, _ = svc.get_paper_trading()
    assert "SIGNAL_ONLY" in pt["execution_mode_note"]
    if pt["accounts"]:
        baseline_acct = next((a for a in pt["accounts"] if a["account_name"] == "paper_nifty50_default"), pt["accounts"][0])
        assert baseline_acct["account_name"] == "paper_nifty50_default"
        assert baseline_acct["orders_count"] == before["baseline_orders"] == 0

    pf, _ = svc.get_portfolio()
    assert "strictly separated" in pf["separation_notice"].lower()
    assert len(pf["ps05_paper_snapshots"]) <= 10

    tj, _ = svc.get_trade_journal()
    assert "journal_entries_count" in tj

    ex, _ = svc.get_execution_research()
    assert ex["microstructure_limitations"]["l1_bid_ask_spread"] == "UNAVAILABLE"
    assert ex["microstructure_limitations"]["true_vwap_twap"] == "UNAVAILABLE_DISABLED"

    nw, _ = svc.get_news_events()
    assert len(nw["events"]) > 0

    si, _ = svc.get_strategy_intelligence()
    assert si["overall_conclusion"] == "INSUFFICIENT_EVIDENCE"

    after = _snapshot_protected_counts()
    assert after == before


def test_experiment_compare_and_incompatibility_warnings():
    svc = DashboardService()
    exps_payload, _ = svc.get_experiments(limit=50)
    items = exps_payload["items"]
    assert len(items) >= 2

    res = svc.compare_experiments(items[0]["experiment_id"], items[-1]["experiment_id"])
    assert res["found"] is True
    assert isinstance(res["incompatibility_warnings"], list)

    missing = svc.compare_experiments("NONEXISTENT_A", "NONEXISTENT_B")
    assert missing["found"] is False


def test_cache_ttl_stale_fallback_and_invalidation():
    cache = DashboardCacheService(max_entries=3)
    calls = {"n": 0}

    def _compute():
        calls["n"] += 1
        if calls["n"] == 2:
            raise RuntimeError("transient read error")
        return {"v": calls["n"]}

    v1, m1 = cache.get_or_compute("k1", ttl_seconds=60, compute_fn=_compute)
    assert v1 == {"v": 1} and m1["cache_hit"] is False

    # Hit inside TTL
    v1_cached, m1_cached = cache.get_or_compute("k1", ttl_seconds=60, compute_fn=_compute)
    assert v1_cached == {"v": 1} and m1_cached["cache_hit"] is True

    # Force refresh fails -> falls back to last known good cached payload cleanly
    v_stale, m_stale = cache.get_or_compute("k1", ttl_seconds=60, compute_fn=_compute, force_refresh=True)
    assert v_stale == {"v": 1} and m_stale["stale_fallback"] is True

    assert cache.invalidate("k1") == 1
    assert cache.invalidate("missing") == 0


def test_missing_files_and_empty_benchmark_graceful_degradation(tmp_path: Path):
    mock_mds = MagicMock()
    mock_mds.get_benchmark_data.return_value = pd.DataFrame()
    reader = PlatformReadOnlyReader(market_data_service=mock_mds)
    reader.reports_root = tmp_path / "no_reports"

    mkt = reader.get_market_overview()
    assert isinstance(mkt, MarketDashboardData)
    assert mkt.latest_close is None
    assert mkt.current_regime == "UNKNOWN"
    assert reader.list_reports() == []
