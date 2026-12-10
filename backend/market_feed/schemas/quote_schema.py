"""
Normalized Quote, ProviderCapabilities, Health, Quality, Gap, and Forward Validation
Schemas for PS-04 Market Feed & Forward Validation Engine.
"""

from typing import Dict, List, Optional, Any
from pydantic import BaseModel, Field

from backend.market_feed.config.feed_config import DataMode, QualityStatus


class ProviderCapabilities(BaseModel):
    """Explicit provider capability matrix (never advertises unsupported capabilities)."""
    provider_name: str
    data_mode: DataMode
    supports_daily_ohlcv: bool = False
    supports_intraday_ohlcv: bool = False
    supports_latest_quote: bool = False
    supports_delayed_quote: bool = False
    supports_realtime_quote: bool = False
    supports_websocket: bool = False
    supports_bid_ask: bool = False
    supports_traded_volume: bool = False
    supports_historical_intraday: bool = False
    supports_market_depth: bool = False
    max_batch_size: int = 50
    rate_limit_note: str = ""
    licensing_note: str = ""


class RawProviderQuote(BaseModel):
    """Unnormalized provider payload with provenance timestamps prior to validation."""
    provider_symbol: str
    exchange: str = "NSE"
    last_price: Any = None
    open: Any = None
    high: Any = None
    low: Any = None
    previous_close: Any = None
    traded_volume: Any = None
    cumulative_volume: Any = None
    bid_price: Any = None
    ask_price: Any = None
    bid_quantity: Any = None
    ask_quantity: Any = None
    event_timestamp: Optional[str] = None
    provider_timestamp: Optional[str] = None
    received_timestamp: str
    provider: str
    data_mode: DataMode
    raw_metadata: Dict[str, Any] = Field(default_factory=dict)


class NormalizedQuote(BaseModel):
    """Standardized, timezone-aware, validated market observation for downstream PS-02/03."""
    observation_id: str
    symbol: str  # canonical Yahoo/internal symbol e.g. RELIANCE.NS
    canonical_symbol: str  # pure NSE ticker e.g. RELIANCE
    original_provider_symbol: str
    exchange: str = "NSE"
    instrument_id: Optional[str] = None  # ISIN if available from DB
    last_price: float
    open: Optional[float] = None
    high: Optional[float] = None
    low: Optional[float] = None
    previous_close: Optional[float] = None
    traded_volume: Optional[float] = None
    cumulative_volume: Optional[float] = None
    volume_available: bool = True
    bid_price: Optional[float] = None
    ask_price: Optional[float] = None
    bid_quantity: Optional[float] = None
    ask_quantity: Optional[float] = None
    event_timestamp: str
    provider_timestamp: Optional[str] = None
    received_timestamp: str
    processed_timestamp: str
    provider: str
    data_mode: DataMode
    quality_status: QualityStatus = QualityStatus.UNKNOWN
    is_fresh: bool = False
    is_stale: bool = True
    is_delayed: bool = True
    freshness_seconds: float = 0.0
    freshness_category: str = "UNKNOWN"
    processing_delay_seconds: float = 0.0
    validation_issues: List[str] = Field(default_factory=list)
    anomaly_flags: List[str] = Field(default_factory=list)
    metadata: Dict[str, Any] = Field(default_factory=dict)


class ProviderHealthSnapshot(BaseModel):
    provider_name: str
    data_mode: DataMode
    connected: bool = False
    authenticated: bool = True
    circuit_state: str = "CLOSED"  # CLOSED, OPEN, HALF_OPEN
    last_success_at: Optional[str] = None
    last_failure_at: Optional[str] = None
    last_error: Optional[str] = None
    avg_latency_ms: float = 0.0
    success_count: int = 0
    error_count: int = 0
    timeout_count: int = 0
    rate_limit_count: int = 0
    supported_symbol_count: int = 0


class PollCycleSummary(BaseModel):
    snapshot_id: str
    session_id: Optional[str] = None
    provider: str
    fallback_used: bool = False
    data_mode: DataMode
    captured_at: str
    expected_count: int
    received_count: int
    valid_count: int
    warning_count: int
    stale_count: int
    invalid_count: int
    missing_count: int
    completion_pct: float
    missing_symbols: List[str] = Field(default_factory=list)
    stale_symbols: List[str] = Field(default_factory=list)
    invalid_symbols: List[str] = Field(default_factory=list)
    duplicates_skipped: int = 0
    out_of_order_dropped: int = 0
    dropped_overflow: int = 0
    critical_quality_freeze: bool = False


class ForwardValidationSummary(BaseModel):
    validation_id: str
    signal_id: str
    account_id: Optional[str] = None
    evaluation_date: str
    signal_timestamp: str
    strategy_id: str
    symbol: str
    risk_decision: str
    reference_price: float
    stop_loss: float
    target_price: float
    market_regime: str
    data_source: str
    data_quality: str
    outcome_status: str = "INCOMPLETE"  # INCOMPLETE, EVALUATED
    horizon_sessions: int = 5
    observations_collected: int = 0
    forward_return_pct: Optional[float] = None
    mfe_pct: Optional[float] = None
    mae_pct: Optional[float] = None
    stop_breached: Optional[bool] = None
    target_reached: Optional[bool] = None
    methodology_note: str = "Forward return & excursions measured strictly from observations after signal_timestamp"

