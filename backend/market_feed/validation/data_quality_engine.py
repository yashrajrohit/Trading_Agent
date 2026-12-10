"""
Data Quality Engine, Timestamp/Volume Validator, Freshness Classifier,
and Rule-Based Anomaly Detector for PS-04 Market Feed Engine.
Separates freshness thresholds strictly per verified DataMode and never fabricates volume.
"""

from datetime import datetime
from typing import Dict, Optional, Tuple

from backend.market_feed.config.feed_config import (
    DataMode,
    MarketFeedConfig,
    QualityStatus,
)
from backend.market_feed.schemas.quote_schema import NormalizedQuote
from backend.utils.helpers import MARKET_TZ, get_current_ist_time


class DataQualityEngine:
    """Validates NormalizedQuotes against price, OHLC, timestamp, volume, freshness & anomaly rules."""

    def __init__(self, config: Optional[MarketFeedConfig] = None):
        self.config = config or MarketFeedConfig()
        # Stateful per-symbol cache for duplicate, out-of-order, cumulative volume & jump detection
        self._last_seen_quote: Dict[str, NormalizedQuote] = {}

    def validate(
        self,
        quote: NormalizedQuote,
        as_of: Optional[datetime] = None,
    ) -> Tuple[NormalizedQuote, bool, bool]:
        """
        Validate `quote` and assign QualityStatus, freshness metrics, and anomaly flags.
        Returns (updated_quote, is_duplicate_event, is_out_of_order).
        """
        now_dt = (as_of.astimezone(MARKET_TZ) if (as_of and as_of.tzinfo) else get_current_ist_time())
        issues = list(quote.validation_issues)
        anomalies = list(quote.anomaly_flags)

        # 1. Timestamp skew & ordering checks
        try:
            evt_dt = datetime.fromisoformat(quote.event_timestamp).astimezone(MARKET_TZ)
        except Exception:
            evt_dt = None
            issues.append("INVALID_EVENT_TIMESTAMP")

        is_duplicate = False
        is_out_of_order = False
        prev_q = self._last_seen_quote.get(quote.symbol)

        if evt_dt is not None:
            future_skew = (evt_dt - now_dt).total_seconds()
            if future_skew > self.config.freshness.max_future_clock_skew_seconds:
                issues.append(f"FUTURE_TIMESTAMP (+{future_skew:.1f}s ahead of clock)")

            if prev_q is not None:
                prev_evt = datetime.fromisoformat(prev_q.event_timestamp).astimezone(MARKET_TZ)
                if evt_dt < prev_evt:
                    is_out_of_order = True
                    anomalies.append(f"OUT_OF_ORDER_EVENT (prev={prev_q.event_timestamp}, cur={quote.event_timestamp})")
                elif evt_dt == prev_evt:
                    # Identical timestamp & identical price -> duplicate event!
                    if abs(quote.last_price - prev_q.last_price) < 1e-9 and quote.traded_volume == prev_q.traded_volume:
                        is_duplicate = True
                    elif self.config.anomalies.flag_repeated_identical_timestamp:
                        anomalies.append("REPEATED_IDENTICAL_TIMESTAMP_WITH_CHANGED_FIELDS")

        # 2. Price & OHLC validation
        if quote.last_price <= 0:
            issues.append(f"INVALID_LAST_PRICE: {quote.last_price}")

        for fld_name, val in [("open", quote.open), ("high", quote.high), ("low", quote.low), ("previous_close", quote.previous_close)]:
            if val is not None and val <= 0:
                issues.append(f"NON_POSITIVE_{fld_name.upper()}: {val}")

        if quote.high is not None and quote.low is not None and quote.high < quote.low:
            issues.append(f"INVALID_HIGH_LOW: high={quote.high} < low={quote.low}")

        if quote.high is not None and quote.low is not None:
            tol_hi = quote.high * 1.001
            tol_lo = quote.low * 0.999
            if quote.last_price > tol_hi or quote.last_price < tol_lo:
                issues.append(f"LAST_PRICE_OUTSIDE_HIGH_LOW ({quote.last_price} vs [{quote.low}, {quote.high}])")
            if quote.open is not None and (quote.open > tol_hi or quote.open < tol_lo):
                issues.append(f"OPEN_OUTSIDE_HIGH_LOW ({quote.open} vs [{quote.low}, {quote.high}])")

        # 3. Volume validation (never fabricate unavailable volume)
        vol_available = quote.volume_available
        if quote.traded_volume is not None and quote.traded_volume < 0:
            issues.append(f"NEGATIVE_VOLUME: {quote.traded_volume}")
            vol_available = False
        if quote.cumulative_volume is not None:
            if quote.cumulative_volume < 0:
                issues.append(f"NEGATIVE_CUMULATIVE_VOLUME: {quote.cumulative_volume}")
            elif (
                prev_q is not None
                and prev_q.cumulative_volume is not None
                and evt_dt is not None
                and quote.event_timestamp[:10] == prev_q.event_timestamp[:10]
                and quote.cumulative_volume < prev_q.cumulative_volume
                and self.config.anomalies.flag_volume_reset
            ):
                anomalies.append(
                    f"INTRADAY_CUMULATIVE_VOLUME_DECREASE ({quote.cumulative_volume} < {prev_q.cumulative_volume})"
                )

        # 4. Rule-Based Anomaly Detection (genuine jumps flagged for audit, NOT silently rejected)
        ref_prev = quote.previous_close or (prev_q.last_price if prev_q else None)
        if ref_prev and ref_prev > 0 and quote.last_price > 0:
            jump_pct = abs((quote.last_price - ref_prev) / ref_prev) * 100.0
            if jump_pct >= self.config.anomalies.max_single_jump_extreme_pct:
                anomalies.append(f"EXTREME_PRICE_JUMP_UNVERIFIED ({jump_pct:.1f}% vs prior {ref_prev})")
            elif jump_pct >= self.config.anomalies.max_single_jump_warning_pct:
                anomalies.append(f"LARGE_PRICE_JUMP_GAP ({jump_pct:.1f}% vs prior {ref_prev})")

        # 5. Freshness Classification separated strictly by verified DataMode
        age_sec = max(0.0, (now_dt - evt_dt).total_seconds()) if evt_dt is not None else 999999.0
        ft = self.config.freshness
        if quote.data_mode == DataMode.REALTIME:
            max_age = float(ft.realtime_max_age_seconds)
            cat = "REALTIME"
        elif quote.data_mode == DataMode.DELAYED:
            max_age = float(ft.delayed_max_age_seconds)
            cat = "DELAYED_INTRADAY"
        elif quote.data_mode == DataMode.END_OF_DAY:
            max_age = float(ft.eod_max_age_hours * 3600)
            cat = "END_OF_DAY"
        elif quote.data_mode == DataMode.HISTORICAL:
            max_age = float(ft.historical_max_age_days * 86400)
            cat = "HISTORICAL"
        else:
            max_age = 0.0
            cat = "UNKNOWN"

        is_stale = (evt_dt is None) or (age_sec > max_age)
        is_fresh = not is_stale and (len(issues) == 0)

        # Final Quality Status resolution
        if issues:
            q_status = QualityStatus.INVALID
        elif is_stale:
            q_status = QualityStatus.STALE
        elif anomalies:
            q_status = QualityStatus.WARNING
        else:
            q_status = QualityStatus.VALID

        updated = quote.model_copy(
            update={
                "volume_available": vol_available,
                "quality_status": q_status,
                "is_fresh": is_fresh,
                "is_stale": is_stale,
                "freshness_seconds": round(age_sec, 3),
                "freshness_category": cat,
                "validation_issues": issues,
                "anomaly_flags": anomalies,
            }
        )

        # Update last_seen only if non-invalid and NOT out-of-order (never overwrite newer quote!)
        if q_status != QualityStatus.INVALID and not is_out_of_order:
            self._last_seen_quote[updated.symbol] = updated

        return updated, is_duplicate, is_out_of_order

