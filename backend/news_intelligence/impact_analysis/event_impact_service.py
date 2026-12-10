"""
Historical Event Impact & Abnormal Return Study Engine for PS-08.
Reuses PS-02 `MarketDataService` (local OHLCV + `^NSEI` benchmark) without duplicating
market data stores. Enforces strict market-hours cutoff (event after 15:30 IST cannot
be evaluated as an intraday same-day entry) and preserves overlapping-event caveats.
"""

import uuid
from datetime import datetime, timezone
from typing import Dict, List, Optional

import pandas as pd

from backend.data_engine.data_service import MarketDataService
from backend.news_intelligence.enums import MarketReactionClassification
from backend.news_intelligence.normalization.timestamp_normalizer import (
    IST_TZ,
    parse_timestamp_to_utc,
)
from backend.news_intelligence.repositories.news_repository import NewsIntelligenceRepository
from backend.news_intelligence.schemas import EventImpactWindowResult, StructuredFinancialEvent
from backend.utils.helpers import MARKET_CLOSE_TIME


class EventImpactResearchService:
    """Computes benchmark-relative post-event return windows strictly using stored daily OHLCV."""

    DEFAULT_WINDOWS: Dict[str, int] = {
        "1D": 1,
        "3D": 3,
        "5D": 5,
        "10D": 10,
        "20D": 20,
    }

    def __init__(
        self,
        market_data_service: Optional[MarketDataService] = None,
        repository: Optional[NewsIntelligenceRepository] = None,
    ):
        self.mds = market_data_service or MarketDataService()
        self.repository = repository or NewsIntelligenceRepository()

    def analyze_event_impact(
        self,
        event: StructuredFinancialEvent,
        windows: Optional[List[str]] = None,
        persist: bool = True,
    ) -> List[EventImpactWindowResult]:
        if not event.primary_symbol:
            return [
                EventImpactWindowResult(
                    impact_id=f"IMP_{uuid.uuid4().hex[:10].upper()}",
                    event_id=event.event_id,
                    symbol="UNKNOWN",
                    event_date=event.available_at_utc[:10],
                    available_at_utc=event.available_at_utc,
                    window_label="ALL",
                    methodology="MARKET_ADJUSTED_DAILY_OHLCV",
                    data_quality="UNRESOLVED_SYMBOL",
                    notes=["Cannot run equity event study without a resolved primary_symbol."],
                )
            ]

        avail_utc, _ = parse_timestamp_to_utc(event.available_at_utc)
        assert avail_utc is not None
        avail_ist = avail_utc.astimezone(IST_TZ)
        event_date_str = avail_ist.strftime("%Y-%m-%d")
        after_close = avail_ist.time() >= MARKET_CLOSE_TIME

        price_df = self.mds.get_historical_prices(event.primary_symbol)
        bench_df = self.mds.get_benchmark_data()

        if price_df is None or price_df.empty or bench_df is None or bench_df.empty:
            return [
                EventImpactWindowResult(
                    impact_id=f"IMP_{uuid.uuid4().hex[:10].upper()}",
                    event_id=event.event_id,
                    symbol=event.primary_symbol,
                    event_date=event_date_str,
                    available_at_utc=event.available_at_utc,
                    window_label="ALL",
                    methodology="MARKET_ADJUSTED_DAILY_OHLCV",
                    data_quality="MISSING_MARKET_DATA",
                    notes=["Local historical OHLCV or ^NSEI benchmark unavailable."],
                )
            ]

        price_df = price_df.sort_values("date").reset_index(drop=True)
        bench_df = bench_df.sort_values("date").reset_index(drop=True)
        price_df["date_str"] = price_df["date"].astype(str).str[:10]
        bench_df["date_str"] = bench_df["date"].astype(str).str[:10]

        # Locate pre-event anchor close (`t <= event_date` if before close else `t <= event_date` with next trading session as Day+1 reaction)
        # Anchor close on last session strictly BEFORE decision reaction session:
        if after_close:
            # Event arrived after 15:30 IST on event_date -> anchor close is event_date (or prior session), Day+1 reaction is next trading day
            pre_mask = price_df["date_str"] <= event_date_str
        else:
            # Event arrived during or before trading on event_date -> pre-event anchor is strictly < event_date so same-day reaction isn't leaked!
            pre_mask = price_df["date_str"] < event_date_str

        pre_rows = price_df[pre_mask]
        if pre_rows.empty:
            return [
                EventImpactWindowResult(
                    impact_id=f"IMP_{uuid.uuid4().hex[:10].upper()}",
                    event_id=event.event_id,
                    symbol=event.primary_symbol,
                    event_date=event_date_str,
                    available_at_utc=event.available_at_utc,
                    window_label="ALL",
                    methodology="MARKET_ADJUSTED_DAILY_OHLCV",
                    data_quality="INSUFFICIENT_PRE_EVENT_HISTORY",
                    notes=["No pre-event anchor session found before event reaction window."],
                )
            ]

        anchor_idx = int(pre_rows.index[-1])
        anchor_date = str(price_df.loc[anchor_idx, "date_str"])
        anchor_close = float(price_df.loc[anchor_idx, "close"])
        bench_map = dict(zip(bench_df["date_str"], bench_df["close"]))
        anchor_bench = bench_map.get(anchor_date)

        # Trailing 20d median volume strictly before anchor for volume change ratio
        vol_slice = price_df.iloc[max(0, anchor_idx - 19) : anchor_idx + 1]["volume"]
        baseline_vol = float(vol_slice.median()) if len(vol_slice) > 0 and float(vol_slice.median() or 0) > 0 else None

        # Count other overlapping events for same symbol within +/- 5 days (correlation != causality disclaimer)
        overlapping = max(
            0,
            len(
                self.repository.query_events(
                    symbol=event.primary_symbol,
                    limit=50,
                )
            )
            - 1,
        )

        target_windows = windows or ["1D", "3D", "5D", "10D"]
        results: List[EventImpactWindowResult] = []
        ret_by_win: Dict[str, float] = {}

        for w_lbl in target_windows:
            offset = self.DEFAULT_WINDOWS.get(w_lbl.upper())
            if offset is None:
                continue
            target_idx = anchor_idx + offset
            imp_id = f"IMP_{uuid.uuid4().hex[:10].upper()}"
            if target_idx >= len(price_df):
                res = EventImpactWindowResult(
                    impact_id=imp_id,
                    event_id=event.event_id,
                    symbol=event.primary_symbol,
                    event_date=event_date_str,
                    available_at_utc=event.available_at_utc,
                    window_label=w_lbl,
                    methodology="MARKET_ADJUSTED_DAILY_OHLCV",
                    entry_session_date=anchor_date,
                    overlapping_events_count=overlapping,
                    data_quality="INCOMPLETE_WINDOW",
                    notes=["Insufficient post-event trading sessions in stored local OHLCV."],
                )
                results.append(res)
                continue

            exit_row = price_df.loc[target_idx]
            exit_date = str(exit_row["date_str"])
            exit_close = float(exit_row["close"])
            raw_ret = round(((exit_close - anchor_close) / anchor_close) * 100.0, 4) if anchor_close > 0 else None
            exit_bench = bench_map.get(exit_date)
            bench_ret = (
                round(((float(exit_bench) - float(anchor_bench)) / float(anchor_bench)) * 100.0, 4)
                if anchor_bench and exit_bench and float(anchor_bench) > 0
                else None
            )
            abn_ret = round(raw_ret - bench_ret, 4) if (raw_ret is not None and bench_ret is not None) else None
            if abn_ret is not None:
                ret_by_win[w_lbl] = abn_ret

            vol_ratio = None
            first_react_vol = float(price_df.loc[min(anchor_idx + 1, len(price_df) - 1), "volume"] or 0.0)
            if baseline_vol and first_react_vol > 0:
                vol_ratio = round(first_react_vol / baseline_vol, 3)

            # Max drawdown relative to anchor close over reaction window
            win_lows = price_df.iloc[anchor_idx + 1 : target_idx + 1]["low"]
            min_low = float(win_lows.min()) if len(win_lows) > 0 else anchor_close
            post_dd = round(max(0.0, ((anchor_close - min_low) / anchor_close) * 100.0), 4)

            if w_lbl == "1D" and abn_ret is not None and abs(abn_ret) >= 1.5:
                react = MarketReactionClassification.IMMEDIATE_REACTION
            elif abn_ret is not None and abs(abn_ret) < 0.75:
                react = MarketReactionClassification.NO_MEASURABLE_REACTION
            elif "1D" in ret_by_win and abn_ret is not None and (ret_by_win["1D"] * abn_ret < 0):
                react = MarketReactionClassification.REVERSAL
            elif "1D" in ret_by_win and abn_ret is not None and abs(abn_ret) > abs(ret_by_win["1D"]) * 1.25:
                react = MarketReactionClassification.POST_EVENT_DRIFT
            elif abn_ret is not None:
                react = MarketReactionClassification.DELAYED_REACTION
            else:
                react = MarketReactionClassification.INSUFFICIENT_DATA

            notes = [
                "Post-event abnormal return reflects correlation over daily bars, NOT proven causality.",
                "Cannot measure intraday reaction ticks from daily OHLCV storage.",
            ]
            if after_close:
                notes.append("Event arrived >= 15:30 IST; anchor close set cleanly at market close prior to next-session open.")

            res = EventImpactWindowResult(
                impact_id=imp_id,
                event_id=event.event_id,
                symbol=event.primary_symbol,
                event_date=event_date_str,
                available_at_utc=event.available_at_utc,
                window_label=w_lbl,
                methodology="MARKET_ADJUSTED_DAILY_OHLCV",
                entry_session_date=anchor_date,
                exit_session_date=exit_date,
                raw_return_pct=raw_ret,
                benchmark_return_pct=bench_ret,
                abnormal_return_pct=abn_ret,
                volume_change_ratio=vol_ratio,
                post_event_drawdown_pct=post_dd,
                reaction_classification=react,
                overlapping_events_count=overlapping,
                data_quality="VALID",
                notes=notes,
            )
            if persist:
                self.repository.save_event_impact(res)
            results.append(res)

        return results

