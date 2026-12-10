"""
Historical Disclosure Data Quality, Session Alignment & Eligibility Auditor (PS-08A Phase 2).
Validates entity resolution, timestamp quality, Asia/Kolkata market-session alignment,
OHLCV & ^NSEI completeness, and survivorship limitations before research experiments run.
"""

import uuid
from datetime import datetime, timezone
from typing import Dict, List, Optional, Tuple

from backend.backtesting.data.historical_universe import HistoricalUniverseProvider
from backend.data_engine.data_service import MarketDataService
from backend.event_risk_research.enums import MarketSessionAlignment, UniverseBackfillMode
from backend.event_risk_research.persistence.repository import EventRiskRepository
from backend.event_risk_research.schemas import HistoricalDisclosureQualityAudit
from backend.news_intelligence.enums import (
    DatasetEligibilityStatus,
    EntityType,
    TimestampQuality,
)
from backend.news_intelligence.normalization.timestamp_normalizer import (
    IST_TZ,
    parse_timestamp_to_utc,
)
from backend.news_intelligence.repositories.news_repository import NewsIntelligenceRepository
from backend.news_intelligence.schemas import StructuredFinancialEvent
from backend.utils.helpers import MARKET_CLOSE_TIME, MARKET_OPEN_TIME, is_trading_day


class HistoricalDisclosureQualityService:
    """Evaluates disclosure quality, session alignment, and market-data eligibility."""

    def __init__(
        self,
        market_data_service: Optional[MarketDataService] = None,
        news_repository: Optional[NewsIntelligenceRepository] = None,
        err_repository: Optional[EventRiskRepository] = None,
    ):
        self.mds = market_data_service or MarketDataService()
        self.news_repo = news_repository or NewsIntelligenceRepository()
        self.err_repo = err_repository or EventRiskRepository()

    @staticmethod
    def _next_trading_day(d_str: str, trading_dates: Optional[List[str]]) -> Optional[str]:
        if not trading_dates:
            return None
        for dt_s in sorted(trading_dates):
            if dt_s > d_str:
                return dt_s
        return None

    @staticmethod
    def classify_session_alignment(
        available_at_utc: str,
        trading_dates: Optional[List[str]] = None,
    ) -> Tuple[MarketSessionAlignment, Optional[str]]:
        """
        Determine market session alignment in Asia/Kolkata and the first eligible
        daily OHLCV session after `available_at_utc`.
        """
        utc_dt, _ = parse_timestamp_to_utc(available_at_utc)
        if utc_dt is None:
            return MarketSessionAlignment.UNVERIFIED_SESSION, None

        ist_dt = utc_dt.astimezone(IST_TZ)
        d_obj = ist_dt.date()
        d_str = d_obj.strftime("%Y-%m-%d")
        t_obj = ist_dt.time()

        if not is_trading_day(d_obj):
            align = MarketSessionAlignment.NON_TRADING_DAY
            nxt = HistoricalDisclosureQualityService._next_trading_day(d_str, trading_dates)
            return align, nxt

        if t_obj < MARKET_OPEN_TIME:
            # Available before 09:15 IST -> eligible on that same trading session
            return MarketSessionAlignment.PRE_MARKET, d_str
        elif t_obj < MARKET_CLOSE_TIME:
            # Disseminated intraday (09:15..15:30 IST): daily bars cannot confirm intraday fill sequencing
            return MarketSessionAlignment.DURING_MARKET, d_str
        else:
            # Disseminated >= 15:30 IST -> first reaction session is the NEXT trading day
            align = MarketSessionAlignment.POST_MARKET
            nxt = HistoricalDisclosureQualityService._next_trading_day(d_str, trading_dates)
            return align, nxt

    def run_quality_audit(
        self,
        start_date: str,
        end_date: str,
        universe: str = "NIFTY_50",
        universe_mode: UniverseBackfillMode = UniverseBackfillMode.CURRENT_NIFTY50_BACKFILL,
        require_media_news: bool = False,
        min_events: int = 5,
        persist: bool = True,
    ) -> HistoricalDisclosureQualityAudit:
        now_utc = datetime.now(timezone.utc).isoformat()
        audit_id = f"DQA_{uuid.uuid4().hex[:10].upper()}"
        events: List[StructuredFinancialEvent] = self.news_repo.query_events(
            start_utc=f"{start_date}T00:00:00+00:00",
            end_utc=f"{end_date}T23:59:59+00:00",
            limit=5000,
        )

        bench_df = self.mds.get_benchmark_data()
        bench_ok = bench_df is not None and not bench_df.empty
        trading_dates = (
            sorted(bench_df["date"].astype(str).str[:10].unique().tolist())
            if bench_ok
            else []
        )

        # Cache per-symbol OHLCV availability
        ohlcv_cache: Dict[str, Tuple[bool, Optional[str], Optional[str]]] = {}

        unresolved_cnt = 0
        ambiguous_cnt = 0
        high_ts_cnt = 0
        unverified_ts_cnt = 0
        missing_ohlcv_cnt = 0
        eligible_cnt = 0
        session_counts: Dict[str, int] = {}

        for ev in events:
            ev_ok = True
            if not ev.primary_symbol:
                if any(e.entity_type.value == "AMBIGUOUS_ENTITY" for e in ev.entities):
                    ambiguous_cnt += 1
                else:
                    unresolved_cnt += 1
                ev_ok = False
            else:
                sym = ev.primary_symbol
                if sym not in ohlcv_cache:
                    df = self.mds.get_historical_prices(sym)
                    if df is None or df.empty:
                        ohlcv_cache[sym] = (False, None, None)
                    else:
                        ds = df["date"].astype(str).str[:10]
                        ohlcv_cache[sym] = (True, str(ds.min()), str(ds.max()))
                has_df, d_min, d_max = ohlcv_cache[sym]
                ev_d = ev.available_at_utc[:10]
                if not has_df or (d_min and ev_d < d_min) or (d_max and ev_d > d_max):
                    missing_ohlcv_cnt += 1
                    ev_ok = False

            if ev.timestamp_quality in {TimestampQuality.HIGH, TimestampQuality.MEDIUM}:
                high_ts_cnt += 1
            else:
                unverified_ts_cnt += 1
                ev_ok = False

            align, _ = self.classify_session_alignment(ev.available_at_utc, trading_dates=trading_dates)
            session_counts[align.value] = session_counts.get(align.value, 0) + 1
            if align == MarketSessionAlignment.UNVERIFIED_SESSION:
                ev_ok = False

            if ev_ok:
                eligible_cnt += 1

        pit = HistoricalUniverseProvider(universe=universe, market_data_service=self.mds)
        pit.get_all_candidate_symbols_for_range(start_date, end_date)
        surv_free = bool(
            universe_mode == UniverseBackfillMode.POINT_IN_TIME_NIFTY50 and pit.is_survivorship_bias_free
        )

        blocking: List[str] = []
        limitations: List[str] = []
        remediations: List[str] = []

        if not bench_ok:
            blocking.append("MISSING_BENCHMARK_OHLCV")
            remediations.append("Run benchmark refresh (`python main.py --task update-prices`).")
        if eligible_cnt < min_events:
            blocking.append(f"INSUFFICIENT_EVENT_SAMPLE ({eligible_cnt} < {min_events})")
            remediations.append("Run historical NSE disclosure backfill across wider symbols/dates.")
        if require_media_news:
            blocking.append("HISTORICAL_MEDIA_UNAVAILABLE")

        if not surv_free:
            limitations.append("CURRENT_UNIVERSE_SURVIVORSHIP_BIAS: Historical index membership falls back to current constituents.")
        if session_counts.get(MarketSessionAlignment.DURING_MARKET.value, 0) > 0:
            limitations.append("DAILY_BAR_INTRADAY_UNCERTAINTY: Some announcements occurred during 09:15-15:30 IST; daily OHLCV cannot resolve intraday timing.")
        if unresolved_cnt > 0 or ambiguous_cnt > 0:
            limitations.append(f"ENTITY_RESOLUTION_GAPS: {unresolved_cnt} unresolved and {ambiguous_cnt} ambiguous disclosures excluded cleanly.")
        if unverified_ts_cnt > 0:
            limitations.append(f"UNVERIFIED_TIMESTAMP: {unverified_ts_cnt} items lacked high/medium publication timestamps.")

        if blocking:
            elig = DatasetEligibilityStatus.INELIGIBLE
        elif limitations or missing_ohlcv_cnt > 0:
            elig = DatasetEligibilityStatus.ELIGIBLE_WITH_LIMITATIONS
        else:
            elig = DatasetEligibilityStatus.ELIGIBLE

        audit = HistoricalDisclosureQualityAudit(
            audit_id=audit_id,
            universe_mode=universe_mode,
            start_date=start_date,
            end_date=end_date,
            eligibility_status=elig,
            is_survivorship_bias_free=surv_free,
            total_events_audited=len(events),
            eligible_events_count=eligible_cnt,
            unresolved_entities_count=unresolved_cnt,
            ambiguous_entities_count=ambiguous_cnt,
            high_ts_quality_count=high_ts_cnt,
            unverified_ts_count=unverified_ts_cnt,
            missing_ohlcv_count=missing_ohlcv_cnt,
            missing_benchmark_count=0 if bench_ok else 1,
            session_alignment_counts=session_counts,
            blocking_reasons=blocking,
            limitations=limitations,
            remediations=remediations,
            created_at_utc=now_utc,
        )
        if persist:
            self.err_repo.save_quality_audit(audit)
        return audit
