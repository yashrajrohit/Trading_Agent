"""
PS-04 Market Feed Valuation Adapter for PS-05 Portfolio Monitoring Engine.
Retrieves latest market observations from PS-04 ForwardDataRecorder / MarketFeedService,
evaluates exact freshness/staleness relative to monitoring timestamp and NSE market hours,
and strictly forbids inventing or zero-filling missing prices.
"""

import math
from datetime import datetime
from typing import Dict, List, Optional

from backend.market_feed.config.feed_config import DataMode, MarketFeedConfig, QualityStatus
from backend.market_feed.schemas.quote_schema import NormalizedQuote
from backend.market_feed.services.market_feed_service import MarketFeedService
from backend.market_feed.storage.forward_data_recorder import ForwardDataRecorder
from backend.paper_trading.market.market_session_manager import MarketSessionManager
from backend.portfolio_monitoring.config import PortfolioMonitoringConfig
from backend.portfolio_monitoring.schemas import (
    MarketMark,
    MonitoredPosition,
    PortfolioStateView,
    PortfolioValuationSummary,
    PositionMonitorStatus,
    ValuationStatus,
)
from backend.utils.helpers import MARKET_TZ, get_current_ist_time
from backend.utils.logger import get_logger

logger = get_logger("portfolio_valuation_service")


def _parse_iso(ts: Optional[str]) -> Optional[datetime]:
    if not ts:
        return None
    try:
        dt = datetime.fromisoformat(ts)
        if dt.tzinfo is None:
            dt = MARKET_TZ.localize(dt)
        return dt.astimezone(MARKET_TZ)
    except Exception:
        return None


class ValuationService:
    """
    Market valuation authority adapter wrapping PS-04 MarketFeedService & ForwardDataRecorder.
    Never invents missing prices and always surfaces STALE / PARTIALLY_STALE / MARKET_CLOSED / UNAVAILABLE.
    """

    def __init__(
        self,
        config: Optional[PortfolioMonitoringConfig] = None,
        market_feed_service: Optional[MarketFeedService] = None,
        recorder: Optional[ForwardDataRecorder] = None,
        session_manager: Optional[MarketSessionManager] = None,
    ):
        self.config = config or PortfolioMonitoringConfig()
        self.recorder = recorder or (
            market_feed_service.recorder if market_feed_service is not None else ForwardDataRecorder()
        )
        self.market_feed_service = market_feed_service
        self.session_manager = session_manager or MarketSessionManager()

    @staticmethod
    def _is_valid_price(val: Optional[float]) -> bool:
        return val is not None and not math.isnan(val) and not math.isinf(val) and float(val) > 0.0

    def fetch_latest_marks(
        self,
        symbols: List[str],
        as_of: Optional[datetime] = None,
        quote_overrides: Optional[Dict[str, NormalizedQuote]] = None,
        attempt_live_fetch: bool = False,
    ) -> Dict[str, MarketMark]:
        """
        Resolve latest valid PS-04 market mark per symbol.
        Uses `quote_overrides` first (for unit tests or fresh caller-supplied poll output),
        otherwise reads PS-04 `ForwardDataRecorder` (with optional live fetch if configured).
        """
        eval_dt = as_of or get_current_ist_time()
        unique_syms = sorted(set(symbols))
        marks: Dict[str, MarketMark] = {}
        if not unique_syms:
            return marks

        quotes_by_symbol: Dict[str, NormalizedQuote] = {}
        if quote_overrides:
            for s in unique_syms:
                if s in quote_overrides:
                    quotes_by_symbol[s] = quote_overrides[s]

        remaining = [s for s in unique_syms if s not in quotes_by_symbol]
        if remaining and attempt_live_fetch and self.market_feed_service is not None:
            try:
                live_quotes, _ = self.market_feed_service.fetch_and_validate_once(
                    symbols=remaining,
                    allow_when_market_closed=True,
                    record=True,
                )
                for q in live_quotes:
                    quotes_by_symbol[q.symbol] = q
                remaining = [s for s in unique_syms if s not in quotes_by_symbol]
            except Exception as exc:
                logger.warning(f"Live PS-04 feed fetch unavailable; falling back to stored PS-04 observations: {exc}")

        if remaining:
            # Prefer batched descending DB query on PS-04 table (no look-ahead, avoids ascending limit truncation)
            try:
                from backend.database.connection import get_db_session
                from backend.database.models import ForwardMarketObservationRecord

                eval_iso = eval_dt.astimezone(MARKET_TZ).isoformat()
                with get_db_session() as db:
                    rows = (
                        db.query(ForwardMarketObservationRecord)
                        .filter(
                            ForwardMarketObservationRecord.symbol.in_(remaining),
                            ForwardMarketObservationRecord.event_timestamp <= eval_iso,
                        )
                        .order_by(
                            ForwardMarketObservationRecord.event_timestamp.desc(),
                            ForwardMarketObservationRecord.id.desc(),
                        )
                        .limit(max(200, len(remaining) * 10))
                        .all()
                    )
                    for r in rows:
                        q = NormalizedQuote.model_validate_json(r.observation_json)
                        if q.symbol not in quotes_by_symbol:
                            quotes_by_symbol[q.symbol] = q
            except Exception as exc:
                logger.debug(f"Direct descending PS-04 query fallback to recorder.load_observations: {exc}")

            still_missing = [s for s in unique_syms if s not in quotes_by_symbol]
            if still_missing:
                stored = self.recorder.load_observations(limit=max(2000, len(still_missing) * 20))
                for obs in stored:
                    if obs.symbol not in still_missing:
                        continue
                    obs_t = _parse_iso(obs.event_timestamp)
                    if obs_t is not None and obs_t > eval_dt.astimezone(MARKET_TZ):
                        continue
                    prev = quotes_by_symbol.get(obs.symbol)
                    if prev is None or (obs.event_timestamp >= prev.event_timestamp):
                        quotes_by_symbol[obs.symbol] = obs

        phase = self.session_manager.get_session_phase(eval_dt)
        market_closed = not self.session_manager.is_regular_session_open(eval_dt)

        for sym in unique_syms:
            q = quotes_by_symbol.get(sym)
            if q is None:
                marks[sym] = MarketMark(
                    symbol=sym,
                    provider="UNAVAILABLE",
                    data_mode="UNKNOWN",
                    quality_status="MISSING",
                    freshness_category="MISSING",
                    is_valid=False,
                    issue_reason="No observation available in PS-04 feed.",
                )
                continue

            q_qual = q.quality_status.value if hasattr(q.quality_status, "value") else str(q.quality_status)
            q_mode = q.data_mode.value if hasattr(q.data_mode, "value") else str(q.data_mode)

            if not self._is_valid_price(q.last_price) or q_qual == QualityStatus.INVALID.value:
                marks[sym] = MarketMark(
                    symbol=sym,
                    price=None,
                    previous_close=q.previous_close if self._is_valid_price(q.previous_close) else None,
                    event_timestamp=q.event_timestamp,
                    received_timestamp=q.received_timestamp,
                    provider=q.provider,
                    data_mode=q_mode,
                    quality_status="INVALID",
                    freshness_category="INVALID",
                    is_valid=False,
                    issue_reason="; ".join(q.validation_issues) if q.validation_issues else "Invalid price in PS-04 quote.",
                )
                continue

            obs_dt = _parse_iso(q.event_timestamp) or _parse_iso(q.received_timestamp)
            age_sec: Optional[float] = None
            if obs_dt is not None:
                age_sec = max(0.0, (eval_dt.astimezone(MARKET_TZ) - obs_dt).total_seconds())
            elif q.freshness_seconds is not None:
                age_sec = max(0.0, float(q.freshness_seconds))

            val_cfg = self.config.valuation
            is_fresh = False
            is_delayed = False
            is_stale = False
            freshness_cat = "FRESH"

            if age_sec is None:
                is_stale = True
                freshness_cat = "STALE"
            elif q.is_stale or q_qual == QualityStatus.STALE.value or age_sec > val_cfg.stale_critical_seconds:
                # Distinguish normal closed-market previous close vs multi-day stale feed
                if (
                    market_closed
                    and val_cfg.treat_closed_market_as_normal
                    and phase in {"POST_MARKET", "PRE_MARKET", "WEEKEND", "HOLIDAY"}
                    and age_sec <= 72 * 3600
                    and obs_dt is not None
                    and obs_dt.date() >= eval_dt.date() if phase == "POST_MARKET" else (age_sec <= 72 * 3600)
                ):
                    # Check more strictly: in POST_MARKET today's close (~<12h), on weekend Friday close (~<=64h)
                    if (phase == "POST_MARKET" and obs_dt.date() == eval_dt.date()) or (
                        phase in {"WEEKEND", "PRE_MARKET", "HOLIDAY"} and age_sec <= 64 * 3600
                    ):
                        is_stale = False
                        is_delayed = True
                        freshness_cat = "MARKET_CLOSED_MARK"
                    else:
                        is_stale = True
                        freshness_cat = "STALE"
                else:
                    is_stale = True
                    freshness_cat = "STALE"
            elif q_mode == DataMode.DELAYED.value or q.is_delayed or age_sec > val_cfg.stale_warning_seconds:
                is_delayed = True
                freshness_cat = "DELAYED"
            else:
                is_fresh = True
                freshness_cat = "FRESH"

            marks[sym] = MarketMark(
                symbol=sym,
                price=float(q.last_price),
                previous_close=float(q.previous_close) if self._is_valid_price(q.previous_close) else None,
                event_timestamp=q.event_timestamp,
                received_timestamp=q.received_timestamp,
                provider=q.provider,
                data_mode=q_mode,
                quality_status=q_qual,
                freshness_seconds=round(age_sec, 2) if age_sec is not None else None,
                freshness_category=freshness_cat,
                is_fresh=is_fresh,
                is_delayed=is_delayed,
                is_stale=is_stale,
                is_valid=True,
                issue_reason="; ".join(q.validation_issues) if q.validation_issues else None,
            )

        return marks

    def summarize_portfolio_valuation(
        self,
        state: PortfolioStateView,
        positions: List[MonitoredPosition],
        as_of: Optional[datetime] = None,
    ) -> PortfolioValuationSummary:
        """Aggregate position marks into explicit portfolio valuation & staleness status."""
        eval_dt = as_of or get_current_ist_time()
        phase = self.session_manager.get_session_phase(eval_dt)
        market_closed = not self.session_manager.is_regular_session_open(eval_dt)

        latest_snaps = self.recorder.load_quality_snapshots(limit=1)
        default_feed_mode = latest_snaps[0].data_mode.value if latest_snaps else "UNKNOWN"
        notes: List[str] = []

        if not positions:
            if market_closed:
                notes.append(f"NSE market closed ({phase}); 0 open positions valued at cash balance.")
            else:
                notes.append("0 open positions; total equity equals authoritative PS-03 cash balance.")
            return PortfolioValuationSummary(
                account_id=state.account_id,
                valuation_status=ValuationStatus.EMPTY_PORTFOLIO,
                valuation_complete=True,
                is_provisional=False,
                is_market_closed=market_closed,
                cash_balance=state.current_cash,
                available_cash=state.available_cash,
                reserved_cash=state.reserved_cash,
                invested_cost_basis=0.0,
                known_market_value=0.0,
                total_market_value=0.0,
                total_equity=round(state.current_cash, 2),
                total_positions_count=0,
                feed_data_mode=default_feed_mode,
                session_phase=phase,
                status_notes=notes,
                as_of=eval_dt.isoformat(),
            )

        unpriced_cnt = sum(1 for p in positions if p.is_missing_price or p.market_value is None)
        stale_cnt = sum(1 for p in positions if p.status == PositionMonitorStatus.OPEN_STALE)
        delayed_cnt = sum(1 for p in positions if p.status == PositionMonitorStatus.OPEN_DELAYED)
        closed_mark_cnt = sum(1 for p in positions if p.status == PositionMonitorStatus.MARKET_CLOSED_MARK)
        fresh_cnt = sum(1 for p in positions if p.status == PositionMonitorStatus.OPEN_VALID)

        known_mv = round(sum(p.market_value for p in positions if p.market_value is not None), 2)
        invested_cost = round(sum(p.cost_basis for p in positions), 2)
        modes = sorted({p.data_mode for p in positions if p.data_mode and p.data_mode != "UNKNOWN"})
        feed_mode = modes[0] if len(modes) == 1 else ("MIXED" if len(modes) > 1 else default_feed_mode)

        if unpriced_cnt > 0:
            val_status = ValuationStatus.UNAVAILABLE
            valuation_complete = False
            is_provisional = True
            total_mv = None
            total_eq = None
            notes.append(
                f"{unpriced_cnt}/{len(positions)} open position(s) lack a valid PS-04 price; "
                "total market value and total equity cannot be certified without fabricating missing marks."
            )
        else:
            valuation_complete = True
            total_mv = known_mv
            total_eq = round(state.current_cash + known_mv, 2)
            if fresh_cnt == len(positions):
                val_status = ValuationStatus.COMPLETE_FRESH
                is_provisional = False
            elif stale_cnt == len(positions):
                val_status = ValuationStatus.STALE
                is_provisional = True
                notes.append("All open positions are valued using STALE PS-04 market observations.")
            elif stale_cnt > 0:
                val_status = ValuationStatus.PARTIALLY_STALE
                is_provisional = True
                notes.append(f"{stale_cnt}/{len(positions)} position(s) use STALE marks; total equity is provisional.")
            elif closed_mark_cnt == len(positions):
                val_status = ValuationStatus.MARKET_CLOSED
                is_provisional = True
                notes.append(f"Market closed ({phase}); valued using latest closing marks.")
            else:
                val_status = ValuationStatus.DELAYED
                is_provisional = True
                notes.append("Portfolio includes delayed PS-04 market marks (valuation is provisional).")

        return PortfolioValuationSummary(
            account_id=state.account_id,
            valuation_status=val_status,
            valuation_complete=valuation_complete,
            is_provisional=is_provisional,
            is_market_closed=market_closed,
            cash_balance=state.current_cash,
            available_cash=state.available_cash,
            reserved_cash=state.reserved_cash,
            invested_cost_basis=invested_cost,
            known_market_value=known_mv,
            total_market_value=total_mv,
            total_equity=total_eq,
            unpriced_positions_count=unpriced_cnt,
            stale_positions_count=stale_cnt,
            delayed_positions_count=delayed_cnt + closed_mark_cnt,
            fresh_positions_count=fresh_cnt,
            total_positions_count=len(positions),
            feed_data_mode=feed_mode,
            session_phase=phase,
            status_notes=notes,
            as_of=eval_dt.isoformat(),
        )
