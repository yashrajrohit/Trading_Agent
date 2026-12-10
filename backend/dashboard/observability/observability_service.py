"""
System Observability, Database Health, Freshness, Job Status & Redacted Log Diagnostics (PS-12 Phase 14).
Distinguishes software operational health from strategy research profitability.
"""

from collections import deque
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import time
from typing import Any, Dict, List, Optional
import uuid

from sqlalchemy import text

from backend.config.settings import settings
from backend.data_engine.data_service import MarketDataService
from backend.database.connection import engine, get_db_session
from backend.database.models import (
    BacktestRunRecord,
    CollectionRun,
    DashboardAuditEventRecord,
    DashboardDataFreshnessRecord,
    DashboardHealthSnapshotRecord,
    DashboardSubsystemHealthRecord,
    DataQualityLog,
    DisclosureBackfillJobRecord,
    EventAwareStrategyExperimentRecord,
    ExecutionResearchExperimentRecord,
    FeedIncidentRecord,
    FeedSessionRecord,
    FinancialEventRecord,
    ForwardDisclosureCollectionRunRecord,
    ForwardMarketObservationRecord,
    NewsArticleRecord,
    NewsIngestionRecord,
    PaperAccountRecord,
    PaperOrderRecord,
    PortfolioConstructionRunRecord,
    PortfolioSnapshotRecord,
    ProviderHealthRecord,
    ResearchExperimentRecord,
    Stock,
    StrategyIntelligenceExperimentRecord,
    TradeAnalyticsRecord,
    TradeJournalRecord,
)
from backend.dashboard.cache.cache_service import DashboardCacheService
from backend.dashboard.config import DashboardConfig
from backend.dashboard.enums import DataFreshnessStatus, SubsystemHealthStatus
from backend.dashboard.schemas import (
    BackgroundJobStatus,
    DatabaseHealthInfo,
    DataFreshnessItem,
    LogEntryItem,
    SubsystemHealthItem,
    SystemObservabilityData,
)
from backend.paper_trading.market.market_session_manager import MarketSessionManager, SessionPhase

_SECRET_RE = re.compile(
    r"(?i)(api[_-]?key|x-goog-api-key|token|secret|password|authorization)\s*[:=]\s*(?:bearer\s+)?[^\s,;\"']+"
)
_BEARER_RE = re.compile(r"(?i)\b(bearer)\s+[^\s,;\"']+")
_GOOGLE_API_KEY_RE = re.compile(r"\bAIza[0-9A-Za-z_-]{20,}\b")
_USER_PATH_RE = re.compile(r"(?i)[A-Z]:\\Users\\[^\\/]+")
_LOG_LINE_RE = re.compile(
    r"^(\d{4}-\d{2}-\d{2}\s+\d{2}:\d{2}:\d{2})\s+\|\s+(\w+)\s+\|\s+\[([^\]]+)\]\s+\[([^\]]+)\]\s+-\s+(.*)$"
)


def redact_sensitive_text(text_val: str) -> str:
    cleaned = _SECRET_RE.sub(r"\1=[REDACTED]", text_val)
    cleaned = _BEARER_RE.sub(r"\1 [REDACTED]", cleaned)
    cleaned = _GOOGLE_API_KEY_RE.sub("[REDACTED_API_KEY]", cleaned)
    cleaned = _USER_PATH_RE.sub(r"[REDACTED_USER_PATH]", cleaned)
    return cleaned


class SystemObservabilityService:
    """Real operational health, DB diagnostics, freshness checks & sanitized log viewer."""

    def __init__(
        self,
        config: Optional[DashboardConfig] = None,
        cache_service: Optional[DashboardCacheService] = None,
        market_data_service: Optional[MarketDataService] = None,
    ):
        self.config = config or DashboardConfig()
        self.cache = cache_service or DashboardCacheService(self.config.cache.max_entries)
        self.mds = market_data_service or MarketDataService(active_universe="NIFTY_50")
        self.session_mgr = MarketSessionManager()

    def probe_database(self) -> DatabaseHealthInfo:
        t0 = time.perf_counter()
        db_path = Path(settings.db_path)
        wal_path = Path(f"{db_path}.wal")
        db_size = db_path.stat().st_size if db_path.exists() else 0
        wal_size = wal_path.stat().st_size if wal_path.exists() else 0
        try:
            with engine.connect() as conn:
                conn.execute(text("SELECT 1")).scalar()
                jmode = str(conn.execute(text("PRAGMA journal_mode")).scalar() or "UNKNOWN").upper()
                fk = bool(conn.execute(text("PRAGMA foreign_keys")).scalar() or 0)
                t_cnt = int(
                    conn.execute(text("SELECT COUNT(*) FROM sqlite_master WHERE type='table'")).scalar() or 0
                )
            lat_ms = round((time.perf_counter() - t0) * 1000.0, 2)
            return DatabaseHealthInfo(
                connected=True,
                database_path="data/market_data.db",  # Sanitized relative path (no host user dirs)
                journal_mode=jmode,
                foreign_keys_enabled=fk,
                db_size_bytes=db_size,
                wal_size_bytes=wal_size,
                accessible_tables_count=t_cnt,
                probe_latency_ms=lat_ms,
            )
        except Exception as exc:
            return DatabaseHealthInfo(
                connected=False,
                database_path="data/market_data.db",
                db_size_bytes=db_size,
                wal_size_bytes=wal_size,
                probe_latency_ms=round((time.perf_counter() - t0) * 1000.0, 2),
                error_message=redact_sensitive_text(str(exc)),
            )

    def _compute_data_freshness(self) -> List[DataFreshnessItem]:
        now_ist = self.session_mgr.ensure_ist()
        phase = self.session_mgr.get_session_phase(now_ist)
        items: List[DataFreshnessItem] = []

        # 1. NIFTY 50 Index & EOD Equities
        last_obs: Optional[str] = None
        age_days: Optional[int] = None
        missing_sym_cnt = 0
        try:
            bench = self.mds.get_benchmark_data()
            if bench is not None and not bench.empty and "date" in bench.columns:
                last_obs = str(bench["date"].astype(str).max())[:10]
                dt_obs = datetime.strptime(last_obs, "%Y-%m-%d").date()
                age_days = max(0, (now_ist.date() - dt_obs).days)
        except Exception:
            last_obs = None

        with get_db_session() as db:
            inactive_cnt = db.query(Stock).filter(Stock.is_active == False).count()  # noqa: E712
            missing_sym_cnt = inactive_cnt
            latest_feed = db.query(ForwardMarketObservationRecord).order_by(ForwardMarketObservationRecord.id.desc()).first()
            feed_ts = (latest_feed.received_timestamp or latest_feed.event_timestamp) if latest_feed else None
            latest_news = db.query(NewsArticleRecord).order_by(NewsArticleRecord.id.desc()).first()
            news_ts = latest_news.ingested_at_utc if latest_news else None
            latest_dq_bad = db.query(DataQualityLog).filter(DataQualityLog.status.in_(["STALE", "INVALID", "FAILED"])).count()

        if last_obs is None:
            eod_stat = DataFreshnessStatus.UNAVAILABLE
        elif age_days is not None and age_days > self.config.stale_market_data_days_threshold:
            eod_stat = DataFreshnessStatus.STALE
        elif phase in {SessionPhase.WEEKEND, SessionPhase.HOLIDAY} and (age_days or 0) <= 4:
            eod_stat = DataFreshnessStatus.NON_TRADING_PERIOD
        elif (age_days or 0) <= 3:
            eod_stat = DataFreshnessStatus.FRESH
        else:
            eod_stat = DataFreshnessStatus.DELAYED

        items.append(
            DataFreshnessItem(
                source_name="NSE_EOD_OHLCV (^NSEI & NIFTY 50)",
                freshness_status=eod_stat,
                last_observation_date=last_obs,
                expected_frequency="DAILY_NSE_SESSION",
                age_days=age_days,
                missing_count=missing_sym_cnt + latest_dq_bad,
                notes=f"Session phase={phase.value}; {inactive_cnt} inactive symbol(s), {latest_dq_bad} quality log alerts.",
            )
        )

        # 2. Forward Market Feed (PS-04)
        feed_stat = DataFreshnessStatus.DELAYED if feed_ts else DataFreshnessStatus.UNAVAILABLE
        items.append(
            DataFreshnessItem(
                source_name="PS04_FORWARD_MARKET_FEED",
                freshness_status=feed_stat,
                last_observation_date=str(feed_ts)[:19] if feed_ts else None,
                expected_frequency="POLLING_WHEN_SESSION_ACTIVE",
                notes="Rolling delayed observations recorded when PS-04 polling runs.",
            )
        )

        # 3. Financial News & Corporate Disclosures (PS-08 / PS-08A)
        items.append(
            DataFreshnessItem(
                source_name="PS08_NEWS_AND_NSE_DISCLOSURES",
                freshness_status=DataFreshnessStatus.DELAYED if news_ts else DataFreshnessStatus.UNAVAILABLE,
                last_ingestion_utc=news_ts,
                expected_frequency="ON_DEMAND_OR_SCHEDULED",
                notes="Timestamp-verified RSS headlines & NSE corporate announcements.",
            )
        )
        return items

    def _collect_subsystems(self, db_info: DatabaseHealthInfo, freshness: List[DataFreshnessItem]) -> List[SubsystemHealthItem]:
        if not db_info.connected:
            return [
                SubsystemHealthItem(
                    subsystem="database",
                    display_name="SQLite Database",
                    status=SubsystemHealthStatus.ERROR,
                    diagnostic_message=db_info.error_message or "Database unreachable.",
                )
            ]

        now_utc = datetime.now(timezone.utc).isoformat()
        with get_db_session() as db:
            st_cnt = db.query(Stock).count()
            bt_cnt = db.query(BacktestRunRecord).count()
            bt_last = db.query(BacktestRunRecord).order_by(BacktestRunRecord.id.desc()).first()
            bt_last_at = bt_last.created_at if bt_last else None
            pa_cnt = db.query(PaperAccountRecord).count()
            po_cnt = db.query(PaperOrderRecord).count()
            obs_cnt = db.query(ForwardMarketObservationRecord).count()
            inc_cnt = db.query(FeedIncidentRecord).filter(FeedIncidentRecord.resolved_at == None).count()  # noqa: E711
            pm_cnt = db.query(PortfolioSnapshotRecord).count()
            pm_last = db.query(PortfolioSnapshotRecord).order_by(PortfolioSnapshotRecord.id.desc()).first()
            pm_last_at = pm_last.snapshot_timestamp if pm_last else None
            tj_cnt = db.query(TradeJournalRecord).count()
            ta_cnt = db.query(TradeAnalyticsRecord).count()
            sr_cnt = db.query(ResearchExperimentRecord).count()
            sr_last = db.query(ResearchExperimentRecord).order_by(ResearchExperimentRecord.id.desc()).first()
            sr_last_at = sr_last.created_at if sr_last else None
            nw_cnt = db.query(FinancialEventRecord).count()
            nw_last = db.query(NewsIngestionRecord).order_by(NewsIngestionRecord.id.desc()).first()
            nw_last_at = nw_last.started_at if nw_last else None
            ev_cnt = db.query(EventAwareStrategyExperimentRecord).count()
            ev_last = db.query(EventAwareStrategyExperimentRecord).order_by(EventAwareStrategyExperimentRecord.id.desc()).first()
            ev_last_at = ev_last.created_at_utc if ev_last else None
            pc_cnt = db.query(PortfolioConstructionRunRecord).count()
            pc_last = db.query(PortfolioConstructionRunRecord).order_by(PortfolioConstructionRunRecord.id.desc()).first()
            pc_last_at = pc_last.created_at_utc if pc_last else None
            ex_cnt = db.query(ExecutionResearchExperimentRecord).count()
            ex_last = db.query(ExecutionResearchExperimentRecord).order_by(ExecutionResearchExperimentRecord.id.desc()).first()
            ex_last_at = ex_last.created_at_utc if ex_last else None
            si_cnt = db.query(StrategyIntelligenceExperimentRecord).count()
            si_last = db.query(StrategyIntelligenceExperimentRecord).order_by(StrategyIntelligenceExperimentRecord.id.desc()).first()
            si_last_conc = si_last.conclusion if si_last else None
            si_last_at = si_last.created_at_utc if si_last else None

        eod_fresh = freshness[0] if freshness else None
        md_status = (
            SubsystemHealthStatus.STALE
            if (eod_fresh and eod_fresh.freshness_status == DataFreshnessStatus.STALE)
            else (SubsystemHealthStatus.HEALTHY if st_cnt >= 45 else SubsystemHealthStatus.DEGRADED)
        )

        return [
            SubsystemHealthItem(
                subsystem="database",
                display_name="Database (SQLite WAL)",
                status=SubsystemHealthStatus.HEALTHY,
                records_count=db_info.accessible_tables_count,
                last_activity_utc=now_utc,
                diagnostic_message=f"Connected ({db_info.journal_mode}, {db_info.probe_latency_ms} ms, {round(db_info.db_size_bytes / 1e6, 2)} MB).",
            ),
            SubsystemHealthItem(
                subsystem="dashboard_api",
                display_name="PS-12 Dashboard API",
                status=SubsystemHealthStatus.RESEARCH_ONLY,
                records_count=1,
                last_activity_utc=now_utc,
                diagnostic_message="Read-only FastAPI research terminal active (RESEARCH_ONLY).",
            ),
            SubsystemHealthItem(
                subsystem="market_data",
                display_name="PS-02 Market Data Engine",
                status=md_status,
                records_count=st_cnt,
                last_activity_utc=eod_fresh.last_observation_date if eod_fresh else None,
                diagnostic_message=f"{st_cnt} universe rows cached; latest EOD={eod_fresh.last_observation_date if eod_fresh else 'N/A'}.",
            ),
            SubsystemHealthItem(
                subsystem="backtesting",
                display_name="PS-02 Backtesting Engine",
                status=SubsystemHealthStatus.HEALTHY if bt_cnt > 0 else SubsystemHealthStatus.NOT_CONFIGURED,
                research_verdict="NEGATIVE_BASELINE_RETURNS",
                records_count=bt_cnt,
                last_activity_utc=bt_last_at,
                diagnostic_message=f"{bt_cnt} backtest runs archived; active strategies show negative historical returns.",
            ),
            SubsystemHealthItem(
                subsystem="paper_trading",
                display_name="PS-03 MockBroker & Paper Trading",
                status=SubsystemHealthStatus.RESEARCH_ONLY,
                research_verdict="SIGNAL_ONLY_ZERO_ORDERS",
                records_count=pa_cnt,
                diagnostic_message=f"{pa_cnt} isolated account (`SIGNAL_ONLY`); {po_cnt} orders executed (automated execution disabled).",
            ),
            SubsystemHealthItem(
                subsystem="market_feed",
                display_name="PS-04 Market Feed",
                status=SubsystemHealthStatus.DEGRADED if inc_cnt > 0 else (SubsystemHealthStatus.HEALTHY if obs_cnt > 0 else SubsystemHealthStatus.NOT_CONFIGURED),
                records_count=obs_cnt,
                diagnostic_message=f"{obs_cnt} forward observations recorded; {inc_cnt} unresolved feed incident(s).",
            ),
            SubsystemHealthItem(
                subsystem="portfolio_monitoring",
                display_name="PS-05 Portfolio Monitoring",
                status=SubsystemHealthStatus.HEALTHY if pm_cnt > 0 else SubsystemHealthStatus.NOT_CONFIGURED,
                records_count=pm_cnt,
                last_activity_utc=pm_last_at,
                diagnostic_message=f"{pm_cnt} portfolio valuation snapshot(s) persisted read-only.",
            ),
            SubsystemHealthItem(
                subsystem="trade_journal",
                display_name="PS-06 Trade Journal",
                status=SubsystemHealthStatus.PARTIALLY_VERIFIED if tj_cnt == 0 else SubsystemHealthStatus.HEALTHY,
                research_verdict="ZERO_PAPER_EPISODES_IN_SIGNAL_ONLY",
                records_count=tj_cnt + ta_cnt,
                diagnostic_message=f"{tj_cnt} paper trade episodes (0 fills in SIGNAL_ONLY); {ta_cnt} analytics records.",
            ),
            SubsystemHealthItem(
                subsystem="strategy_research",
                display_name="PS-07 Strategy Research",
                status=SubsystemHealthStatus.RESEARCH_ONLY,
                research_verdict="NO_PROMOTABLE_STRATEGY",
                records_count=sr_cnt,
                last_activity_utc=sr_last_at,
                diagnostic_message=f"{sr_cnt} experiments evaluated; zero strategies approved for promotion.",
            ),
            SubsystemHealthItem(
                subsystem="news_intelligence",
                display_name="PS-08 News Intelligence",
                status=SubsystemHealthStatus.HEALTHY if nw_cnt > 0 else SubsystemHealthStatus.NOT_CONFIGURED,
                records_count=nw_cnt,
                last_activity_utc=nw_last_at,
                diagnostic_message=f"{nw_cnt} structured financial events ingested & classified deterministically.",
            ),
            SubsystemHealthItem(
                subsystem="event_risk_research",
                display_name="PS-08A Event-Risk Research",
                status=SubsystemHealthStatus.RESEARCH_ONLY,
                records_count=ev_cnt,
                last_activity_utc=ev_last_at,
                diagnostic_message=f"{ev_cnt} event-aware strategy experiments completed with point-in-time disclosures.",
            ),
            SubsystemHealthItem(
                subsystem="portfolio_construction",
                display_name="PS-09 Portfolio Construction",
                status=SubsystemHealthStatus.RESEARCH_ONLY,
                research_verdict="NO_PERSISTENT_ALLOCATOR_ADVANTAGE",
                records_count=pc_cnt,
                last_activity_utc=pc_last_at,
                diagnostic_message=f"{pc_cnt} allocation runs completed; equal weight remains benchmark reference.",
            ),
            SubsystemHealthItem(
                subsystem="execution_research",
                display_name="PS-10 Execution Research",
                status=SubsystemHealthStatus.PARTIALLY_VERIFIED,
                research_verdict="L1_L2_UNAVAILABLE_EOD_ONLY",
                records_count=ex_cnt,
                last_activity_utc=ex_last_at,
                diagnostic_message=f"{ex_cnt} execution experiments; L1/L2 order-book & VWAP disabled (UNAVAILABLE).",
            ),
            SubsystemHealthItem(
                subsystem="strategy_intelligence",
                display_name="PS-11 Strategy Intelligence",
                status=SubsystemHealthStatus.RESEARCH_ONLY,
                research_verdict=si_last_conc or "UNASSESSED",
                records_count=si_cnt,
                last_activity_utc=si_last_at,
                diagnostic_message=f"{si_cnt} multi-strategy intelligence runs; latest verdict={si_last_conc or 'N/A'}.",
            ),
        ]

    def _collect_jobs(self) -> List[BackgroundJobStatus]:
        jobs: List[BackgroundJobStatus] = []
        with get_db_session() as db:
            last_coll = db.query(CollectionRun).order_by(CollectionRun.id.desc()).first()
            jobs.append(
                BackgroundJobStatus(
                    job_name="market_data_collector",
                    subsystem="market_data",
                    last_run_at=last_coll.started_at.isoformat() if last_coll else None,
                    status=last_coll.status if last_coll else "NEVER_RUN_VIA_DAEMON",
                    records_processed=last_coll.records_count if last_coll else 0,
                    failure_count=last_coll.failed_symbols if last_coll else 0,
                    last_error=redact_sensitive_text(last_coll.error_summary) if (last_coll and last_coll.error_summary) else None,
                )
            )
            last_feed = db.query(FeedSessionRecord).order_by(FeedSessionRecord.id.desc()).first()
            jobs.append(
                BackgroundJobStatus(
                    job_name="ps04_feed_polling",
                    subsystem="market_feed",
                    last_run_at=last_feed.last_poll_at if last_feed else None,
                    status=last_feed.status if last_feed else "IDLE_STOPPED",
                    records_processed=last_feed.total_observations_recorded if last_feed else 0,
                )
            )
            last_news = db.query(NewsIngestionRecord).order_by(NewsIngestionRecord.id.desc()).first()
            fail_news = db.query(NewsIngestionRecord).filter(NewsIngestionRecord.status == "FAILED").count()
            jobs.append(
                BackgroundJobStatus(
                    job_name="ps08_news_ingestion",
                    subsystem="news_intelligence",
                    last_run_at=last_news.started_at if last_news else None,
                    status=last_news.status if last_news else "IDLE",
                    records_processed=last_news.items_persisted if last_news else 0,
                    failure_count=fail_news,
                    last_error=redact_sensitive_text(last_news.error_message) if (last_news and last_news.error_message) else None,
                )
            )
            last_bf = db.query(DisclosureBackfillJobRecord).order_by(DisclosureBackfillJobRecord.id.desc()).first()
            jobs.append(
                BackgroundJobStatus(
                    job_name="ps08a_disclosure_backfill",
                    subsystem="event_risk_research",
                    last_run_at=last_bf.started_at_utc if last_bf else None,
                    status=last_bf.status if last_bf else "IDLE",
                    records_processed=last_bf.persisted_records if last_bf else 0,
                    failure_count=last_bf.failed_windows if last_bf else 0,
                )
            )
            last_fwd = db.query(ForwardDisclosureCollectionRunRecord).order_by(ForwardDisclosureCollectionRunRecord.id.desc()).first()
            jobs.append(
                BackgroundJobStatus(
                    job_name="ps08a_forward_disclosure_collector",
                    subsystem="event_risk_research",
                    last_run_at=last_fwd.started_at_utc if last_fwd else None,
                    status=last_fwd.status if last_fwd else "IDLE",
                    records_processed=last_fwd.new_articles if last_fwd else 0,
                    failure_count=last_fwd.stale_or_failed_sources if last_fwd else 0,
                )
            )
        return jobs

    def read_sanitized_logs(
        self,
        severity: Optional[str] = None,
        subsystem: Optional[str] = None,
        search: Optional[str] = None,
        limit: int = 100,
    ) -> tuple[int, List[LogEntryItem]]:
        log_file = settings.logs_dir / "market_data_engine.log"
        if not log_file.exists():
            return 0, []
        sz = log_file.stat().st_size
        # Read bounded tail up to last 4,000 lines safely without blowing memory on huge logs
        tail_lines: deque[str] = deque(maxlen=4000)
        try:
            with log_file.open("r", encoding="utf-8", errors="replace") as fh:
                for line in fh:
                    tail_lines.append(line.rstrip("\r\n"))
        except Exception:
            return sz, []

        sev_u = severity.strip().upper() if severity else None
        sub_l = subsystem.strip().lower() if subsystem else None
        q_l = search.strip().lower() if search else None

        parsed: List[LogEntryItem] = []
        for raw in reversed(tail_lines):
            m = _LOG_LINE_RE.match(raw)
            if not m:
                continue
            ts, lvl, comp, loc, msg = m.groups()
            if sev_u and lvl.upper() != sev_u:
                continue
            if sub_l and sub_l not in comp.lower():
                continue
            safe_msg = redact_sensitive_text(msg)
            if q_l and q_l not in safe_msg.lower() and q_l not in comp.lower():
                continue
            parsed.append(
                LogEntryItem(
                    timestamp=ts,
                    severity=lvl.upper(),
                    subsystem=comp,
                    location=loc,
                    message=safe_msg[:500],
                )
            )
            if len(parsed) >= limit:
                break
        return sz, parsed

    def get_observability_snapshot(
        self,
        severity: Optional[str] = None,
        subsystem: Optional[str] = None,
        search: Optional[str] = None,
        log_limit: int = 100,
        persist_snapshot: bool = False,
    ) -> SystemObservabilityData:
        db_info = self.probe_database()
        freshness = self._compute_data_freshness()
        subs = self._collect_subsystems(db_info, freshness)
        jobs = self._collect_jobs()
        log_sz, logs = self.read_sanitized_logs(severity=severity, subsystem=subsystem, search=search, limit=log_limit)

        has_err = (not db_info.connected) or any(s.status == SubsystemHealthStatus.ERROR for s in subs)
        has_deg = any(s.status in {SubsystemHealthStatus.DEGRADED, SubsystemHealthStatus.STALE} for s in subs)
        overall = SubsystemHealthStatus.ERROR if has_err else (SubsystemHealthStatus.DEGRADED if has_deg else SubsystemHealthStatus.RESEARCH_ONLY)
        now_utc = datetime.now(timezone.utc).isoformat()

        data = SystemObservabilityData(
            overall_status=overall,
            checked_at_utc=now_utc,
            database=db_info,
            subsystems=subs,
            freshness=freshness,
            background_jobs=jobs,
            log_file_size_bytes=log_sz,
            recent_logs=logs,
            cache_stats=self.cache.stats(),
        )

        if persist_snapshot and db_info.connected:
            self._persist_health_snapshot(data)
        return data

    @staticmethod
    def _persist_health_snapshot(data: SystemObservabilityData) -> None:
        try:
            with get_db_session() as db:
                db.add(
                    DashboardHealthSnapshotRecord(
                        snapshot_id=f"PS12HLT_{uuid.uuid4().hex[:10].upper()}",
                        overall_status=data.overall_status.value,
                        operating_mode="RESEARCH_ONLY",
                        db_connected=data.database.connected,
                        db_size_bytes=data.database.db_size_bytes,
                        healthy_subsystems=sum(1 for s in data.subsystems if s.status == SubsystemHealthStatus.HEALTHY),
                        degraded_subsystems=sum(1 for s in data.subsystems if s.status == SubsystemHealthStatus.DEGRADED),
                        stale_subsystems=sum(1 for s in data.subsystems if s.status == SubsystemHealthStatus.STALE),
                        error_subsystems=sum(1 for s in data.subsystems if s.status == SubsystemHealthStatus.ERROR),
                        created_at_utc=data.checked_at_utc,
                        summary_json=json.dumps({"subsystems": [s.model_dump() for s in data.subsystems]}, default=str),
                    )
                )
                for s in data.subsystems:
                    db.add(
                        DashboardSubsystemHealthRecord(
                            probe_id=f"PS12PRB_{s.subsystem[:8].upper()}_{uuid.uuid4().hex[:6].upper()}",
                            subsystem=s.subsystem,
                            status=s.status.value,
                            last_activity_utc=s.last_activity_utc,
                            diagnostic_message=s.diagnostic_message,
                            checked_at_utc=data.checked_at_utc,
                            details_json=s.model_dump_json(),
                        )
                    )
                for fr in data.freshness:
                    db.add(
                        DashboardDataFreshnessRecord(
                            freshness_id=f"PS12FR_{uuid.uuid4().hex[:10].upper()}",
                            source_name=fr.source_name,
                            freshness_status=fr.freshness_status.value,
                            last_observation_date=fr.last_observation_date,
                            age_days=fr.age_days,
                            missing_count=fr.missing_count,
                            checked_at_utc=data.checked_at_utc,
                        )
                    )
                db.flush()
        except Exception:
            pass

    @staticmethod
    def record_audit_event(request_id: str, endpoint: str, status_code: int) -> None:
        try:
            with get_db_session() as db:
                db.add(
                    DashboardAuditEventRecord(
                        audit_id=f"PS12AUD_{uuid.uuid4().hex[:10].upper()}",
                        request_id=request_id,
                        endpoint=endpoint[:128],
                        status_code=status_code,
                        created_at_utc=datetime.now(timezone.utc).isoformat(),
                    )
                )
                db.flush()
        except Exception:
            pass

