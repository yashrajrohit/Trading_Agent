"""
Deterministic Historical Event-Study Dataset Builder for PS-08A (Phase 3).
Computes multi-horizon simple & abnormal returns (0D, 1D, 2D, 3D, 5D, 10D, 20D),
pre-event volatility baseline & change ratio, volume ratio, MAE/MFE, point-in-time market regime,
and explicit overlapping-event tracking reusing PS-02 OHLCV + ^NSEI benchmark.
"""

from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

import pandas as pd

from backend.backtesting.data.historical_universe import HistoricalUniverseProvider
from backend.data_engine.data_service import MarketDataService
from backend.event_risk_research.config import EventRiskResearchConfig
from backend.event_risk_research.enums import MarketSessionAlignment, UniverseBackfillMode
from backend.event_risk_research.quality.historical_quality import HistoricalDisclosureQualityService
from backend.event_risk_research.schemas import EventStudyDatasetItem
from backend.news_intelligence.enums import DatasetEligibilityStatus, TimestampQuality
from backend.news_intelligence.normalization.timestamp_normalizer import IST_TZ, parse_timestamp_to_utc
from backend.news_intelligence.repositories.news_repository import NewsIntelligenceRepository
from backend.news_intelligence.schemas import ResearchEventDatasetManifest, StructuredFinancialEvent
from backend.news_intelligence.utils.hashing import canonical_hash
from backend.watchlist.market_regime import MarketRegimeDetector


_HORIZON_OFFSETS: Dict[str, int] = {
    "0D": 0,
    "1D": 1,
    "2D": 2,
    "3D": 3,
    "5D": 5,
    "10D": 10,
    "20D": 20,
}


class HistoricalEventDatasetService:
    """Constructs immutable, reproducible event-study datasets with overlap & regime labels."""

    def __init__(
        self,
        config: Optional[EventRiskResearchConfig] = None,
        market_data_service: Optional[MarketDataService] = None,
        news_repository: Optional[NewsIntelligenceRepository] = None,
    ):
        self.config = config or EventRiskResearchConfig()
        self.mds = market_data_service or MarketDataService()
        self.news_repo = news_repository or NewsIntelligenceRepository()
        self.quality_svc = HistoricalDisclosureQualityService(
            market_data_service=self.mds,
            news_repository=self.news_repo,
        )
        self.regime_detector = MarketRegimeDetector()

    def build_event_study_dataset(
        self,
        start_date: str,
        end_date: str,
        universe_mode: UniverseBackfillMode = UniverseBackfillMode.CURRENT_NIFTY50_BACKFILL,
        require_official_only: bool = True,
        persist_manifest: bool = True,
    ) -> Tuple[ResearchEventDatasetManifest, List[EventStudyDatasetItem]]:
        now_utc = datetime.now(timezone.utc).isoformat()
        events: List[StructuredFinancialEvent] = self.news_repo.query_events(
            start_utc=f"{start_date}T00:00:00+00:00",
            end_utc=f"{end_date}T23:59:59+00:00",
            limit=5000,
        )
        if require_official_only:
            events = [e for e in events if e.source_official_tier.value == "OFFICIAL"]

        events.sort(key=lambda e: (e.available_at_utc, e.event_id))

        bench_df = self.mds.get_benchmark_data()
        bench_ok = bench_df is not None and not bench_df.empty
        bench_map: Dict[str, float] = {}
        trading_dates: List[str] = []
        if bench_ok:
            bench_df = bench_df.sort_values("date").reset_index(drop=True)
            bench_df["date_str"] = bench_df["date"].astype(str).str[:10]
            bench_map = dict(zip(bench_df["date_str"], bench_df["close"]))
            trading_dates = bench_df["date_str"].tolist()

        price_cache: Dict[str, pd.DataFrame] = {}
        regime_cache: Dict[str, str] = {}

        # Index events per symbol for same-company overlap detection
        sym_event_dates: Dict[str, List[Tuple[str, Any]]] = {}
        for e in events:
            if e.primary_symbol:
                dt_obj, _ = parse_timestamp_to_utc(e.available_at_utc)
                if dt_obj:
                    sym_event_dates.setdefault(e.primary_symbol, []).append((e.event_id, dt_obj))

        items: List[EventStudyDatasetItem] = []
        ev_type_counts: Dict[str, int] = {}
        src_counts: Dict[str, int] = {}
        syms_covered = set()
        missing_ohlcv = 0

        for ev in events:
            if not ev.primary_symbol:
                continue
            sym = ev.primary_symbol
            if sym not in price_cache:
                df = self.mds.get_historical_prices(sym)
                if df is not None and not df.empty:
                    df = df.sort_values("date").reset_index(drop=True)
                    df["date_str"] = df["date"].astype(str).str[:10]
                    price_cache[sym] = df
                else:
                    price_cache[sym] = pd.DataFrame()
            p_df = price_cache[sym]

            align, first_sess = HistoricalDisclosureQualityService.classify_session_alignment(
                ev.available_at_utc, trading_dates=trading_dates
            )
            warnings: List[str] = []
            eligible = True
            if ev.timestamp_quality not in {TimestampQuality.HIGH, TimestampQuality.MEDIUM}:
                eligible = False
                warnings.append("UNVERIFIED_TIMESTAMP")
            if p_df.empty or not bench_ok or not first_sess:
                eligible = False
                missing_ohlcv += 1
                warnings.append("MISSING_MARKET_OR_SESSION_DATA")

            # Overlap detection within +/- overlap_window_sessions calendar ~10 days
            ev_dt, _ = parse_timestamp_to_utc(ev.available_at_utc)
            overlaps: List[str] = []
            if ev_dt is not None:
                max_gap_sec = self.config.event_study.overlap_window_sessions * 86400 * 1.6
                for other_id, other_dt in sym_event_dates.get(sym, []):
                    if other_id != ev.event_id and abs((other_dt - ev_dt).total_seconds()) <= max_gap_sec:
                        overlaps.append(other_id)
            if overlaps:
                warnings.append(f"OVERLAPPING_EVENTS ({len(overlaps)})")
            if align == MarketSessionAlignment.DURING_MARKET:
                warnings.append("DURING_MARKET_DAILY_OHLCV_UNCERTAINTY")

            horizon_raw: Dict[str, Optional[float]] = {}
            horizon_abn: Dict[str, Optional[float]] = {}
            horizon_bench: Dict[str, Optional[float]] = {}
            vol_ratio_1d: Optional[float] = None
            vol_chg_ratio: Optional[float] = None
            mae_5d: Optional[float] = None
            mfe_5d: Optional[float] = None
            reg_label = "UNKNOWN"

            if not p_df.empty and bench_ok and first_sess:
                # Anchor close = last session strictly BEFORE first_sess so zero post-event info leaks into anchor!
                pre_rows = p_df[p_df["date_str"] < first_sess]
                react_rows = p_df[p_df["date_str"] >= first_sess]
                if not pre_rows.empty and not react_rows.empty:
                    anchor_idx = int(pre_rows.index[-1])
                    react_start_idx = int(react_rows.index[0])
                    anchor_date = str(p_df.loc[anchor_idx, "date_str"])
                    anchor_close = float(p_df.loc[anchor_idx, "close"])
                    anchor_bench = bench_map.get(anchor_date)

                    # Point-in-time market regime on anchor_date using strictly benchmark_df <= anchor_date
                    if anchor_date not in regime_cache:
                        sub_b = bench_df[bench_df["date_str"] <= anchor_date]
                        r_snap = self.regime_detector.detect_regime(sub_b) if not sub_b.empty else None
                        regime_cache[anchor_date] = r_snap.regime.value if r_snap else "UNKNOWN"
                    reg_label = regime_cache[anchor_date]

                    # Trailing volume median & pre-event daily return volatility
                    lookback = self.config.event_study.pre_event_vol_lookback
                    pre_slice = p_df.iloc[max(0, anchor_idx - lookback + 1) : anchor_idx + 1]
                    med_vol = float(pre_slice["volume"].median()) if len(pre_slice) > 0 and float(pre_slice["volume"].median() or 0) > 0 else None
                    if med_vol and react_start_idx < len(p_df):
                        r0_vol = float(p_df.loc[react_start_idx, "volume"] or 0.0)
                        if r0_vol > 0:
                            vol_ratio_1d = round(r0_vol / med_vol, 3)

                    pre_rets = pre_slice["close"].pct_change().dropna()
                    post_slice_5 = p_df.iloc[react_start_idx : min(len(p_df), react_start_idx + 5)]
                    if len(pre_rets) >= 5 and pre_rets.std() > 0 and len(post_slice_5) >= 2:
                        # Compare mean |return| in 5d post window vs pre-event std for small-window stability
                        post_abs_mean = float(post_slice_5["close"].pct_change().dropna().abs().mean()) if len(post_slice_5) >= 2 else abs((float(post_slice_5["close"].iloc[0]) - anchor_close) / anchor_close)
                        vol_chg_ratio = round(post_abs_mean / float(pre_rets.std()), 3)

                    # Simple multi-horizon returns: R_i = (C_{react + offset} - C_anchor) / C_anchor
                    for h_lbl in self.config.event_study.horizons:
                        off = _HORIZON_OFFSETS.get(h_lbl)
                        if off is None:
                            continue
                        t_idx = react_start_idx + off
                        if t_idx >= len(p_df) or anchor_close <= 0:
                            horizon_raw[h_lbl] = None
                            horizon_abn[h_lbl] = None
                            horizon_bench[h_lbl] = None
                            continue
                        ex_date = str(p_df.loc[t_idx, "date_str"])
                        ex_close = float(p_df.loc[t_idx, "close"])
                        raw_r = round(((ex_close - anchor_close) / anchor_close) * 100.0, 4)
                        ex_b = bench_map.get(ex_date)
                        b_r = (
                            round(((float(ex_b) - float(anchor_bench)) / float(anchor_bench)) * 100.0, 4)
                            if anchor_bench and ex_b and float(anchor_bench) > 0
                            else None
                        )
                        ab_r = round(raw_r - b_r, 4) if b_r is not None else None
                        horizon_raw[h_lbl] = raw_r
                        horizon_bench[h_lbl] = b_r
                        horizon_abn[h_lbl] = ab_r

                    # 5-session post-event MAE & MFE relative to anchor_close
                    if len(post_slice_5) > 0 and anchor_close > 0:
                        min_l = float(post_slice_5["low"].min())
                        max_h = float(post_slice_5["high"].max())
                        mae_5d = round(((min_l - anchor_close) / anchor_close) * 100.0, 4)
                        mfe_5d = round(((max_h - anchor_close) / anchor_close) * 100.0, 4)
                else:
                    eligible = False
                    warnings.append("INSUFFICIENT_PRE_OR_POST_OHLCV")

            ev_type_counts[ev.event_type.value] = ev_type_counts.get(ev.event_type.value, 0) + 1
            src_counts[ev.source_id] = src_counts.get(ev.source_id, 0) + 1
            syms_covered.add(sym)

            items.append(
                EventStudyDatasetItem(
                    event_id=ev.event_id,
                    source_article_ids=ev.source_article_ids,
                    symbol=sym,
                    nse_symbol=ev.primary_nse_symbol or sym.replace(".NS", ""),
                    event_category=ev.event_type.value,
                    available_at_utc=ev.available_at_utc,
                    published_at_utc=ev.published_at_utc,
                    timestamp_quality=ev.timestamp_quality.value,
                    session_alignment=align,
                    first_eligible_session_date=first_sess,
                    sentiment_label=ev.sentiment.sentiment_label.value,
                    sentiment_score=ev.sentiment.sentiment_score,
                    importance_score=ev.importance.importance_score,
                    novelty_score=ev.novelty.novelty_score,
                    entity_confidence=ev.entity_confidence,
                    classification_confidence=ev.classification_confidence,
                    market_regime_at_event=reg_label,
                    overlapping_events_count=len(overlaps),
                    overlapping_event_ids=overlaps,
                    horizon_returns=horizon_raw,
                    horizon_abnormal_returns=horizon_abn,
                    benchmark_returns=horizon_bench,
                    volume_ratio_1d=vol_ratio_1d,
                    volatility_change_ratio=vol_chg_ratio,
                    mae_5d_pct=mae_5d,
                    mfe_5d_pct=mfe_5d,
                    eligible_for_study=eligible,
                    warnings=warnings,
                )
            )

        pit = HistoricalUniverseProvider(universe=self.config.universe, market_data_service=self.mds)
        pit.get_all_candidate_symbols_for_range(start_date, end_date)
        surv_free = bool(
            universe_mode == UniverseBackfillMode.POINT_IN_TIME_NIFTY50 and pit.is_survivorship_bias_free
        )
        limitations: List[str] = []
        blocking: List[str] = []
        if not surv_free:
            limitations.append(f"Universe mode '{universe_mode.value}' carries potential historical survivorship bias.")
        if not bench_ok:
            blocking.append("MISSING_BENCHMARK_OHLCV")
        eligible_items = [x for x in items if x.eligible_for_study]
        if not eligible_items:
            blocking.append("INSUFFICIENT_EVENT_SAMPLE: Zero eligible events with aligned market data.")

        elig_status = (
            DatasetEligibilityStatus.INELIGIBLE
            if blocking
            else (DatasetEligibilityStatus.ELIGIBLE_WITH_LIMITATIONS if limitations or missing_ohlcv > 0 else DatasetEligibilityStatus.ELIGIBLE)
        )
        ds_hash = canonical_hash(
            {
                "universe": self.config.universe,
                "mode": universe_mode.value,
                "start": start_date,
                "end": end_date,
                "events": [(i.event_id, i.first_eligible_session_date, i.eligible_for_study) for i in items],
            },
            length=16,
        )
        manifest = ResearchEventDatasetManifest(
            dataset_id=f"EVDS_{start_date.replace('-', '')}_{end_date.replace('-', '')}_{ds_hash[:8].upper()}",
            universe=self.config.universe,
            start_date=start_date,
            end_date=end_date,
            as_of_timestamp_utc=f"{end_date}T23:59:59+00:00",
            eligibility_status=elig_status,
            is_survivorship_bias_free=surv_free,
            includes_media_news=not require_official_only,
            event_count=len(eligible_items),
            symbol_coverage_count=len(syms_covered),
            event_type_counts=ev_type_counts,
            source_coverage_counts=src_counts,
            missing_ohlcv_events=missing_ohlcv,
            limitations=limitations,
            blocking_errors=blocking,
            schema_version="ps08a_evds_v1.0",
            dataset_hash=ds_hash,
            created_at_utc=now_utc,
        )
        if persist_manifest:
            self.news_repo.save_research_dataset(manifest)
        return manifest, items
