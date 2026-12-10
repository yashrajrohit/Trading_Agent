"""
Historical Data Integrity & Research Eligibility Validator for PS-07.
Reuses PS-02 MarketDataService & HistoricalUniverseProvider without duplicating data stores.
Explicitly tracks survivorship-bias limitations, missing bars, zero/negative volumes,
duplicate dates, and benchmark availability.
"""

from datetime import date, datetime
from typing import Dict, List, Optional, Tuple

from backend.backtesting.backtest_config import HistoricalUniverseMode
from backend.backtesting.data.historical_universe import HistoricalUniverseProvider
from backend.data_engine.data_service import MarketDataService
from backend.database.connection import get_db_session
from backend.database.models import IndexMembership
from backend.strategy_research.enums import DataEligibilityStatus
from backend.strategy_research.schemas import ResearchDataEligibilityReport, ResearchDataManifest
from backend.strategy_research.utils.hashing import canonical_hash
from backend.utils.helpers import get_current_ist_time


class ResearchDataValidator:
    """Produces deterministic ResearchDataManifest and ResearchDataEligibilityReport."""

    def __init__(self, market_data_service: Optional[MarketDataService] = None):
        self.mds = market_data_service or MarketDataService()

    def build_manifest_and_eligibility(
        self,
        universe: str,
        benchmark: str,
        start_date: str,
        end_date: str,
        min_required_sessions: int = 20,
        point_in_time_records: Optional[List[Dict[str, Optional[str]]]] = None,
    ) -> Tuple[ResearchDataManifest, ResearchDataEligibilityReport]:
        now_iso = get_current_ist_time().isoformat()
        blocking_errors: List[str] = []
        limitations: List[str] = []

        try:
            s_dt = date.fromisoformat(start_date)
            e_dt = date.fromisoformat(end_date)
            if s_dt > e_dt:
                blocking_errors.append(f"start_date {start_date} > end_date {end_date}.")
        except Exception as exc:
            blocking_errors.append(f"Invalid date format: {exc}")
            s_dt = e_dt = None

        univ_provider = HistoricalUniverseProvider(
            universe=universe,
            mode=HistoricalUniverseMode.POINT_IN_TIME,
            allow_current_universe_fallback=True,
            market_data_service=self.mds,
            point_in_time_records=point_in_time_records,
        )
        # Probe membership coverage across [start_date, end_date]
        mem_count = 0
        earliest_mem: Optional[str] = None
        if point_in_time_records is not None:
            mem_count = len(point_in_time_records)
            jdates = [str(r["joined_date"]) for r in point_in_time_records if r.get("joined_date")]
            earliest_mem = min(jdates) if jdates else None
        else:
            try:
                disp = universe.replace("_", " ")
                with get_db_session() as db:
                    rows = db.query(IndexMembership).filter_by(index_name=disp).all()
                    real_rows = [r for r in rows if str(r.source or "").strip().lower() != "test source"]
                    mem_count = len(real_rows)
                    jdates = [r.joined_date.isoformat() for r in real_rows if r.joined_date]
                    earliest_mem = min(jdates) if jdates else None
            except Exception:
                mem_count = 0

        # Resolve symbols using start_date & end_date
        syms_start = univ_provider.get_constituents(start_date)
        syms_end = univ_provider.get_constituents(end_date)
        all_syms = sorted(set(syms_start) | set(syms_end))

        # Survivorship check: only true if PIT records exist covering start_date cleanly
        is_pit_free = (
            not univ_provider.used_current_fallback
            and mem_count > 0
            and earliest_mem is not None
            and earliest_mem <= start_date
        )
        univ_method = "POINT_IN_TIME" if is_pit_free else "CURRENT_UNIVERSE_FALLBACK"
        if not is_pit_free:
            limitations.append(
                f"Historical index membership incomplete for {start_date}..{end_date} "
                f"(earliest PIT membership={earliest_mem or 'NONE'}). "
                f"Universe fell back to CURRENT_UNIVERSE_FALLBACK; NOT survivorship-bias-free."
            )

        missing_syms: List[str] = []
        insufficient_syms: List[str] = []
        dup_syms: List[str] = []
        valid_syms = 0
        total_bars = 0
        zero_neg_vol = 0
        ohlcv_anomalies = 0
        min_obs_date: Optional[str] = None
        max_obs_date: Optional[str] = None

        for sym in all_syms:
            df = self.mds.get_historical_prices(sym, start_date=s_dt, end_date=e_dt)
            if df is None or df.empty:
                missing_syms.append(sym)
                continue
            d_strs = df["date"].astype(str)
            if d_strs.duplicated().any():
                dup_syms.append(sym)
            total_bars += len(df)
            s_min, s_max = str(d_strs.min()), str(d_strs.max())
            min_obs_date = s_min if min_obs_date is None or s_min < min_obs_date else min_obs_date
            max_obs_date = s_max if max_obs_date is None or s_max > max_obs_date else max_obs_date

            bad_px = (df["high"] < df["low"]) | (df["close"] <= 0) | (df["open"] <= 0)
            bad_vol = df["volume"] <= 0
            ohlcv_anomalies += int(bad_px.sum())
            zero_neg_vol += int(bad_vol.sum())

            if len(df) < min_required_sessions:
                insufficient_syms.append(sym)
            else:
                valid_syms += 1

        bmk_df = self.mds.get_benchmark_data(start_date=s_dt, end_date=e_dt)
        bmk_rows = len(bmk_df) if bmk_df is not None else 0
        if bmk_rows == 0:
            limitations.append(f"Benchmark '{benchmark}' has 0 bars in {start_date}..{end_date}.")

        if missing_syms:
            limitations.append(f"{len(missing_syms)} constituent symbol(s) have no data in window.")
        if insufficient_syms:
            limitations.append(f"{len(insufficient_syms)} symbol(s) have < {min_required_sessions} bars in window.")
        if zero_neg_vol > 0:
            limitations.append(f"{zero_neg_vol} OHLCV row(s) have zero/negative volume.")
        if dup_syms:
            blocking_errors.append(f"Duplicate trading dates detected in symbols: {dup_syms[:5]}")
        if valid_syms == 0:
            blocking_errors.append(f"Zero symbols satisfy >= {min_required_sessions} valid bars in {start_date}..{end_date}.")

        manifest_core = {
            "universe": universe,
            "benchmark": benchmark,
            "start_date": start_date,
            "end_date": end_date,
            "symbols_requested": len(all_syms),
            "symbols_with_data": len(all_syms) - len(missing_syms),
            "total_bar_rows": total_bars,
            "benchmark_rows": bmk_rows,
            "min_observed_date": min_obs_date,
            "max_observed_date": max_obs_date,
            "universe_method": univ_method,
            "is_survivorship_bias_free": is_pit_free,
        }
        m_hash = canonical_hash(manifest_core)

        manifest = ResearchDataManifest(
            manifest_id=f"DMNF_{m_hash[:12].upper()}",
            manifest_hash=m_hash,
            universe=universe,
            benchmark=benchmark,
            start_date=start_date,
            end_date=end_date,
            symbols_requested=len(all_syms),
            symbols_with_data=len(all_syms) - len(missing_syms),
            missing_symbols=missing_syms,
            min_observed_date=min_obs_date,
            max_observed_date=max_obs_date,
            total_bar_rows=total_bars,
            benchmark_rows=bmk_rows,
            universe_method=univ_method,
            is_survivorship_bias_free=is_pit_free,
            index_membership_rows=mem_count,
            created_at=now_iso,
        )

        if blocking_errors:
            status = DataEligibilityStatus.INELIGIBLE
        elif limitations:
            status = DataEligibilityStatus.ELIGIBLE_WITH_LIMITATIONS
        else:
            status = DataEligibilityStatus.ELIGIBLE

        elig = ResearchDataEligibilityReport(
            status=status,
            universe=universe,
            start_date=start_date,
            end_date=end_date,
            is_survivorship_bias_free=is_pit_free,
            universe_method=univ_method,
            valid_symbols_count=valid_syms,
            insufficient_history_symbols=insufficient_syms,
            ohlcv_anomalies_count=ohlcv_anomalies,
            zero_or_negative_volume_bars=zero_neg_vol,
            duplicate_date_symbols=dup_syms,
            benchmark_available=bmk_rows > 0,
            corporate_actions_present=False,  # Explicit note: corporate action events passed explicitly when supplied
            limitations=limitations,
            blocking_errors=blocking_errors,
            checked_at=now_iso,
        )
        return manifest, elig

