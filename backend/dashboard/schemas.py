"""
Typed Pydantic v2 API Schemas for PS-12 Quant Research Dashboard & System Observability.
Every metric represents real database/report evidence honestly; missing data stays None / N/A.
"""

from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field

from backend.dashboard.enums import DataFreshnessStatus, SubsystemHealthStatus


class DashboardEnvelope(BaseModel):
    request_id: str
    operating_mode: str = "RESEARCH_ONLY"
    platform_name: str = "QuantBench NSE Research Terminal"
    safety_flags: Dict[str, bool] = Field(default_factory=dict)
    generated_at_utc: str
    cache_meta: Dict[str, Any] = Field(default_factory=dict)
    data: Any


class SubsystemHealthItem(BaseModel):
    subsystem: str
    display_name: str
    status: SubsystemHealthStatus
    research_verdict: Optional[str] = None
    records_count: int = 0
    last_activity_utc: Optional[str] = None
    diagnostic_message: str


class DataFreshnessItem(BaseModel):
    source_name: str
    freshness_status: DataFreshnessStatus
    last_observation_date: Optional[str] = None
    last_ingestion_utc: Optional[str] = None
    expected_frequency: str
    age_days: Optional[int] = None
    missing_count: int = 0
    notes: str = ""


class DatabaseHealthInfo(BaseModel):
    connected: bool
    database_path: str
    journal_mode: str = "UNKNOWN"
    foreign_keys_enabled: bool = False
    db_size_bytes: int = 0
    wal_size_bytes: int = 0
    accessible_tables_count: int = 0
    probe_latency_ms: float = 0.0
    error_message: Optional[str] = None


class BackgroundJobStatus(BaseModel):
    job_name: str
    subsystem: str
    last_run_at: Optional[str] = None
    status: str
    records_processed: int = 0
    failure_count: int = 0
    last_error: Optional[str] = None


class LogEntryItem(BaseModel):
    timestamp: str
    severity: str
    subsystem: str
    location: str
    message: str


class SystemObservabilityData(BaseModel):
    overall_status: SubsystemHealthStatus
    checked_at_utc: str
    database: DatabaseHealthInfo
    subsystems: List[SubsystemHealthItem] = Field(default_factory=list)
    freshness: List[DataFreshnessItem] = Field(default_factory=list)
    background_jobs: List[BackgroundJobStatus] = Field(default_factory=list)
    log_file_size_bytes: int = 0
    recent_logs: List[LogEntryItem] = Field(default_factory=list)
    cache_stats: Dict[str, Any] = Field(default_factory=dict)


class OverviewCardMetric(BaseModel):
    key: str
    label: str
    value: Optional[str] = None
    sublabel: str
    status: str = "INFO"


class OverviewChartMeta(BaseModel):
    source_experiment_id: Optional[str] = None
    date_range: str = "N/A"
    benchmark: str = "^NSEI"
    data_frequency: str = "1D_EOD"
    return_basis: str = "NET_AFTER_COSTS"
    evaluation_type: str = "SIMULATED_BACKTEST"
    cost_assumptions: str = "NSE_CASH_DELIVERY_2025_EST + 5bps slippage"


class OverviewDashboardData(BaseModel):
    market_session_status: str
    current_ist_time: str
    last_market_data_date: Optional[str] = None
    overall_health: SubsystemHealthStatus
    key_findings_warnings: List[str] = Field(default_factory=list)
    cards: List[OverviewCardMetric] = Field(default_factory=list)
    performance_chart_meta: OverviewChartMeta
    equity_comparison_series: List[Dict[str, Any]] = Field(default_factory=list)
    strategies_summary: List[Dict[str, Any]] = Field(default_factory=list)
    subsystems_health: List[SubsystemHealthItem] = Field(default_factory=list)


class MarketDashboardData(BaseModel):
    benchmark_symbol: str = "^NSEI"
    latest_date: Optional[str] = None
    latest_close: Optional[float] = None
    change_1d_pct: Optional[float] = None
    current_regime: str = "UNKNOWN"
    regime_strength: float = 0.0
    regime_explanation: str = ""
    expected_constituents: int = 50
    available_constituents: int = 0
    missing_or_inactive_symbols: List[str] = Field(default_factory=list)
    stale_symbols: List[str] = Field(default_factory=list)
    quality_logs_summary: Dict[str, int] = Field(default_factory=dict)
    data_source_type: str = "HISTORICAL_EOD_OHLCV (Not Exchange-Grade Tick Feed)"
    index_series: List[Dict[str, Any]] = Field(default_factory=list)
    sector_coverage: Dict[str, int] = Field(default_factory=dict)
    constituents: List[Dict[str, Any]] = Field(default_factory=list)


class ReportIndexItem(BaseModel):
    report_id: str
    filename: str
    relative_path: str
    subsystem: str
    format: str
    size_bytes: int
    modified_at_utc: str


class ExperimentSummaryItem(BaseModel):
    experiment_id: str
    subsystem: str
    experiment_type: str
    strategy_id: Optional[str] = None
    start_date: Optional[str] = None
    end_date: Optional[str] = None
    config_hash: Optional[str] = None
    status: str
    conclusion: Optional[str] = None
    created_at_utc: Optional[str] = None
    metadata: Dict[str, Any] = Field(default_factory=dict)

