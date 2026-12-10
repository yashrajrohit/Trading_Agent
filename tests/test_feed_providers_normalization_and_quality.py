"""
Offline unit tests for PS-04 Provider Contracts, Health/Circuit Breaker, Credentials,
Symbol Resolution, Quote Normalization, Data Quality Engine, Freshness & Anomaly Detection.
"""

from datetime import datetime, timedelta
from typing import Dict, List, Optional
import pandas as pd

from backend.market_feed.config.feed_config import (
    BackoffConfig,
    DataMode,
    FreshnessThresholds,
    MarketFeedConfig,
    ProviderConfig,
    QualityStatus,
)
from backend.market_feed.core.quote_normalizer import QuoteNormalizer
from backend.market_feed.core.symbol_resolver import SymbolResolver
from backend.market_feed.providers.base_provider import BaseMarketFeedProvider
from backend.market_feed.providers.provider_registry import ProviderRegistry
from backend.market_feed.schemas.quote_schema import ProviderCapabilities, RawProviderQuote
from backend.market_feed.validation.data_quality_engine import DataQualityEngine
from backend.schemas.company_schema import StockSchema
from backend.utils.helpers import MARKET_TZ


class _FakeMDS:
    def get_constituents(self, index_name=None):
        return [
            StockSchema(symbol="RELIANCE.NS", nse_symbol="RELIANCE", company_name="Reliance", isin="INE002A01018", is_active=True),
            StockSchema(symbol="TCS.NS", nse_symbol="TCS", company_name="TCS", isin="INE467B01029", is_active=True),
            StockSchema(symbol="TATAMOTORS.NS", nse_symbol="TATAMOTORS", company_name="Tata Motors", is_active=True),
        ]
    def get_active_symbols(self):
        return ["RELIANCE.NS", "TCS.NS", "TATAMOTORS.NS"]


class _DummyProvider(BaseMarketFeedProvider):
    def __init__(self, cfg: ProviderConfig, mode: DataMode = DataMode.DELAYED, backoff: Optional[BackoffConfig] = None):
        super().__init__(cfg, backoff_config=backoff)
        self._mode = mode

    @property
    def capabilities(self) -> ProviderCapabilities:
        return ProviderCapabilities(
            provider_name=self.config.provider_name,
            data_mode=self._mode,
            supports_delayed_quote=(self._mode == DataMode.DELAYED),
            supports_realtime_quote=(self._mode == DataMode.REALTIME),
            supports_websocket=False,
        )

    def connect(self) -> bool:
        self._connected = True
        return True

    def disconnect(self) -> None:
        self._connected = False

    def get_supported_symbols(self) -> List[str]:
        return ["RELIANCE.NS"]

    def get_quotes(self, symbols: List[str]) -> Dict[str, RawProviderQuote]:
        return {}

    def get_ohlcv(self, symbol: str, interval: str = "1d", start=None, end=None) -> pd.DataFrame:
        return pd.DataFrame()


def test_provider_capabilities_credentials_and_circuit_breaker(monkeypatch):
    monkeypatch.delenv("TEST_MISSING_FEED_KEY", raising=False)
    cfg = MarketFeedConfig(
        primary_provider="cred_prov",
        fallback_providers=["local_eod_store"],
        backoff=BackoffConfig(circuit_breaker_failure_threshold=2, circuit_breaker_cooldown_seconds=60),
    )
    reg = ProviderRegistry(config=cfg, market_data_service=_FakeMDS())

    # Register provider requiring unset env var
    p_cred = _DummyProvider(
        ProviderConfig(provider_name="cred_prov", requires_credentials=True, api_key_env_var="TEST_MISSING_FEED_KEY"),
        mode=DataMode.DELAYED,
        backoff=cfg.backoff,
    )
    reg.register(p_cred)

    errs = reg.validate_startup_configuration()
    assert any("MISSING_CREDENTIAL" in e for e in errs)
    assert any("INCOMPATIBLE_FAILOVER" in e for e in errs)  # DELAYED cannot silently fall back to END_OF_DAY!

    # Circuit breaker trip & cooldown recovery check
    t0 = MARKET_TZ.localize(datetime(2026, 11, 10, 10, 0, 0))
    p_cred.record_failure("Timeout 1", is_timeout=True, as_of=t0)
    assert not p_cred.is_circuit_open(as_of=t0)
    p_cred.record_failure("Timeout 2", is_rate_limit=True, as_of=t0)
    assert p_cred.is_circuit_open(as_of=t0)
    assert p_cred.health_check(as_of=t0).timeout_count == 1
    assert p_cred.health_check(as_of=t0).rate_limit_count == 1
    # After 65s (> 60s cooldown) transitions cleanly to HALF_OPEN
    assert not p_cred.is_circuit_open(as_of=t0 + timedelta(seconds=65))
    assert p_cred.health_check(as_of=t0 + timedelta(seconds=65)).circuit_state == "HALF_OPEN"


def test_symbol_resolver_and_quote_normalizer():
    resolver = SymbolResolver(market_data_service=_FakeMDS())
    ok1, y1, n1, isin1, _ = resolver.resolve("NSE:RELIANCE")
    assert ok1 and y1 == "RELIANCE.NS" and n1 == "RELIANCE" and isin1 == "INE002A01018"

    ok2, y2, _, _, _ = resolver.resolve("TMPV.NS")
    assert ok2 and y2 == "TATAMOTORS.NS"

    ok_bad, _, _, _, err_bad = resolver.resolve("UNKNOWN_FAKE_SYM")
    assert not ok_bad and "UNMAPPED_OR_INACTIVE_SYMBOL" in err_bad

    norm = QuoteNormalizer(symbol_resolver=resolver)
    t0 = MARKET_TZ.localize(datetime(2026, 11, 10, 10, 30, 0))

    # UTC timestamp normalizes cleanly to IST
    raw_utc = RawProviderQuote(
        provider_symbol="RELIANCE",
        last_price=1350.0,
        open=1340.0,
        high=1355.0,
        low=1338.0,
        traded_volume=10000,
        event_timestamp="2026-11-10T05:00:00+00:00",  # == 10:30:00+05:30
        received_timestamp=t0.isoformat(),
        provider="synth",
        data_mode=DataMode.DELAYED,
    )
    nq, err = norm.normalize(raw_utc, as_of=t0)
    assert err is None and nq is not None
    assert "+05:30" in nq.event_timestamp and nq.freshness_seconds == 0.0

    # Naive timestamp rejected cleanly without guessing offset
    raw_naive = raw_utc.model_copy(update={"event_timestamp": "2026-11-10T10:30:00"})
    nq_naive, err_naive = norm.normalize(raw_naive, as_of=t0)
    assert nq_naive is not None and "NAIVE_TIMESTAMP_REJECTED" in (err_naive or "")
    assert nq_naive.quality_status == QualityStatus.INVALID


def test_data_quality_engine_freshness_volume_ordering_and_anomalies():
    resolver = SymbolResolver(market_data_service=_FakeMDS())
    norm = QuoteNormalizer(symbol_resolver=resolver)
    cfg = MarketFeedConfig(
        freshness=FreshnessThresholds(realtime_max_age_seconds=10, delayed_max_age_seconds=1200, eod_max_age_hours=24)
    )
    dq = DataQualityEngine(config=cfg)
    now_dt = MARKET_TZ.localize(datetime(2026, 11, 10, 11, 0, 0))

    # 1. Fresh DELAYED quote (10 min old < 20 min threshold)
    r1 = RawProviderQuote(
        provider_symbol="TCS.NS", last_price=3500.0, open=3480.0, high=3510.0, low=3475.0,
        traded_volume=5000.0, cumulative_volume=50000.0,
        event_timestamp=(now_dt - timedelta(minutes=10)).isoformat(),
        received_timestamp=now_dt.isoformat(), provider="yfinance_delayed", data_mode=DataMode.DELAYED,
    )
    q1, dup1, ooo1 = dq.validate(norm.normalize(r1, as_of=now_dt)[0], as_of=now_dt)
    assert q1.quality_status == QualityStatus.VALID and q1.is_fresh and not q1.is_stale and not dup1 and not ooo1

    # Same timestamp & identical fields -> detected as duplicate
    _, dup2, _ = dq.validate(norm.normalize(r1, as_of=now_dt)[0], as_of=now_dt)
    assert dup2 is True

    # Older event_timestamp -> out-of-order rejected without overwriting newer quote
    r_old = r1.model_copy(update={"event_timestamp": (now_dt - timedelta(minutes=15)).isoformat()})
    q_old, _, ooo_old = dq.validate(norm.normalize(r_old, as_of=now_dt)[0], as_of=now_dt)
    assert ooo_old is True and q_old.quality_status == QualityStatus.WARNING

    # 2. Same 10-min-old timestamp classified STALE under REALTIME mode!
    r_rt_stale = r1.model_copy(update={"data_mode": DataMode.REALTIME})
    q_rt, _, _ = dq.validate(norm.normalize(r_rt_stale, as_of=now_dt)[0], as_of=now_dt)
    assert q_rt.quality_status == QualityStatus.STALE and q_rt.is_stale is True and q_rt.is_fresh is False

    # 3. Genuine 20% jump anomaly -> WARNING (preserved for inspection, NOT falsely invalidated)
    r_jump = r1.model_copy(
        update={
            "provider_symbol": "RELIANCE.NS",
            "last_price": 1200.0,
            "previous_close": 1000.0,
            "open": 1190.0, "high": 1210.0, "low": 1185.0,
            "traded_volume": None,  # Unavailable volume must NEVER be fabricated!
            "event_timestamp": now_dt.isoformat(),
        }
    )
    q_jump, _, _ = dq.validate(norm.normalize(r_jump, as_of=now_dt)[0], as_of=now_dt)
    assert q_jump.quality_status == QualityStatus.WARNING
    assert q_jump.volume_available is False and q_jump.traded_volume is None
    assert any("LARGE_PRICE_JUMP_GAP" in f for f in q_jump.anomaly_flags)

    # 4. Future timestamp & negative volume -> INVALID
    r_fut = r1.model_copy(
        update={"event_timestamp": (now_dt + timedelta(minutes=5)).isoformat(), "traded_volume": -100}
    )
    q_fut, _, _ = dq.validate(norm.normalize(r_fut, as_of=now_dt)[0], as_of=now_dt)
    assert q_fut.quality_status == QualityStatus.INVALID
    assert any("FUTURE_TIMESTAMP" in i for i in q_fut.validation_issues)
    assert any("NEGATIVE_VOLUME" in i for i in q_fut.validation_issues)

