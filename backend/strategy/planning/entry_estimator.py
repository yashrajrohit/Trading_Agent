"""
Strategy-Specific Entry Estimator for PS-02 Trade Planning Engine.
"""

from typing import Tuple, Optional
import math
from backend.utils.helpers import clean_numeric
from backend.watchlist.schemas.watchlist_schema import WatchlistCandidate
from backend.strategy.strategy_config import StrategyConfig
from backend.strategy.schemas.signal_schema import StrategySignal
from backend.strategy.schemas.strategy_schema import MarketContext


class EntryEstimator:
    """Determines theoretical daily-bar entry price and validates entry staleness."""

    def __init__(self, config: Optional[StrategyConfig] = None):
        self.config = config or StrategyConfig()

    def estimate_entry(
        self,
        signal: StrategySignal,
        candidate: WatchlistCandidate,
        market_context: MarketContext,
    ) -> Tuple[Optional[float], str, Optional[str]]:
        """
        Return (entry_price, entry_method, error_if_invalid).
        """
        ref_price = clean_numeric(signal.reference_price)
        if ref_price is None or math.isnan(ref_price) or math.isinf(ref_price) or ref_price <= 0:
            return None, "NONE", "INVALID_REFERENCE_PRICE"

        # Check staleness against watchlist hypothetical_entry if available
        wl_entry = clean_numeric(candidate.hypothetical_entry)
        if wl_entry is not None and wl_entry > 0:
            dev_pct = abs((ref_price / wl_entry) - 1.0) * 100.0
            if dev_pct > self.config.max_entry_deviation_pct:
                return (
                    None,
                    "STALE_ENTRY",
                    f"STALE_ENTRY: Reference price ₹{ref_price:.2f} deviated {dev_pct:.2f}% from watchlist entry ₹{wl_entry:.2f} (> {self.config.max_entry_deviation_pct}%)",
                )

        sid = signal.strategy_id.lower()
        if sid == "breakout":
            res = clean_numeric(signal.supporting_indicators.get("prior_resistance"))
            if res is not None and res > 0:
                trigger_lvl = res * (1.0 + self.config.breakout_buffer_pct / 100.0)
                entry = round(max(ref_price, trigger_lvl), 2)
                return entry, f"BREAKOUT_TRIGGER_ABOVE_RES_{self.config.breakout_buffer_pct}PCT", None
            return round(ref_price, 2), "NEXT_SESSION_BREAKOUT_REF", None

        if sid == "pullback":
            return round(ref_price, 2), "PULLBACK_RECOVERY_TRIGGER", None

        if sid == "mean_reversion":
            return round(ref_price, 2), "REVERSAL_CONFIRMATION_REF", None

        if sid == "momentum":
            return round(ref_price, 2), "MOMENTUM_CONTINUATION_REF", None

        # Default trend_following
        return round(ref_price, 2), "TREND_CONTINUATION_REF", None

