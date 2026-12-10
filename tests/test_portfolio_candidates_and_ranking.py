"""
PS-09 Tests: Candidate Aggregation, Validation, Multi-Strategy Consolidation,
Point-in-Time Event Risk, Missing-Metadata Honesty & Explainable Signal Ranking.
"""

from contextlib import contextmanager
from pathlib import Path
import numpy as np
import pandas as pd
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from backend.database.models import Base, Stock
from backend.news_intelligence.enums import (
    EventType,
    ImportanceLevel,
    NoveltyLevel,
    SentimentLabel,
    SourceOfficialTier,
    TimestampQuality,
)
from backend.news_intelligence.schemas import (
    ImportanceOutput,
    NoveltyOutput,
    SentimentOutput,
    StructuredFinancialEvent,
)
from backend.event_risk_research.policies.point_in_time import PointInTimeEventFilter
from backend.portfolio_construction import (
    CandidateEligibilityStatus,
    CandidateRejectionReason,
    DuplicateHandlingRule,
    PortfolioCandidate,
    PortfolioConstructionConfig,
    PortfolioConstructionService,
)
from backend.portfolio_construction.candidates.candidate_aggregator import CandidateAggregator
from backend.portfolio_construction.ranking.signal_ranker import SignalRanker
from backend.risk.risk_service import RiskService
from backend.strategy.schemas.signal_schema import TradeDirection
from backend.strategy.schemas.trade_plan_schema import PlanStatus, TradePlan


def _make_ohlcv(start="2026-01-01", periods=80, start_price=1000.0, slope=2.0, volume=500_000.0):
    dates = pd.bdate_range(start, periods=periods)
    closes = [start_price + i * slope + (2.0 * np.sin(i / 3.0)) for i in range(len(dates))]
    return pd.DataFrame(
        {
            "date": [d.strftime("%Y-%m-%d") for d in dates],
            "open": closes,
            "high": [c * 1.01 for c in closes],
            "low": [c * 0.99 for c in closes],
            "close": closes,
            "volume": [volume] * len(dates),
        }
    )


class _StubMarketData:
    def __init__(self, stale_sym: str = "STALE.NS"):
        self.stale_sym = stale_sym
        self.frames = {
            "RELIANCE.NS": _make_ohlcv(start_price=1400.0, slope=3.0),
            "TCS.NS": _make_ohlcv(start_price=3500.0, slope=4.0),
            "HDFCBANK.NS": _make_ohlcv(start_price=1600.0, slope=1.5),
            stale_sym: _make_ohlcv(periods=20, start_price=500.0),  # ends way before 2026-06-01!
        }

    def get_active_symbols(self):
        return ["RELIANCE.NS", "TCS.NS", "HDFCBANK.NS"]

    def get_constituents(self, index_name=None):
        return []

    def get_historical_prices(self, symbol: str, start_date=None, end_date=None):
        return self.frames.get(symbol, pd.DataFrame()).copy()

    def get_multiple_historical_prices(self, symbols, end_date=None):
        return {s: self.get_historical_prices(s) for s in symbols}

    def get_benchmark_data(self, start_date=None, end_date=None):
        return self.frames["RELIANCE.NS"].copy()


@pytest.fixture()
def isolated_ps09_db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    db_file = tmp_path / "ps09_cands.db"
    test_engine = create_engine(f"sqlite:///{db_file.as_posix()}", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=test_engine)
    TestSession = sessionmaker(autocommit=False, autoflush=False, bind=test_engine)

    @contextmanager
    def _sess():
        s = TestSession()
        try:
            yield s
            s.commit()
        except Exception:
            s.rollback()
            raise
        finally:
            s.close()

    import backend.database.connection as db_conn
    import backend.portfolio_construction.candidates.candidate_adapter as adp_mod
    import backend.portfolio_construction.persistence.repository as repo_mod

    for m in (db_conn, adp_mod, repo_mod):
        monkeypatch.setattr(m, "get_db_session", _sess)
    monkeypatch.setattr(db_conn, "engine", test_engine)
    monkeypatch.setattr(db_conn, "SessionLocal", TestSession)

    with _sess() as db:
        db.add(Stock(symbol="RELIANCE.NS", nse_symbol="RELIANCE", company_name="Reliance", sector=None, industry="Oil & Gas"))
        db.add(Stock(symbol="TCS.NS", nse_symbol="TCS", company_name="TCS", sector=None, industry="IT Services"))
        db.add(Stock(symbol="HDFCBANK.NS", nse_symbol="HDFCBANK", company_name="HDFC Bank", sector=None, industry="Financial Services"))
    yield tmp_path
    test_engine.dispose()


def test_candidate_aggregation_validation_duplicates_conflicts_and_ranking(isolated_ps09_db):
    mds = _StubMarketData()
    cfg = PortfolioConstructionConfig()
    cfg.candidates.restricted_symbols = ["RESTRICTED.NS"]
    cfg.event_risk.enabled = True
    cfg.event_risk.policy_id = "POL_B_EARNINGS_WINDOW"

    # Event occurring at 2026-04-15 10:00 UTC (before 10:30 UTC cutoff -> triggers restriction penalty on RELIANCE!)
    # Event occurring at 2026-04-16 10:00 UTC (FUTURE -> must NOT leak into 2026-04-15 decision!)
    def _mk_evt(ev_id: str, sym: str, ts_utc: str, imp: float) -> StructuredFinancialEvent:
        return StructuredFinancialEvent(
            event_id=ev_id,
            event_type=EventType.RESULTS_ANNOUNCEMENT,
            event_description=f"{sym} Q4 Financial Results",
            primary_symbol=sym,
            primary_nse_symbol=sym.replace(".NS", ""),
            source_id="nse_corporate_announcements",
            source_official_tier=SourceOfficialTier.OFFICIAL,
            source_article_ids=[f"ART_{ev_id}"],
            published_at_utc=ts_utc,
            available_at_utc=ts_utc,
            ingested_at_utc=ts_utc,
            processed_at_utc=ts_utc,
            timestamp_quality=TimestampQuality.HIGH,
            sentiment=SentimentOutput(sentiment_label=SentimentLabel.NEUTRAL, confidence=0.8, method="DET", model_version="v1", processed_at_utc=ts_utc),
            importance=ImportanceOutput(importance_score=imp, importance_level=ImportanceLevel.HIGH, confidence=0.9, scoring_version="v1"),
            novelty=NoveltyOutput(novelty_score=90.0, novelty_level=NoveltyLevel.NEW_EVENT, similarity_to_prior=0.0, reason="New", novelty_version="v1"),
            entity_confidence=0.95,
            classification_confidence=0.90,
            source_reliability=0.98,
            classification_version="v1",
            processing_version="v1",
            created_at_utc=ts_utc,
            updated_at_utc=ts_utc,
        )

    pit_ev = PointInTimeEventFilter(
        preloaded_events=[
            _mk_evt("EVT_REL_EARN", "RELIANCE.NS", "2026-04-15T09:00:00+00:00", 75.0),
            _mk_evt("EVT_TCS_FUTURE", "TCS.NS", "2026-04-16T10:00:00+00:00", 80.0),
        ]
    )

    pc = PortfolioConstructionService(config=cfg, market_data_service=mds, risk_service=RiskService(persist_kill_switch=False))
    agg = CandidateAggregator(config=cfg, market_data_service=mds, risk_service=RiskService(persist_kill_switch=False), pit_event_filter=pit_ev)

    dec_date = "2026-04-15"
    tp1 = TradePlan(
        trade_plan_id="TP_1", signal_id="S1", watchlist_id="WL1", symbol="RELIANCE.NS",
        sector=None, sector_is_missing=True, strategy_id="trend_following", strategy_name="Trend",
        strategy_version="v1", direction=TradeDirection.LONG, reference_price=1550.0,
        entry_price=1550.0, stop_loss=1480.0, target_price=1700.0, risk_per_share=70.0,
        reward_risk_ratio=2.14, market_regime="BULLISH", signal_strength=82.0, confidence=0.80,
        created_at="2026-04-15T10:30:00+00:00", trading_date=dec_date, strategy_config_hash="h", plan_status=PlanStatus.VALID,
    )
    tp2_dup = tp1.model_copy(update={"trade_plan_id": "TP_2", "signal_id": "S2", "strategy_id": "momentum", "confidence": 0.65})
    tp3_tcs = tp1.model_copy(update={"trade_plan_id": "TP_3", "signal_id": "S3", "symbol": "TCS.NS", "entry_price": 3600.0, "stop_loss": 3450.0, "target_price": 3950.0, "confidence": 0.85})

    cands = [
        pc.adapter.from_trade_plan(tp1),
        pc.adapter.from_trade_plan(tp2_dup),
        pc.adapter.from_trade_plan(tp3_tcs),
        # Invalid candidates
        PortfolioCandidate(candidate_id="BAD_SHORT", symbol="HDFCBANK.NS", nse_symbol="HDFCBANK", strategy_id="s", signal_id="x1", decision_date=dec_date, decision_timestamp_utc=f"{dec_date}T10:30:00+00:00", direction="SHORT", entry_price=1600.0, stop_loss=1650.0),
        PortfolioCandidate(candidate_id="BAD_NO_SL", symbol="HDFCBANK.NS", nse_symbol="HDFCBANK", strategy_id="s", signal_id="x2", decision_date=dec_date, decision_timestamp_utc=f"{dec_date}T10:30:00+00:00", direction="LONG", entry_price=1600.0, stop_loss=None),
        PortfolioCandidate(candidate_id="BAD_STALE", symbol="STALE.NS", nse_symbol="STALE", strategy_id="s", signal_id="x3", decision_date=dec_date, decision_timestamp_utc=f"{dec_date}T10:30:00+00:00", direction="LONG", entry_price=520.0, stop_loss=490.0),
        PortfolioCandidate(candidate_id="BAD_REST", symbol="RESTRICTED.NS", nse_symbol="RESTRICTED", strategy_id="s", signal_id="x4", decision_date=dec_date, decision_timestamp_utc=f"{dec_date}T10:30:00+00:00", direction="LONG", entry_price=200.0, stop_loss=185.0),
    ]

    rep = agg.aggregate(cands, decision_date=dec_date, price_map=mds.frames)
    assert rep.total_raw_candidates == 7
    assert rep.duplicate_signals_merged == 1
    assert rep.rejected_count == 4

    rel = next(c for c in rep.candidates if c.symbol == "RELIANCE.NS" and c.eligibility_status != CandidateEligibilityStatus.REJECTED)
    tcs = next(c for c in rep.candidates if c.symbol == "TCS.NS")
    assert set(rel.consolidated_strategy_ids) == {"trend_following", "momentum"}
    assert rel.sector_is_missing is True
    assert rel.industry == "Oil & Gas"
    # Event-risk check: RELIANCE triggered past event; TCS future event did NOT leak!
    assert rel.event_risk_status == "RESTRICT"
    assert rel.event_risk_penalty == 15.0
    assert tcs.event_risk_status == "ALLOW"
    assert tcs.event_risk_penalty == 0.0

    # Verify explainable ranking places TCS #1 ahead of penalized RELIANCE
    ranked = SignalRanker(cfg).rank_candidates(rep.candidates)
    assert len(ranked) == 2
    assert ranked[0].symbol == "TCS.NS"
    assert ranked[1].symbol == "RELIANCE.NS"
    assert ranked[1].penalties["event_risk_penalty"] == 15.0
    assert "strategy_quality" in ranked[0].missing_inputs
