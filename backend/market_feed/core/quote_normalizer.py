"""
Quote Normalizer for PS-04 Market Feed Engine.
Converts RawProviderQuote into strictly timezone-aware NormalizedQuote (Asia/Kolkata),
rejecting naive or ambiguous timestamps and preserving original provider symbols.
"""

from datetime import datetime
from typing import Optional, Tuple
import uuid

from backend.market_feed.config.feed_config import DataMode, QualityStatus
from backend.market_feed.core.symbol_resolver import SymbolResolver
from backend.market_feed.schemas.quote_schema import NormalizedQuote, RawProviderQuote
from backend.utils.helpers import MARKET_TZ, clean_numeric, get_current_ist_time


class QuoteNormalizer:
    """Stateless deterministic normalizer enforcing strict timezone and numeric hygiene."""

    def __init__(self, symbol_resolver: Optional[SymbolResolver] = None):
        self.symbol_resolver = symbol_resolver or SymbolResolver()

    @staticmethod
    def parse_strict_aware_timestamp(ts_str: Optional[str]) -> Tuple[Optional[datetime], Optional[str]]:
        """
        Require explicitly timezone-aware ISO timestamp (converted to Asia/Kolkata).
        Naive timestamps are rejected rather than silently assumed.
        """
        if not ts_str or not str(ts_str).strip():
            return None, "MISSING_TIMESTAMP"
        try:
            dt = datetime.fromisoformat(str(ts_str).strip())
        except Exception:
            return None, f"UNPARSEABLE_TIMESTAMP: {ts_str}"

        if dt.tzinfo is None or dt.tzinfo.utcoffset(dt) is None:
            return None, f"NAIVE_TIMESTAMP_REJECTED: '{ts_str}' lacks explicit timezone offset"

        return dt.astimezone(MARKET_TZ), None

    def normalize(
        self,
        raw: RawProviderQuote,
        as_of: Optional[datetime] = None,
    ) -> Tuple[Optional[NormalizedQuote], Optional[str]]:
        """
        Normalize a single RawProviderQuote.
        Returns (NormalizedQuote, None) or (None_with_rejected_reason) if non-constructible.
        """
        proc_dt = (as_of.astimezone(MARKET_TZ) if (as_of and as_of.tzinfo) else get_current_ist_time())
        proc_iso = proc_dt.isoformat()

        ok_sym, yahoo_sym, nse_sym, isin, sym_err = self.symbol_resolver.resolve(raw.provider_symbol)
        if not ok_sym or not yahoo_sym or not nse_sym:
            return None, sym_err or f"SYMBOL_RESOLUTION_FAILED: {raw.provider_symbol}"

        evt_dt, evt_err = self.parse_strict_aware_timestamp(raw.event_timestamp)
        recv_dt, recv_err = self.parse_strict_aware_timestamp(raw.received_timestamp)
        prov_dt, prov_err = (
            self.parse_strict_aware_timestamp(raw.provider_timestamp)
            if raw.provider_timestamp is not None
            else (evt_dt, None)
        )

        issues = []
        if evt_err:
            issues.append(evt_err)
        if recv_err:
            issues.append(recv_err)
        if prov_err:
            issues.append(prov_err)

        last_px = clean_numeric(raw.last_price)
        opn_px = clean_numeric(raw.open)
        high_px = clean_numeric(raw.high)
        low_px = clean_numeric(raw.low)
        prev_c = clean_numeric(raw.previous_close)
        vol = clean_numeric(raw.traded_volume)
        cum_vol = clean_numeric(raw.cumulative_volume)
        bid_px = clean_numeric(raw.bid_price)
        ask_px = clean_numeric(raw.ask_price)
        bid_q = clean_numeric(raw.bid_quantity)
        ask_q = clean_numeric(raw.ask_quantity)

        if last_px is None or last_px <= 0:
            # Construct INVALID sentinel quote safely using 0.0 placeholder only for audit trace?
            # Never pass 0.0 as valid; store quality_status=INVALID explicitly with issues!
            last_px_val = float(last_px) if last_px is not None else 0.0
            issues.append(f"NON_POSITIVE_OR_MISSING_LAST_PRICE ({raw.last_price})")
        else:
            last_px_val = float(last_px)

        evt_iso = evt_dt.isoformat() if evt_dt else proc_iso
        recv_iso = recv_dt.isoformat() if recv_dt else proc_iso
        prov_iso = prov_dt.isoformat() if prov_dt else None

        freshness_sec = max(0.0, (proc_dt - evt_dt).total_seconds()) if evt_dt else 999999.0
        proc_delay = max(0.0, (proc_dt - recv_dt).total_seconds()) if recv_dt else 0.0

        obs_id = (
            f"OBS_{nse_sym}_{(evt_dt or proc_dt).strftime('%Y%m%d_%H%M%S')}_"
            f"{uuid.uuid4().hex[:6].upper()}"
        )

        norm = NormalizedQuote(
            observation_id=obs_id,
            symbol=yahoo_sym,
            canonical_symbol=nse_sym,
            original_provider_symbol=raw.provider_symbol,
            exchange=raw.exchange,
            instrument_id=isin,
            last_price=last_px_val,
            open=opn_px,
            high=high_px,
            low=low_px,
            previous_close=prev_c,
            traded_volume=vol,
            cumulative_volume=cum_vol,
            volume_available=(vol is not None and vol >= 0),
            bid_price=bid_px,
            ask_price=ask_px,
            bid_quantity=bid_q,
            ask_quantity=ask_q,
            event_timestamp=evt_iso,
            provider_timestamp=prov_iso,
            received_timestamp=recv_iso,
            processed_timestamp=proc_iso,
            provider=raw.provider,
            data_mode=raw.data_mode,
            quality_status=QualityStatus.INVALID if issues else QualityStatus.VALID,
            is_fresh=False,
            is_stale=True,
            is_delayed=(raw.data_mode in {DataMode.DELAYED, DataMode.END_OF_DAY, DataMode.HISTORICAL}),
            freshness_seconds=round(freshness_sec, 3),
            processing_delay_seconds=round(proc_delay, 3),
            validation_issues=issues,
            metadata=dict(raw.raw_metadata),
        )
        return norm, ("; ".join(issues) if issues else None)

