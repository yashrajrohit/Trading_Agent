"""
PS-03 Paper Trading Bridge Adapter for PS-04 Market Feed Engine.
Converts validated NormalizedQuotes into PS-03 MarketQuotes, prevents duplicate/out-of-order
delivery, freezes risk-increasing cycles on critical quality failure, and enforces SIGNAL_ONLY default.
"""

from datetime import datetime
from typing import Dict, List, Optional, Set, Any

from backend.market_feed.config.feed_config import QualityStatus
from backend.market_feed.schemas.quote_schema import NormalizedQuote, PollCycleSummary
from backend.paper_trading.config.paper_config import PaperExecutionMode
from backend.paper_trading.schemas.fill_schema import MarketQuote
from backend.paper_trading.services.paper_trading_service import PaperTradingService
from backend.utils.helpers import MARKET_TZ, get_current_ist_time
from backend.utils.logger import get_logger

logger = get_logger("paper_feed_integration")


class PaperTradingFeedBridge:
    """Feeds validated PS-04 market observations safely into PS-03 PaperTradingService."""

    def __init__(self, paper_service: Optional[PaperTradingService] = None):
        self.paper_service = paper_service or PaperTradingService()
        self._processed_observation_ids: Set[str] = set()
        self._latest_event_ts_by_symbol: Dict[str, str] = {}

    @staticmethod
    def to_paper_market_quote(nq: NormalizedQuote) -> MarketQuote:
        """Translate PS-04 NormalizedQuote to PS-03 MarketQuote preserving full staleness & quality metadata."""
        return MarketQuote(
            symbol=nq.symbol,
            exchange=nq.exchange,
            last_price=nq.last_price,
            open_price=nq.open,
            high_price=nq.high,
            low_price=nq.low,
            prev_close=nq.previous_close,
            bid_price=nq.bid_price,
            ask_price=nq.ask_price,
            traded_volume=nq.traded_volume,
            cumulative_volume=nq.cumulative_volume,
            timestamp=nq.event_timestamp,
            source=f"{nq.provider}:{nq.data_mode.value}",
            data_quality=nq.quality_status.value,
            is_stale=nq.is_stale,
            is_volume_reliable=nq.volume_available,
            metadata={
                "observation_id": nq.observation_id,
                "canonical_symbol": nq.canonical_symbol,
                "freshness_seconds": nq.freshness_seconds,
                "anomaly_flags": nq.anomaly_flags,
            },
        )

    def push_validated_quotes(
        self,
        account_id: str,
        quotes: List[NormalizedQuote],
        summary: Optional[PollCycleSummary] = None,
        as_of: Optional[datetime] = None,
    ) -> Dict[str, Any]:
        """
        Deliver validated quotes to PaperTradingEngine with idempotency, out-of-order guard,
        and fail-safe stale/invalid filtering.
        """
        now_dt = (as_of.astimezone(MARKET_TZ) if (as_of and as_of.tzinfo) else get_current_ist_time())
        accepted_quotes: Dict[str, MarketQuote] = {}
        skipped_duplicates = 0
        skipped_out_of_order = 0
        blocked_invalid_or_stale = 0

        for nq in quotes:
            if nq.observation_id in self._processed_observation_ids:
                skipped_duplicates += 1
                continue

            prev_ts = self._latest_event_ts_by_symbol.get(nq.symbol)
            if prev_ts and nq.event_timestamp < prev_ts:
                skipped_out_of_order += 1
                continue

            self._processed_observation_ids.add(nq.observation_id)

            # Never feed INVALID observations as tradable quotes into PaperTradingEngine
            if nq.quality_status == QualityStatus.INVALID or nq.last_price <= 0:
                blocked_invalid_or_stale += 1
                continue

            self._latest_event_ts_by_symbol[nq.symbol] = nq.event_timestamp
            mq = self.to_paper_market_quote(nq)
            if nq.is_stale or nq.quality_status == QualityStatus.STALE:
                blocked_invalid_or_stale += 1
                # Update cache explicitly marked stale so PaperTradingEngine blocks new MARKET/BUY
                # while exposing valuation uncertainty cleanly
                self.paper_service.broker.market_feed.push_quote(mq, as_of=now_dt)
            else:
                accepted_quotes[nq.symbol] = mq

        if accepted_quotes:
            self.paper_service.process_quotes(account_id, accepted_quotes, as_of=now_dt)

        return {
            "account_id": account_id,
            "pushed_valid_fresh": len(accepted_quotes),
            "blocked_stale_or_invalid": blocked_invalid_or_stale,
            "skipped_duplicates": skipped_duplicates,
            "skipped_out_of_order": skipped_out_of_order,
            "critical_quality_freeze": bool(summary.critical_quality_freeze) if summary else False,
        }

    def run_signal_only_forward_cycle(
        self,
        account_id: str,
        quotes: List[NormalizedQuote],
        summary: PollCycleSummary,
        trading_date: Optional[str] = None,
        as_of: Optional[datetime] = None,
        watchlist: Optional[Any] = None,
    ) -> Dict[str, Any]:
        """
        Safe scheduled forward paper cycle strictly in SIGNAL_ONLY mode.
        Blocks cycle cleanly when critical feed freeze is active or zero fresh quotes arrived,
        preserving account and kill-switch state.
        """
        push_res = self.push_validated_quotes(account_id, quotes, summary=summary, as_of=as_of)

        if summary.critical_quality_freeze or push_res["pushed_valid_fresh"] == 0:
            return {
                "status": "SKIPPED_FEED_UNHEALTHY_OR_STALE",
                "account_id": account_id,
                "mode": PaperExecutionMode.SIGNAL_ONLY.value,
                "signals_saved": 0,
                "orders_submitted": 0,
                "push_summary": push_res,
            }

        cyc = self.paper_service.engine.run_strategy_cycle(
            account_id=account_id,
            trading_date=trading_date,
            mode=PaperExecutionMode.SIGNAL_ONLY,
            confirm_automated=False,
            as_of=as_of,
            watchlist=watchlist,
        )
        cyc["push_summary"] = push_res
        return cyc

