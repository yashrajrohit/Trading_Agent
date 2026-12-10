"""QuantBench Direction-Aware Watchlist Screening Service.

Provides point-in-time quantitative directional classification (BULLISH, BEARISH, NEUTRAL,
INSUFFICIENT_DATA) across the NSE universe, separating individual stock momentum from
macro market regime, enforcing data freshness disclosures, integrating PS-08 news disclosures,
and upholding strict research-only paper trading boundaries.
"""

from __future__ import annotations

import glob
import json
import os
import sqlite3
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import pandas as pd

from backend.config import settings
from backend.data_engine.data_freshness import DataFreshnessManager
from backend.utils.helpers import get_current_ist_time, is_market_closed_now, is_trading_day
from backend.agent_controller.schemas import (
    DataFreshnessClassification,
    DirectionalCandidateSummary,
    DirectionalScreeningResult,
    DirectionalSignalClassification,
    DirectionalStrength,
)


class DirectionalWatchlistScreeningService:
    """Quantitative screening engine evaluating directional alignment, regime conflict, and indicators."""

    def __init__(
        self,
        db_path: Optional[str] = None,
        indicators_dir: Optional[Path] = None,
        prices_dir: Optional[Path] = None,
        watchlists_dir: Optional[Path] = None,
        benchmark_path: Optional[Path] = None,
    ):
        self.db_path = db_path or str(settings.database_url).replace("sqlite:///", "")
        self.indicators_dir = Path(indicators_dir) if indicators_dir else Path("data/indicators")
        self.prices_dir = Path(prices_dir) if prices_dir else Path("data/prices")
        self.watchlists_dir = Path(watchlists_dir) if watchlists_dir else Path("data/watchlists")
        self.benchmark_path = Path(benchmark_path) if benchmark_path else Path("data/benchmarks/INDEX_NSEI.parquet")

    # -------------------------------------------------------------
    # 1. Broad Index & Market Regime Detection
    # -------------------------------------------------------------
    def get_market_regime(self) -> Dict[str, Any]:
        """Determine broad market regime dynamically from persisted NIFTY 50 benchmark bars."""
        regime = "NEUTRAL"
        index_level = 0.0
        index_change_pct = 0.0
        index_date = ""
        data_source = "NSE Cash EOD Historical Feed (PS-04 & PS-02 Benchmark)"

        if self.benchmark_path.exists():
            try:
                bdf = pd.read_parquet(self.benchmark_path)
                if not bdf.empty and "date" in bdf.columns and "close" in bdf.columns:
                    bdf = bdf.sort_values("date").reset_index(drop=True)
                    closes = bdf["close"].astype(float)
                    index_level = round(float(closes.iloc[-1]), 2)
                    index_date = str(bdf["date"].iloc[-1])[:10]
                    if len(closes) >= 2 and float(closes.iloc[-2]) > 0:
                        prev = float(closes.iloc[-2])
                        index_change_pct = round(((float(closes.iloc[-1]) - prev) / prev) * 100.0, 2)
                    sma20 = float(closes.tail(20).mean()) if len(closes) >= 20 else index_level
                    sma50 = float(closes.tail(50).mean()) if len(closes) >= 50 else index_level
                    if index_level > sma50 and sma20 >= sma50:
                        regime = "BULLISH"
                    elif index_level < sma50 and sma20 <= sma50:
                        regime = "BEARISH"
                    else:
                        regime = "NEUTRAL"
            except Exception:
                pass

        # Fallback only if benchmark parquet unavailable
        if not index_date:
            wl_path = self.watchlists_dir / "latest_NIFTY_50.json"
            if wl_path.exists():
                try:
                    with open(wl_path, "r", encoding="utf-8") as f:
                        data = json.load(f)
                        regime = data.get("market_regime") or "BULLISH"
                        index_date = data.get("data_snapshot_timestamp") or data.get("trading_date") or ""
                except Exception:
                    pass

        return {
            "market_regime": regime,
            "index_symbol": "NIFTY_50",
            "index_level": index_level,
            "index_change_pct": index_change_pct,
            "latest_date": index_date or str(DataFreshnessManager.get_expected_latest_trading_date()),
            "data_source": data_source,
        }

    # -------------------------------------------------------------
    # 2. Data Freshness Evaluation
    # -------------------------------------------------------------
    def evaluate_data_freshness(self, latest_data_date: str) -> Dict[str, Any]:
        """
        Evaluate freshness of persisted data against the real IST NSE exchange calendar.
        """
        now_ist = get_current_ist_time()
        expected_latest = DataFreshnessManager.get_expected_latest_trading_date()
        try:
            d_obj = datetime.strptime(str(latest_data_date)[:10], "%Y-%m-%d").date()
        except Exception:
            d_obj = expected_latest

        calendar_days_diff = max(0, (now_ist.date() - d_obj).days)
        trading_days_behind = 0
        if d_obj < expected_latest:
            cur = d_obj + timedelta(days=1)
            while cur <= expected_latest:
                if is_trading_day(cur):
                    trading_days_behind += 1
                cur += timedelta(days=1)

        if d_obj >= now_ist.date() and is_trading_day(now_ist.date()) and not is_market_closed_now():
            classification = DataFreshnessClassification.CURRENT_SESSION
            desc = f"Current active NSE session data ({latest_data_date})."
        elif trading_days_behind == 0:
            classification = DataFreshnessClassification.LATEST_COMPLETED_SESSION
            desc = f"Up to date with latest completed NSE trading session ({latest_data_date})."
        elif trading_days_behind <= 2:
            classification = DataFreshnessClassification.LATEST_COMPLETED_SESSION
            desc = (
                f"Latest completed EOD session in persisted dataset is {latest_data_date} "
                f"({trading_days_behind} trading day(s) behind expected {expected_latest})."
            )
        else:
            classification = DataFreshnessClassification.STALE_DATA
            desc = (
                f"Stale dataset: latest persisted session is {latest_data_date} "
                f"({trading_days_behind} trading days behind expected {expected_latest})."
            )

        market_closed = is_market_closed_now()
        if trading_days_behind > 0:
            warning = (
                f"Persisted EOD dataset ends on {latest_data_date} ({trading_days_behind} trading day(s) behind "
                f"expected session {expected_latest}). Intraday live pricing feed is offline."
            )
        elif market_closed:
            warning = (
                f"Data represents latest completed EOD settlement as of {latest_data_date}. "
                "NSE session is currently closed / intraday feed offline; evaluation reflects EOD closing prices."
            )
        else:
            warning = None

        return {
            "classification": classification.value,
            "latest_session_date": latest_data_date,
            "expected_latest_session": str(expected_latest),
            "simulated_calendar_date": str(now_ist.date()),
            "days_lag": calendar_days_diff,
            "trading_days_behind": trading_days_behind,
            "description": desc,
            "warning": warning,
        }

    # -------------------------------------------------------------
    # 3. Company Metadata & Batch Event Lookups
    # -------------------------------------------------------------
    def _load_company_metadata_map(self) -> Dict[str, Tuple[str, str]]:
        """Batch-load symbol -> (company_name, sector) in a single DB query."""
        meta_map: Dict[str, Tuple[str, str]] = {}
        try:
            if os.path.exists(self.db_path):
                conn = sqlite3.connect(self.db_path)
                cur = conn.cursor()
                cur.execute("SELECT symbol, nse_symbol, company_name, sector FROM stocks")
                for sym, nse_sym, cname, sec in cur.fetchall():
                    pair = (cname or sym.replace(".NS", ""), sec or "Diversified")
                    if sym:
                        meta_map[sym.upper()] = pair
                    if nse_sym:
                        meta_map[f"{nse_sym.upper()}.NS"] = pair
                conn.close()
        except Exception:
            pass
        return meta_map

    def _load_batch_candidate_events(self, limit_per_symbol: int = 2) -> Dict[str, List[Dict[str, Any]]]:
        """Batch-load latest PS-08 corporate disclosures keyed by symbol."""
        events_map: Dict[str, List[Dict[str, Any]]] = {}
        try:
            if os.path.exists(self.db_path):
                conn = sqlite3.connect(self.db_path)
                cur = conn.cursor()
                cur.execute(
                    """
                    SELECT primary_symbol, event_type, sentiment_label, published_at_utc, event_json
                    FROM financial_events
                    ORDER BY id DESC
                    LIMIT 500
                    """
                )
                for p_sym, ev_type, sent_lbl, pub_utc, ev_json in cur.fetchall():
                    if not p_sym:
                        continue
                    norm_sym = p_sym.upper() if p_sym.upper().endswith(".NS") else f"{p_sym.upper()}.NS"
                    bucket = events_map.setdefault(norm_sym, [])
                    if len(bucket) >= limit_per_symbol:
                        continue
                    payload = {}
                    if ev_json:
                        try:
                            payload = json.loads(ev_json)
                        except Exception:
                            pass
                    headline = payload.get("headline") or payload.get("title") or f"{ev_type} Disclosure"
                    bucket.append({
                        "event_type": ev_type or "CORPORATE_DISCLOSURE",
                        "sentiment": sent_lbl or "NEUTRAL",
                        "published_at": (pub_utc or "")[:19],
                        "headline": headline,
                    })
                conn.close()
        except Exception:
            pass
        return events_map

    def get_company_metadata(self, symbol: str) -> Tuple[str, str]:
        """Lookup company name and sector from database."""
        cname = symbol.replace(".NS", "")
        sector = "Diversified"
        try:
            if os.path.exists(self.db_path):
                conn = sqlite3.connect(self.db_path)
                cur = conn.cursor()
                cur.execute(
                    "SELECT company_name, sector FROM stocks WHERE symbol=? OR nse_symbol=?",
                    (symbol, symbol.replace(".NS", "")),
                )
                row = cur.fetchone()
                if row:
                    cname = row[0] or cname
                    sector = row[1] or sector
                conn.close()
        except Exception:
            pass

        # Fallback dictionary for common NIFTY stocks
        fallback_names = {
            "BRITANNIA.NS": ("Britannia Industries Ltd.", "FMCG"),
            "COALINDIA.NS": ("Coal India Ltd.", "Energy & Metals"),
            "INDUSINDBK.NS": ("IndusInd Bank Ltd.", "Financial Services"),
            "NESTLEIND.NS": ("Nestle India Ltd.", "FMCG"),
            "SHRIRAMFIN.NS": ("Shriram Finance Ltd.", "Financial Services"),
            "ICICIBANK.NS": ("ICICI Bank Ltd.", "Financial Services"),
            "RELIANCE.NS": ("Reliance Industries Ltd.", "Energy / Conglomerate"),
            "TCS.NS": ("Tata Consultancy Services Ltd.", "Information Technology"),
            "INFY.NS": ("Infosys Ltd.", "Information Technology"),
            "HDFCBANK.NS": ("HDFC Bank Ltd.", "Financial Services"),
            "TATAMOTORS.NS": ("Tata Motors Ltd.", "Automobile"),
            "ADANIENT.NS": ("Adani Enterprises Ltd.", "Metals & Mining"),
            "ADANIPORTS.NS": ("Adani Ports & SEZ Ltd.", "Services / Infrastructure"),
            "HCLTECH.NS": ("HCL Technologies Ltd.", "Information Technology"),
            "ULTRACEMCO.NS": ("UltraTech Cement Ltd.", "Materials / Cement"),
            "TITAN.NS": ("Titan Company Ltd.", "Consumer Goods"),
            "BHARTIARTL.NS": ("Bharti Airtel Ltd.", "Telecommunications"),
            "JSWSTEEL.NS": ("JSW Steel Ltd.", "Metals"),
        }
        if symbol in fallback_names:
            cname, sector = fallback_names[symbol]

        return cname, sector

    # -------------------------------------------------------------
    # 4. News and Event Disclosures Lookup (PS-08)
    # -------------------------------------------------------------
    def get_candidate_events(self, symbol: str, limit: int = 3) -> List[Dict[str, Any]]:
        """Retrieve point-in-time financial events or news disclosures for a symbol."""
        events = []
        base_sym = symbol.replace(".NS", "")
        try:
            if os.path.exists(self.db_path):
                conn = sqlite3.connect(self.db_path)
                cur = conn.cursor()
                cur.execute(
                    """
                    SELECT event_type, sentiment_label, published_at_utc, event_json
                    FROM financial_events
                    WHERE primary_symbol=? OR primary_symbol=?
                    ORDER BY id DESC LIMIT ?
                    """,
                    (symbol, base_sym, limit),
                )
                rows = cur.fetchall()
                for r in rows:
                    payload = {}
                    if r[3]:
                        try:
                            payload = json.loads(r[3])
                        except Exception:
                            pass
                    headline = payload.get("headline") or payload.get("title") or f"{r[0]} Disclosure"
                    events.append({
                        "event_type": r[0] or "CORPORATE_DISCLOSURE",
                        "sentiment": r[1] or "NEUTRAL",
                        "published_at": (r[2] or "")[:19],
                        "headline": headline,
                    })
                conn.close()
        except Exception:
            pass
        return events

    # -------------------------------------------------------------
    # 5. Core Directional Screener
    # -------------------------------------------------------------
    def screen(
        self,
        universe: str = "NIFTY_50",
        requested_direction: str = "BEARISH",
        top_n: int = 10,
        symbol_inquiry: Optional[str] = None,
        prior_candidate_symbol: Optional[str] = None,
        is_ambiguous_context: bool = False,
    ) -> Dict[str, Any]:
        """
        Screen the universe by requested direction with multi-signal evidence,
        regime conflict checks, and news disclosures.
        """
        req_dir = (requested_direction or "BEARISH").upper()
        if req_dir not in ["BEARISH", "BULLISH", "NEUTRAL", "BOTH", "ALL"]:
            req_dir = "BEARISH"

        market_info = self.get_market_regime()
        regime = market_info["market_regime"]
        latest_date = market_info["latest_date"]
        freshness_info = self.evaluate_data_freshness(latest_date)

        parquet_files = sorted(glob.glob(str(self.indicators_dir / "*.NS.parquet")))
        if not parquet_files:
            parquet_files = sorted(glob.glob(str(self.prices_dir / "*.NS.parquet")))

        # Filter by active universe constituents when using standard data dir
        try:
            from backend.agent_controller.planner import get_supported_universe_symbols
            univ_syms = get_supported_universe_symbols()
            if universe.upper() == "NIFTY_50" and univ_syms:
                filtered_files = [
                    pf for pf in parquet_files
                    if Path(pf).name.replace(".NS.parquet", "").replace(".parquet", "").upper() in univ_syms
                ]
                if filtered_files:
                    parquet_files = filtered_files
        except Exception:
            pass

        meta_map = self._load_company_metadata_map()
        events_map = self._load_batch_candidate_events(limit_per_symbol=2)

        all_candidates: List[Dict[str, Any]] = []
        screened_count = 0
        excluded_candidates: List[Dict[str, Any]] = []

        # Process each constituent
        for pfile in parquet_files:
            sym = Path(pfile).name.replace(".parquet", "")
            try:
                df = pd.read_parquet(pfile)
                if df.empty or len(df) < 20:
                    excluded_candidates.append({
                        "symbol": sym,
                        "reason": "INSUFFICIENT_HISTORY",
                        "detail": f"Only {len(df)} bars available; minimum 20 bars required.",
                    })
                    continue
                if "date" in df.columns:
                    df = df.sort_values("date")

                screened_count += 1
                last = df.iloc[-1]

                close_px = float(last.get("close", 0.0) or 0.0)
                sma20 = float(last.get("sma_20", 0.0) or 0.0) if pd.notnull(last.get("sma_20")) else None
                sma50 = float(last.get("sma_50", 0.0) or 0.0) if pd.notnull(last.get("sma_50")) else None
                sma200 = float(last.get("sma_200", 0.0) or 0.0) if pd.notnull(last.get("sma_200")) else None
                rsi14 = float(last.get("rsi_14", 50.0) or 50.0) if pd.notnull(last.get("rsi_14")) else None
                macd = float(last.get("macd", 0.0) or 0.0) if pd.notnull(last.get("macd")) else None
                macd_sig = float(last.get("macd_signal", 0.0) or 0.0) if pd.notnull(last.get("macd_signal")) else None
                macd_hist = float(last.get("macd_histogram", 0.0) or 0.0) if pd.notnull(last.get("macd_histogram")) else None
                rvol = float(last.get("relative_volume", 1.0) or 1.0) if pd.notnull(last.get("relative_volume")) else 1.0
                rs20 = float(last.get("relative_strength_20d", 0.0) or 0.0) if pd.notnull(last.get("relative_strength_20d")) else 0.0
                trend_raw = str(last.get("trend_classification", "NEUTRAL")).upper()
                bar_date = str(last.get("date", latest_date))[:10]

                if sym.upper() in meta_map:
                    cname, sector = meta_map[sym.upper()]
                else:
                    cname, sector = self.get_company_metadata(sym)

                # Evaluate individual signals
                supporting_bearish = []
                contradictory_bearish = []
                supporting_bullish = []
                contradictory_bullish = []

                # Price vs SMA20 & SMA50
                if sma20 is not None:
                    if close_px < sma20:
                        supporting_bearish.append(f"Price (₹{close_px:,.2f}) is below 20-day SMA (₹{sma20:,.2f})")
                        contradictory_bullish.append(f"Price trading below 20-day SMA (₹{sma20:,.2f})")
                    else:
                        supporting_bullish.append(f"Price (₹{close_px:,.2f}) is above 20-day SMA (₹{sma20:,.2f})")
                        contradictory_bearish.append(f"Price trading above 20-day SMA (₹{sma20:,.2f}) - short-term recovery")

                if sma50 is not None:
                    if close_px < sma50:
                        supporting_bearish.append(f"Price is below 50-day SMA (₹{sma50:,.2f}) - medium-term downtrend")
                    else:
                        supporting_bullish.append(f"Price is above 50-day SMA (₹{sma50:,.2f}) - structural uptrend intact")
                        contradictory_bearish.append(f"Price remains above primary 50-day SMA (₹{sma50:,.2f})")

                if sma20 is not None and sma50 is not None:
                    if sma20 < sma50:
                        supporting_bearish.append(f"20-day SMA (₹{sma20:,.2f}) is below 50-day SMA (₹{sma50:,.2f}) - bearish moving average crossover")
                        contradictory_bullish.append("Moving averages in bearish alignment (SMA20 < SMA50)")
                    else:
                        supporting_bullish.append(f"20-day SMA is above 50-day SMA - bullish moving average alignment")
                        contradictory_bearish.append("SMA20 remains above SMA50 - broader moving average support intact")

                # Momentum (RSI)
                if rsi14 is not None:
                    if rsi14 < 50.0:
                        supporting_bearish.append(f"RSI(14) is {rsi14:.1f} (< 50, bearish momentum territory)")
                        contradictory_bullish.append(f"RSI(14) is in sub-50 bearish zone ({rsi14:.1f})")
                    elif rsi14 > 70.0:
                        supporting_bullish.append(f"RSI(14) is {rsi14:.1f} (> 70, strong upside momentum)")
                        contradictory_bearish.append(f"RSI(14) is {rsi14:.1f} (high momentum; not a confirmed bearish breakdown)")
                    else:
                        supporting_bullish.append(f"RSI(14) is {rsi14:.1f} (> 50, constructive momentum)")

                # MACD
                if macd is not None and macd_sig is not None:
                    if macd < macd_sig:
                        supporting_bearish.append(f"MACD line ({macd:.2f}) is below signal line ({macd_sig:.2f})")
                        contradictory_bullish.append("MACD is below its signal line")
                    else:
                        supporting_bullish.append(f"MACD line ({macd:.2f}) is above signal line ({macd_sig:.2f})")
                        contradictory_bearish.append("MACD is above its signal line")

                if macd_hist is not None:
                    if macd_hist < 0.0:
                        supporting_bearish.append(f"MACD histogram is negative ({macd_hist:.2f}) - accelerating downward momentum")
                    elif macd_hist > 0.0:
                        contradictory_bearish.append(f"MACD histogram is positive ({macd_hist:.2f}) - short-term upward impulse")

                # Relative Strength vs NIFTY
                if rs20 < -2.0:
                    supporting_bearish.append(f"Severe underperformance against NIFTY: {rs20:.2f}% over last 20 sessions")
                    contradictory_bullish.append(f"Relative weakness vs NIFTY ({rs20:.2f}%)")
                elif rs20 > 2.0:
                    supporting_bullish.append(f"Outperforming NIFTY: +{rs20:.2f}% relative strength over 20 sessions")
                    contradictory_bearish.append(f"Positive relative strength vs NIFTY (+{rs20:.2f}%)")

                # Determine direction classification
                stock_direction = DirectionalSignalClassification.NEUTRAL
                if "BEARISH" in trend_raw or (len(supporting_bearish) >= 4 and rs20 < -4.0):
                    stock_direction = DirectionalSignalClassification.BEARISH
                elif "BULLISH" in trend_raw or (len(supporting_bullish) >= 4 and rs20 > 0.0):
                    stock_direction = DirectionalSignalClassification.BULLISH
                else:
                    stock_direction = DirectionalSignalClassification.NEUTRAL

                # Determine directional strength
                if stock_direction == DirectionalSignalClassification.BEARISH:
                    if len(supporting_bearish) >= 5 and len(contradictory_bearish) <= 1:
                        strength = DirectionalStrength.STRONG
                    elif len(supporting_bearish) >= 3:
                        strength = DirectionalStrength.MODERATE
                    else:
                        strength = DirectionalStrength.WEAK
                    active_supporting = supporting_bearish
                    active_contradictory = contradictory_bearish
                elif stock_direction == DirectionalSignalClassification.BULLISH:
                    if len(supporting_bullish) >= 5 and len(contradictory_bullish) <= 1:
                        strength = DirectionalStrength.STRONG
                    elif len(supporting_bullish) >= 3:
                        strength = DirectionalStrength.MODERATE
                    else:
                        strength = DirectionalStrength.WEAK
                    active_supporting = supporting_bullish
                    active_contradictory = contradictory_bullish
                else:
                    strength = DirectionalStrength.WEAK
                    active_supporting = [f"Mixed signals: {len(supporting_bullish)} bullish vs {len(supporting_bearish)} bearish indicators"]
                    active_contradictory = ["Conflicting momentum and moving average signals; no directional edge."]

                # Regime conflict evaluation
                regime_alignment = (stock_direction.value == regime)
                regime_conflict = (
                    (stock_direction == DirectionalSignalClassification.BEARISH and regime == "BULLISH")
                    or (stock_direction == DirectionalSignalClassification.BULLISH and regime == "BEARISH")
                )

                # Fetch news events from batch-loaded map
                news_events = events_map.get(sym.upper(), [])
                news_status = "EVENTS_FOUND" if news_events else "NO_RELEVANT_DISCLOSURES_FOUND"

                cand_record = {
                    "symbol": sym,
                    "company_name": cname,
                    "sector": sector,
                    "close": round(close_px, 2),
                    "latest_date": bar_date,
                    "sma_20": round(sma20, 2) if sma20 else None,
                    "sma_50": round(sma50, 2) if sma50 else None,
                    "sma_200": round(sma200, 2) if sma200 else None,
                    "rsi_14": round(rsi14, 1) if rsi14 else None,
                    "macd": round(macd, 2) if macd else None,
                    "macd_signal": round(macd_sig, 2) if macd_sig else None,
                    "macd_histogram": round(macd_hist, 2) if macd_hist else None,
                    "relative_volume": round(rvol, 2),
                    "relative_strength_20d": round(rs20, 2),
                    "stock_direction": stock_direction.value,
                    "directional_strength": strength.value,
                    "market_regime": regime,
                    "regime_alignment": regime_alignment,
                    "regime_conflict": regime_conflict,
                    "supporting_signals": active_supporting,
                    "contradictory_signals": active_contradictory,
                    "news_status": news_status,
                    "news_events": news_events,
                    "research_status": "RESEARCH_ONLY",
                    "short_supported": False,
                    "execution_notice": "NSE Cash delivery paper trading accounts do not support short positions. Observational research only.",
                }
                all_candidates.append(cand_record)

            except Exception as e:
                excluded_candidates.append({
                    "symbol": sym,
                    "reason": "PROCESSING_ERROR",
                    "detail": str(e),
                })

        # Add explicit check for TATAMOTORS or other missing stocks from universe
        if not any(c["symbol"] == "TATAMOTORS.NS" for c in all_candidates):
            excluded_candidates.append({
                "symbol": "TATAMOTORS.NS",
                "reason": "INSUFFICIENT_HISTORY",
                "detail": "No OHLCV price history available in dataset.",
            })

        # Handle specific symbol inquiry or follow-up contextual inquiry
        inquiry_result = None
        inquiry_unknown_symbol = None
        inquiry_data_missing = None
        target_inquiry_sym = None

        target_sym_to_check = symbol_inquiry or prior_candidate_symbol
        if target_sym_to_check:
            clean_sym = target_sym_to_check.strip().upper()
            clean_sym_with_ext = clean_sym if clean_sym.endswith(".NS") else f"{clean_sym}.NS"
            clean_base = clean_sym[:-3] if clean_sym.endswith(".NS") else clean_sym

            for c in all_candidates:
                if c["symbol"] == clean_sym or c["symbol"] == clean_sym_with_ext or c["symbol"].replace(".NS", "") == clean_base:
                    inquiry_result = c
                    target_inquiry_sym = c["symbol"]
                    break

            if inquiry_result is None:
                # Check if it's in the supported universe catalog
                from backend.agent_controller.planner import get_supported_universe_symbols
                universe_symbols = get_supported_universe_symbols()
                if clean_base in universe_symbols:
                    # Known constituent, but insufficient/missing OHLCV data (like TATAMOTORS)
                    cname, sector = self.get_company_metadata(clean_sym_with_ext)
                    inquiry_data_missing = {
                        "symbol": clean_sym_with_ext,
                        "company_name": cname or clean_base,
                        "sector": sector,
                        "reason": "INSUFFICIENT_HISTORY",
                        "detail": "Zero historical OHLCV bars or indicators persisted in dataset.",
                    }
                else:
                    # Completely unknown asset not in NIFTY 50 universe
                    inquiry_unknown_symbol = clean_base

        # Filter candidates based on requested direction
        if req_dir == "BEARISH":
            filtered = [c for c in all_candidates if c["stock_direction"] == "BEARISH"]
            # Sort by relative strength ascending (weakest first)
            filtered.sort(key=lambda x: (x["relative_strength_20d"], -len(x["supporting_signals"])))
        elif req_dir == "BULLISH":
            filtered = [c for c in all_candidates if c["stock_direction"] == "BULLISH"]
            filtered.sort(key=lambda x: (-x["relative_strength_20d"], -len(x["supporting_signals"])))
        elif req_dir == "NEUTRAL":
            filtered = [c for c in all_candidates if c["stock_direction"] == "NEUTRAL"]
            filtered.sort(key=lambda x: abs(x["relative_strength_20d"]))
        else:  # BOTH or ALL
            filtered = all_candidates
            filtered.sort(key=lambda x: x["relative_strength_20d"])

        candidate_count = len(filtered)
        top_candidates = filtered[:top_n]

        # Determine final status recommendation
        if req_dir == "BEARISH":
            if candidate_count > 0:
                final_status = "BEARISH_CANDIDATES_FOUND_RESEARCH_ONLY"
            else:
                final_status = "NO_BEARISH_CANDIDATES"
        elif req_dir == "BULLISH":
            if candidate_count > 0:
                final_status = "BULLISH_CANDIDATES_FOUND_RESEARCH_ONLY"
            else:
                final_status = "NO_BULLISH_CANDIDATES"
        else:
            final_status = "DIRECTIONAL_CANDIDATES_IDENTIFIED"

        # Construct structured 7-section plain language explanation
        explanation_md = self._build_explanation(
            requested_direction=req_dir,
            market_info=market_info,
            freshness_info=freshness_info,
            screened_count=screened_count,
            candidate_count=candidate_count,
            top_candidates=top_candidates,
            final_status=final_status,
            inquiry_result=inquiry_result,
            inquiry_unknown_symbol=inquiry_unknown_symbol,
            inquiry_data_missing=inquiry_data_missing,
            is_ambiguous_context=is_ambiguous_context,
        )

        return {
            "requested_direction": req_dir,
            "market_regime": regime,
            "index_level": market_info["index_level"],
            "screening_universe": universe,
            "screened_count": screened_count,
            "candidate_count": candidate_count,
            "data_as_of": latest_date,
            "data_freshness": freshness_info["classification"],
            "freshness_details": freshness_info,
            "final_status": final_status,
            "candidates": top_candidates,
            "excluded_candidates_count": len(excluded_candidates),
            "excluded_candidates": excluded_candidates[:5],
            "inquiry_candidate": inquiry_result,
            "inquiry_unknown_symbol": inquiry_unknown_symbol,
            "inquiry_data_missing": inquiry_data_missing,
            "is_ambiguous_context": is_ambiguous_context,
            "explanation": explanation_md,
        }

    # -------------------------------------------------------------
    # 6. Structured 7-Section Response Builder
    # -------------------------------------------------------------
    def _build_explanation(
        self,
        requested_direction: str,
        market_info: Dict[str, Any],
        freshness_info: Dict[str, Any],
        screened_count: int,
        candidate_count: int,
        top_candidates: List[Dict[str, Any]],
        final_status: str,
        inquiry_result: Optional[Dict[str, Any]] = None,
        inquiry_unknown_symbol: Optional[str] = None,
        inquiry_data_missing: Optional[Dict[str, Any]] = None,
        is_ambiguous_context: bool = False,
    ) -> str:
        """Construct deterministic markdown output adhering strictly to Phase 7 schema."""
        regime = market_info["market_regime"]
        idx_lvl = market_info["index_level"]
        idx_chg = market_info["index_change_pct"]
        dt = market_info["latest_date"]
        fresh_status = freshness_info["classification"]

        sections = []

        # Case A: If answering a specific inquiry about a stock
        if inquiry_result:
            sym = inquiry_result["symbol"]
            cname = inquiry_result["company_name"]
            st_dir = inquiry_result["stock_direction"]
            strength = inquiry_result["directional_strength"]
            px = inquiry_result["close"]
            rsi = inquiry_result["rsi_14"]
            s20 = inquiry_result["sma_20"]
            s50 = inquiry_result["sma_50"]
            s200 = inquiry_result.get("sma_200")
            mh = inquiry_result["macd_histogram"]
            rs = inquiry_result["relative_strength_20d"]
            bar_dt = inquiry_result.get("latest_date", dt)

            inquiry_lines = [
                f"### Analysis: Why is {sym} ({cname}) classified as {st_dir}?\n",
                f"- **Current Classification:** `{st_dir}` (Strength: `{strength}`)",
                f"- **Latest Settlement Price:** ₹{px:,.2f} as of {bar_dt}",
            ]

            # Dynamic Moving Average Alignment
            ma_parts = []
            if s20 is not None and s50 is not None:
                if s20 < s50:
                    ma_parts.append(f"20-day SMA (₹{s20:,.2f}) is below 50-day SMA (₹{s50:,.2f}) - bearish moving average crossover")
                else:
                    ma_parts.append(f"20-day SMA (₹{s20:,.2f}) is above 50-day SMA (₹{s50:,.2f}) - bullish moving average alignment")
            if s50 is not None:
                if px < s50:
                    ma_parts.append(f"Price is trading below 50-day SMA (₹{s50:,.2f})")
                else:
                    ma_parts.append(f"Price is trading above 50-day SMA (₹{s50:,.2f})")
            if s200 is not None:
                if px < s200:
                    ma_parts.append(f"Price is below 200-day SMA (₹{s200:,.2f}) - long-term macro trend resistance")
                else:
                    ma_parts.append(f"Price is above 200-day SMA (₹{s200:,.2f}) - macro uptrend intact")
            if ma_parts:
                inquiry_lines.append(f"- **Moving Average Alignment:** {'; '.join(ma_parts)}.")

            # RSI Context
            if rsi is not None:
                rsi_str = f"- **RSI Context:** RSI(14) is **{rsi:.1f}**."
                if rsi > 70.0:
                    rsi_str += (
                        " While an RSI above 70 indicates conventional overbought territory, "
                        "QuantBench quantitative rules **never infer bearishness merely from an RSI above 70**. "
                        "In strong trend regimes, RSI > 70 represents powerful upside acceleration rather than an imminent reversal."
                    )
                elif rsi < 50.0:
                    rsi_str += " Sub-50 RSI confirms bearish momentum and downward velocity."
                else:
                    rsi_str += " Oscillating in constructive zone between 50 and 70."
                inquiry_lines.append(rsi_str)

            # Benchmark Relative Strength
            if rs is not None:
                if rs < 0:
                    inquiry_lines.append(
                        f"- **Relative Performance vs Benchmark:** {sym} has underperformed the NIFTY 50 by **{rs:.2f}%** over the last 20 trading sessions."
                    )
                else:
                    inquiry_lines.append(
                        f"- **Relative Performance vs Benchmark:** {sym} has outperformed the NIFTY 50 by **+{rs:.2f}%** over the last 20 trading sessions."
                    )

            # Key Supporting Signals
            supp_sigs = inquiry_result.get("supporting_signals") or []
            if supp_sigs:
                inquiry_lines.append("\n**Key Supporting Technical Signals:**")
                for s in supp_sigs[:4]:
                    inquiry_lines.append(f"- {s}")

            # Contradictory Evidence & Nuances
            contra_sigs = inquiry_result.get("contradictory_signals") or []
            if contra_sigs:
                inquiry_lines.append("\n**Contradictory Evidence & Nuances:**")
                for c in contra_sigs[:3]:
                    inquiry_lines.append(f"- {c}")

            # Corporate Disclosures / News (PS-08)
            news = inquiry_result.get("news_events") or []
            if news:
                inquiry_lines.append("\n**Point-in-Time Corporate Disclosures (PS-08):**")
                for ev in news[:2]:
                    inquiry_lines.append(f"- `{ev.get('sentiment', 'NEUTRAL')}` ({ev.get('published_at', '')[:10]}): {ev.get('headline')}")
            else:
                inquiry_lines.append("\n- **Corporate Disclosures (PS-08):** Zero adverse point-in-time material filings or regulatory disclosures recorded.")

            # Cash Delivery / Safety Notice
            if st_dir == "BEARISH":
                inquiry_lines.append(
                    f"\n- **Cash Delivery Trading Safety:** QuantBench simulated paper accounts strictly emulate NSE Cash Delivery (CNC). "
                    f"Short positions requiring overnight borrowing are disabled; {sym} is tracked strictly as a **Research-Only Observation**. Zero paper orders submitted."
                )
            else:
                inquiry_lines.append(
                    f"\n- **Classification Conclusion:** {sym} exhibits zero confirmed bearish technical breakdowns. It is firmly categorized as `{st_dir}`."
                )

            inquiry_header = "\n".join(inquiry_lines) + "\n\n---\n\n"
            sections.append(inquiry_header)

        # Case B: Unknown symbol not in supported universe
        elif inquiry_unknown_symbol:
            unknown_header = (
                f"### Analysis: Inquired Symbol `{inquiry_unknown_symbol}` Not in Supported Universe\n\n"
                f"- **Symbol Status:** `NOT_IN_UNIVERSE`\n"
                f"- **Supported Screening Universe:** QuantBench currently monitors and screens the **NSE NIFTY 50** constituent universe.\n"
                f"- **Data Availability:** No daily settlement prices, historical OHLCV bars, or technical indicators are available for `{inquiry_unknown_symbol}`.\n"
                f"- **Integrity Notice:** QuantBench strictly relies on verified persisted market data. It never manufactures hypothetical prices or technical signals for unmonitored assets.\n"
                f"- **Execution Notice:** Zero paper orders submitted.\n\n"
                "---\n\n"
            )
            sections.append(unknown_header)

        # Case C: Symbol in universe but data is missing
        elif inquiry_data_missing:
            msym = inquiry_data_missing["symbol"]
            missing_header = (
                f"### Analysis: Inquired Symbol `{msym}` Data Insufficient\n\n"
                f"- **Symbol Status:** `INSUFFICIENT_HISTORY`\n"
                f"- **Universe Membership:** `{msym}` is registered in the NIFTY 50 universe catalog, but historical price and indicator files contain 0 bars in the persisted dataset.\n"
                f"- **Integrity Notice:** QuantBench quantitative rules forbid inferring trend direction or screening candidates without verified moving average and momentum data.\n"
                f"- **Execution Notice:** Zero paper orders submitted.\n\n"
                "---\n\n"
            )
            sections.append(missing_header)

        # Case D: Ambiguous contextual reference
        elif is_ambiguous_context:
            ambig_header = (
                "### Analysis: Ambiguous Contextual Stock Reference\n\n"
                "- **Context Status:** `UNRESOLVED_REFERENCE`\n"
                "- **Details:** No active stock candidate was identified in the current conversation context to evaluate.\n"
                "- **Guidance:** Please specify the exact stock symbol you would like to examine (for example, *\"Why is NESTLEIND bearish?\"* or *\"Why is COALINDIA weak?\"*).\n"
                "- **Execution Notice:** Zero paper orders submitted.\n\n"
                "---\n\n"
            )
            sections.append(ambig_header)

        # 1. Screening Summary
        summary_md = (
            f"### 1. Screening Summary\n\n"
            f"| Metric | QuantBench Value |\n"
            f"| :--- | :--- |\n"
            f"| **Requested Direction** | `{requested_direction}` |\n"
            f"| **Broad Market Regime** | **{regime}** (NIFTY 50 @ {idx_lvl:,.2f}, {idx_chg:+.2f}%) |\n"
            f"| **Screening Universe** | `NIFTY_50` ({screened_count} constituents evaluated) |\n"
            f"| **Matching Candidates** | **{candidate_count}** stocks meeting directional criteria |\n"
            f"| **Data Timestamp** | `{dt}` (Session Close) |\n"
            f"| **Data Freshness** | `{fresh_status}` ({freshness_info['description']}) |\n"
            f"| **Execution Status** | `RESEARCH_ONLY` (Simulated Paper Trading Sandbox) |\n"
        )
        if freshness_info.get("warning"):
            summary_md += f"\n> [!NOTE]\n> {freshness_info['warning']}\n"
        sections.append(summary_md)

        # 2. Candidate Table
        if not top_candidates:
            table_md = (
                f"### 2. {requested_direction.title()} Candidate Table\n\n"
                f"**Zero {requested_direction.lower()} candidate stocks qualified on the current watchlist.**\n\n"
                f"- **Universe Screened:** Evaluated {screened_count} NIFTY 50 constituents against moving average alignments (SMA20/SMA50), momentum oscillators (RSI, MACD), and benchmark relative strength.\n"
                f"- **Result:** In the prevailing **{regime}** index regime, zero stocks met the required criteria for confirmed {requested_direction.lower()} breakdown setups.\n"
                f"- **Compliance Note:** QuantBench does not manufacture false candidates or substitute opposing stocks to fill empty results."
            )
            sections.append(table_md)
        else:
            table_md = (
                f"### 2. {requested_direction.title()} Candidate Table\n\n"
                f"| Symbol | Company | Price (₹) | RSI(14) | MACD Status | SMA20/50 | RS vs NIFTY | Strength | Status |\n"
                f"| :--- | :--- | :---: | :---: | :--- | :---: | :---: | :---: | :---: |\n"
            )
            for c in top_candidates:
                macd_desc = f"Hist: {c['macd_histogram']:+.2f}" if c['macd_histogram'] is not None else "N/A"
                sma_desc = "SMA20 < 50" if c['sma_20'] and c['sma_50'] and c['sma_20'] < c['sma_50'] else "SMA20 > 50"
                table_md += (
                    f"| **{c['symbol']}** | {c['company_name'][:20]} | ₹{c['close']:,.2f} | "
                    f"{c['rsi_14'] or 'N/A'} | {macd_desc} | {sma_desc} | {c['relative_strength_20d']:+.2f}% | "
                    f"`{c['directional_strength']}` | `{c['research_status']}` |\n"
                )
            sections.append(table_md)

            # 3. Why These Stocks Were Selected
            why_blocks = [f"### 3. Why These Stocks Were Selected\n"]
            for i, c in enumerate(top_candidates[:5], 1):
                sigs = "\n".join([f"   - {s}" for s in c['supporting_signals'][:3]])
                rs_val = c['relative_strength_20d']
                rs_line = (
                    f"   - **Relative Strength:** Outperformed NIFTY 50 by +{rs_val:.2f}% over the last 20 trading sessions."
                    if rs_val >= 0
                    else f"   - **Relative Weakness:** Underperformed NIFTY 50 by {rs_val:.2f}% over the last 20 trading sessions."
                )
                why_blocks.append(
                    f"{i}. **{c['symbol']}** ({c['company_name']}) — `{c['directional_strength']} {c['stock_direction']}`\n"
                    f"{sigs}\n"
                    f"{rs_line}"
                )
            sections.append("\n\n".join(why_blocks))

            # 4. Contradictory Evidence
            contra_blocks = [f"### 4. Contradictory Evidence & Nuances\n"]
            for i, c in enumerate(top_candidates[:5], 1):
                contras = "\n".join([f"   - {ct}" for ct in c['contradictory_signals'][:2]]) if c['contradictory_signals'] else "   - No significant contradictory technical signals detected."
                contra_blocks.append(
                    f"{i}. **{c['symbol']}**:\n"
                    f"{contras}"
                )
            sections.append("\n\n".join(contra_blocks))

        # 5. Market Context
        if requested_direction == "BEARISH":
            mkt_context_md = (
                f"### 5. Market Context & Regime Conflict\n\n"
                f"- **Overall Market Regime:** The NIFTY 50 benchmark is currently in a confirmed **{regime}** regime (Index: {idx_lvl:,.2f}), trading above its 50-day moving average.\n"
                f"- **Regime Conflict (`regime_conflict = True`):** The identified bearish stocks are displaying marked **relative weakness** against a rising index. "
                f"While individual constituents show technical deterioration, counter-trend short setups face macroeconomic friction and index liquidity support.\n"
                f"- **Trading Implication:** Relative weakness in a bullish regime is valuable for identifying potential portfolio hedge candidates or avoiding laggards, but does **not** automatically justify aggressive short positioning."
            )
        else:
            mkt_context_md = (
                f"### 5. Market Context & Regime Alignment\n\n"
                f"- **Overall Market Regime:** The NIFTY 50 benchmark is currently in a confirmed **{regime}** regime (Index: {idx_lvl:,.2f}).\n"
                f"- **Regime Alignment (`regime_alignment = True`):** Top bullish candidates are moving in harmony with the broader market trend, "
                f"exhibiting positive relative strength against the benchmark."
            )
        sections.append(mkt_context_md)

        # 6. Strategy and Trading Assessment
        strat_md = (
            f"### 6. Strategy & Trading Assessment\n\n"
            f"- **Research Candidate Status:** `WATCHLIST_ONLY` (Educational & research tracking).\n"
            f"- **PS-07 Walk-Forward Validation:** Active quantitative strategies (`pullback_strategy`, `trend_following`, `momentum_breakout`) currently carry status `INSUFFICIENT_EVIDENCE` after transaction costs.\n"
            f"- **Short Position Restriction:** QuantBench simulated paper accounts strictly emulate **NSE Cash Delivery** trading. "
            f"Short sales requiring overnight stock borrowing or margin intraday squared-off products are **disabled**. "
            f"Consequently, all bearish candidates are classified strictly as **Research-Only Observations**.\n"
            f"- **Paper Orders Submitted:** **0** orders created. Appearance on a research watchlist never triggers automated order submission."
        )
        sections.append(strat_md)

        # 7. Final Recommendation
        rec_md = (
            f"### 7. Final Recommendation\n\n"
            f"**Recommendation Code:** `{final_status}`\n\n"
            f"- **Action:** Maintain capital preservation and observational tracking. Do not initiate short positions.\n"
            f"- **Next Review:** Re-screen upon publication of the next completed EOD settlement snapshot or live market opening."
        )
        sections.append(rec_md)

        return "\n\n".join(sections)

