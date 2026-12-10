"""
Feed Coordinator for PS-04 Market Feed Engine.
Coordinates polling, retries with exponential backoff & jitter, circuit-breaker failover,
bounded event buffering, quote normalization, data-quality validation, and forward recording.
"""

import queue
import random
import time
import uuid
from datetime import datetime
from typing import Dict, List, Optional, Tuple

from backend.market_feed.config.feed_config import DataMode, MarketFeedConfig, QualityStatus
from backend.market_feed.core.quote_normalizer import QuoteNormalizer
from backend.market_feed.core.symbol_resolver import SymbolResolver
from backend.market_feed.providers.base_provider import BaseMarketFeedProvider
from backend.market_feed.providers.provider_registry import ProviderRegistry
from backend.market_feed.schemas.quote_schema import (
    NormalizedQuote,
    PollCycleSummary,
    RawProviderQuote,
)
from backend.market_feed.storage.forward_data_recorder import ForwardDataRecorder
from backend.market_feed.validation.data_quality_engine import DataQualityEngine
from backend.paper_trading.market.market_session_manager import MarketSessionManager
from backend.utils.helpers import MARKET_TZ, get_current_ist_time
from backend.utils.logger import get_logger

logger = get_logger("feed_coordinator")


class FeedCoordinator:
    """Orchestrates validated batch retrieval and failover across registered providers."""

    def __init__(
        self,
        config: Optional[MarketFeedConfig] = None,
        registry: Optional[ProviderRegistry] = None,
        symbol_resolver: Optional[SymbolResolver] = None,
        quality_engine: Optional[DataQualityEngine] = None,
        recorder: Optional[ForwardDataRecorder] = None,
        session_manager: Optional[MarketSessionManager] = None,
        sleep_fn=time.sleep,
        seed: int = 42,
    ):
        self.config = config or MarketFeedConfig()
        self.symbol_resolver = symbol_resolver or SymbolResolver(universe=self.config.universe)
        self.registry = registry or ProviderRegistry(config=self.config, market_data_service=self.symbol_resolver.market_data_service)
        self.normalizer = QuoteNormalizer(symbol_resolver=self.symbol_resolver)
        self.quality_engine = quality_engine or DataQualityEngine(config=self.config)
        self.recorder = recorder or ForwardDataRecorder()
        self.session_manager = session_manager or MarketSessionManager()
        self._sleep = sleep_fn
        self._rng = random.Random(seed)
        self._quote_cache: Dict[str, NormalizedQuote] = {}
        self._bounded_queue: queue.Queue = queue.Queue(maxsize=self.config.max_queue_size)
        self._last_poll_at: Dict[str, float] = {}
        self.critical_quality_freeze: bool = False

    def _select_provider_chain(self) -> List[BaseMarketFeedProvider]:
        chain: List[BaseMarketFeedProvider] = []
        primary = self.registry.get(self.config.primary_provider)
        if primary is not None:
            chain.append(primary)
        for fb_name in self.config.fallback_providers:
            fb = self.registry.get(fb_name)
            if fb is None:
                continue
            if primary and not self.registry.are_modes_compatible(primary.capabilities.data_mode, fb.capabilities.data_mode):
                logger.warning(
                    f"[FeedCoordinator] Skipping incompatible fallback provider '{fb_name}' "
                    f"({fb.capabilities.data_mode.value} vs primary {primary.capabilities.data_mode.value})"
                )
                continue
            chain.append(fb)
        return chain

    def _fetch_with_backoff(
        self,
        provider: BaseMarketFeedProvider,
        symbols: List[str],
        as_of: Optional[datetime] = None,
    ) -> Tuple[Optional[Dict[str, RawProviderQuote]], Optional[str]]:
        if provider.is_circuit_open(as_of=as_of):
            return None, f"CIRCUIT_OPEN for '{provider.config.provider_name}'"

        # Enforce provider minimum poll interval / rate-limit spacing if configured cleanly
        bo = self.config.backoff
        last_err: Optional[str] = None
        for attempt in range(bo.max_retries + 1):
            try:
                provider.connect()
                quotes = provider.get_quotes(symbols)
                return quotes, None
            except Exception as exc:
                last_err = str(exc)
                if attempt < bo.max_retries:
                    delay = bo.base_delay_seconds * (bo.backoff_factor ** attempt)
                    jitter = self._rng.uniform(0.0, bo.max_jitter_seconds)
                    self._sleep(delay + jitter)
        return None, last_err or "UNKNOWN_PROVIDER_ERROR"

    def poll_once(
        self,
        symbols: Optional[List[str]] = None,
        session_id: Optional[str] = None,
        allow_when_market_closed: Optional[bool] = None,
        as_of: Optional[datetime] = None,
        record: Optional[bool] = None,
    ) -> Tuple[List[NormalizedQuote], PollCycleSummary]:
        """
        Execute one deterministic polling cycle across configured primary/compatible-fallback
        providers, normalize timestamps & symbols, run DataQualityEngine, and persist forward data.
        """
        now_ist = MarketSessionManager.ensure_ist(as_of)
        now_iso = now_ist.isoformat()
        target_syms = sorted(symbols) if symbols is not None else self.symbol_resolver.get_expected_universe_symbols()
        allow_closed = (
            self.config.allow_closed_market_maintenance
            if allow_when_market_closed is None
            else allow_when_market_closed
        )

        # Market-closed skip unless maintenance polling explicitly allowed
        phase = self.session_manager.get_session_phase(now_ist)
        if not allow_closed and not self.session_manager.is_regular_session_open(now_ist):
            summary = PollCycleSummary(
                snapshot_id=f"FQS_{uuid.uuid4().hex[:10].upper()}",
                session_id=session_id,
                provider=self.config.primary_provider,
                data_mode=DataMode.UNKNOWN,
                captured_at=now_iso,
                expected_count=0,  # Closed sessions never inflate missing-quote denominator!
                received_count=0,
                valid_count=0,
                warning_count=0,
                stale_count=0,
                invalid_count=0,
                missing_count=0,
                completion_pct=100.0,
            )
            return [], summary

        chain = self._select_provider_chain()
        if not chain:
            raise RuntimeError(f"No valid providers configured in ProviderRegistry (primary='{self.config.primary_provider}').")

        raw_map: Optional[Dict[str, RawProviderQuote]] = None
        used_provider: BaseMarketFeedProvider = chain[0]
        fallback_used = False

        for idx, prov in enumerate(chain):
            res_map, err = self._fetch_with_backoff(prov, target_syms, as_of=now_ist)
            if res_map is not None:
                raw_map = res_map
                used_provider = prov
                fallback_used = idx > 0
                if fallback_used:
                    self.recorder.save_incident(
                        incident_type="PROVIDER_FAILOVER",
                        severity="WARNING",
                        message=f"Switched from '{chain[0].config.provider_name}' to compatible fallback '{prov.config.provider_name}'.",
                        provider=prov.config.provider_name,
                        session_id=session_id,
                        as_of=now_ist,
                    )
                break
            else:
                self.recorder.save_incident(
                    incident_type="PROVIDER_FAILURE",
                    severity="ERROR",
                    message=f"Provider '{prov.config.provider_name}' poll failed: {err}",
                    provider=prov.config.provider_name,
                    session_id=session_id,
                    as_of=now_ist,
                )

        if raw_map is None:
            # Complete failure of primary + fallbacks -> raise incident, zero fake quotes!
            self.critical_quality_freeze = True
            self.recorder.save_gaps_batch(
                target_syms, now_ist.strftime("%Y-%m-%d"), used_provider.config.provider_name,
                gap_reason="ALL_PROVIDERS_FAILED", session_id=session_id, as_of=now_ist,
            )
            summary = PollCycleSummary(
                snapshot_id=f"FQS_{uuid.uuid4().hex[:10].upper()}",
                session_id=session_id,
                provider=used_provider.config.provider_name,
                fallback_used=fallback_used,
                data_mode=used_provider.capabilities.data_mode,
                captured_at=now_iso,
                expected_count=len(target_syms),
                received_count=0,
                valid_count=0,
                warning_count=0,
                stale_count=0,
                invalid_count=0,
                missing_count=len(target_syms),
                completion_pct=0.0,
                missing_symbols=target_syms,
                critical_quality_freeze=True,
            )
            self.recorder.save_quality_snapshot(summary)
            self.recorder.save_provider_health(used_provider.health_check(as_of=now_ist), now_iso)
            return [], summary

        # Normalize & validate every received observation
        validated: List[NormalizedQuote] = []
        valid_cnt = warning_cnt = stale_cnt = invalid_cnt = 0
        dup_skipped = out_of_order_cnt = overflow_cnt = 0
        stale_syms: List[str] = []
        invalid_syms: List[str] = []
        seen_canon: set = set()

        for sym in target_syms:
            raw_q = raw_map.get(sym)
            if raw_q is None:
                continue
            norm_q, norm_err = self.normalizer.normalize(raw_q, as_of=now_ist)
            if norm_q is None:
                invalid_cnt += 1
                invalid_syms.append(sym)
                self.recorder.save_incident(
                    incident_type="NORMALIZATION_ERROR",
                    severity="WARNING",
                    message=norm_err or "Failed quote normalization",
                    provider=used_provider.config.provider_name,
                    symbol=sym,
                    session_id=session_id,
                    as_of=now_ist,
                )
                continue

            q_val, is_dup, is_ooo = self.quality_engine.validate(norm_q, as_of=now_ist)
            seen_canon.add(q_val.symbol)
            if is_dup:
                dup_skipped += 1
            if is_ooo:
                out_of_order_cnt += 1

            # Bounded backpressure enqueue
            try:
                self._bounded_queue.put_nowait(q_val)
            except queue.Full:
                overflow_cnt += 1

            if q_val.quality_status == QualityStatus.VALID:
                valid_cnt += 1
            elif q_val.quality_status == QualityStatus.WARNING:
                warning_cnt += 1
            elif q_val.quality_status == QualityStatus.STALE:
                stale_cnt += 1
                stale_syms.append(q_val.symbol)
            else:
                invalid_cnt += 1
                invalid_syms.append(q_val.symbol)

            if not is_ooo and q_val.quality_status != QualityStatus.INVALID:
                self._quote_cache[q_val.symbol] = q_val
            validated.append(q_val)

        missing_syms = [s for s in target_syms if s not in seen_canon]
        comp_pct = round(((len(target_syms) - len(missing_syms)) / max(1, len(target_syms))) * 100.0, 2)
        critical_freeze = (
            comp_pct < self.config.critical_completion_floor_pct
            or (valid_cnt + warning_cnt == 0 and len(target_syms) > 0)
        )
        self.critical_quality_freeze = critical_freeze

        if critical_freeze:
            self.recorder.save_incident(
                incident_type="CRITICAL_QUALITY_FREEZE",
                severity="CRITICAL",
                message=(
                    f"Feed quality critical: completion={comp_pct}% (valid={valid_cnt}, warn={warning_cnt}, "
                    f"stale={stale_cnt}, invalid={invalid_cnt}, missing={len(missing_syms)})"
                ),
                provider=used_provider.config.provider_name,
                session_id=session_id,
                as_of=now_ist,
            )

        if missing_syms:
            self.recorder.save_gaps_batch(
                missing_syms, now_ist.strftime("%Y-%m-%d"), used_provider.config.provider_name,
                gap_reason="MISSING_QUOTE_IN_POLL", session_id=session_id, as_of=now_ist,
            )

        do_record = self.config.forward_recording_enabled if record is None else record
        if do_record and validated:
            self.recorder.record_observations_batch(
                validated, session_id=session_id, deduplicate=self.config.deduplication_enabled
            )

        summary = PollCycleSummary(
            snapshot_id=f"FQS_{uuid.uuid4().hex[:10].upper()}",
            session_id=session_id,
            provider=used_provider.config.provider_name,
            fallback_used=fallback_used,
            data_mode=used_provider.capabilities.data_mode,
            captured_at=now_iso,
            expected_count=len(target_syms),
            received_count=len(seen_canon),
            valid_count=valid_cnt,
            warning_count=warning_cnt,
            stale_count=stale_cnt,
            invalid_count=invalid_cnt,
            missing_count=len(missing_syms),
            completion_pct=comp_pct,
            missing_symbols=missing_syms,
            stale_symbols=stale_syms,
            invalid_symbols=invalid_syms,
            duplicates_skipped=dup_skipped,
            out_of_order_dropped=out_of_order_cnt,
            dropped_overflow=overflow_cnt,
            critical_quality_freeze=critical_freeze,
        )
        self.recorder.save_quality_snapshot(summary)
        self.recorder.save_provider_health(used_provider.health_check(as_of=now_ist), now_iso)
        return validated, summary

    def drain_bounded_queue(self) -> List[NormalizedQuote]:
        items: List[NormalizedQuote] = []
        while not self._bounded_queue.empty():
            try:
                items.append(self._bounded_queue.get_nowait())
            except queue.Empty:
                break
        return items

    def get_latest_cached_quotes(self) -> Dict[str, NormalizedQuote]:
        return dict(self._quote_cache)

