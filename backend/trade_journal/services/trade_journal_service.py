"""
Central Orchestration Service for PS-06 Trade Journal & Execution Analytics Engine.
Strictly read-only with respect to PS-02/PS-03/PS-04/PS-05 authoritative sources;
maintains idempotent journal projections, append-only lifecycle events, execution/risk/P&L
analytics, quality evaluation, manual annotations, reconciliation, and reports.
"""

import uuid
from datetime import datetime
from typing import Any, Dict, List, Optional

from backend.paper_trading.storage.paper_trading_storage import PaperTradingStorage
from backend.trade_journal.config import TradeJournalConfig
from backend.trade_journal.enums import TradeLifecycleStatus
from backend.trade_journal.reporting.trade_report import TradeReportGenerator
from backend.trade_journal.repositories.journal_repository import TradeJournalRepository
from backend.trade_journal.schemas import (
    BehavioralAnalyticsSummary,
    ExecutionAnalyticsSummary,
    JournalReconciliationReport,
    JournalSyncResult,
    OverallPerformanceSummary,
    StrategyPerformanceSummary,
    TradeAnnotation,
    TradeAnnotationCreate,
    TradeExecutionAnalytics,
    TradeFilter,
    TradeJournalEntry,
    TradeLifecycleEvent,
    TradePnLSummary,
    TradeQualityReport,
)
from backend.trade_journal.services.execution_analytics_service import ExecutionAnalyticsService
from backend.trade_journal.services.journal_reconciliation_service import JournalReconciliationService
from backend.trade_journal.services.lifecycle_service import LifecycleService
from backend.trade_journal.services.narrative_builder import PlainLanguageJournalNarrator
from backend.trade_journal.services.signal_attribution_service import SignalAttributionService
from backend.trade_journal.services.source_loader import AccountSourceBundle, JournalSourceLoader
from backend.trade_journal.services.strategy_analytics_service import StrategyAnalyticsService
from backend.trade_journal.services.trade_discovery_service import DiscoveredEpisode, TradeDiscoveryService
from backend.trade_journal.services.trade_pnl_service import TradePnLService
from backend.trade_journal.services.trade_quality_analyzer import TradeQualityAnalyzer
from backend.trade_journal.services.trade_risk_analytics import TradeRiskAnalyticsService
from backend.utils.helpers import MARKET_TZ, get_current_ist_time
from backend.utils.logger import get_logger

logger = get_logger("trade_journal_service")


def _compute_holding_seconds(entry_ts: Optional[str], exit_ts: Optional[str]) -> Optional[float]:
    if not entry_ts or not exit_ts:
        return None
    try:
        t1 = datetime.fromisoformat(entry_ts)
        t2 = datetime.fromisoformat(exit_ts)
        if t1.tzinfo is None:
            t1 = MARKET_TZ.localize(t1)
        if t2.tzinfo is None:
            t2 = MARKET_TZ.localize(t2)
        return round(max(0.0, (t2 - t1).total_seconds()), 1)
    except Exception:
        return None


class TradeJournalService:
    """Facade & orchestrator for PS-06 Trade Journal & Execution Analytics Engine."""

    def __init__(
        self,
        config: Optional[TradeJournalConfig] = None,
        paper_storage: Optional[PaperTradingStorage] = None,
        repository: Optional[TradeJournalRepository] = None,
        report_generator: Optional[TradeReportGenerator] = None,
    ):
        self.config = config or TradeJournalConfig()
        self.repository = repository or TradeJournalRepository()
        self.source_loader = JournalSourceLoader(paper_storage=paper_storage)
        self.discovery_service = TradeDiscoveryService()
        self.attribution_service = SignalAttributionService()
        self.lifecycle_service = LifecycleService()
        self.execution_service = ExecutionAnalyticsService(config=self.config)
        self.pnl_service = TradePnLService()
        self.risk_analytics = TradeRiskAnalyticsService()
        self.quality_analyzer = TradeQualityAnalyzer(config=self.config)
        self.strategy_analytics = StrategyAnalyticsService(config=self.config)
        self.reconciliation_service = JournalReconciliationService(config=self.config)
        self.report_generator = report_generator or TradeReportGenerator()

    def discover_trades(self, account_id_or_name: Optional[str] = None) -> List[DiscoveredEpisode]:
        bundle = self.source_loader.load_account_bundle(account_id_or_name)
        return self.discovery_service.discover(bundle)

    def _build_entry_for_episode(
        self,
        ep: DiscoveredEpisode,
        bundle: AccountSourceBundle,
        existing_created_at: Optional[str],
        synced_iso: str,
        as_of: Optional[str] = None,
        agent_session_id: Optional[str] = None,
        user_objective: Optional[str] = None,
        benchmark_context: Optional[str] = None,
    ) -> tuple[TradeJournalEntry, List[TradeLifecycleEvent]]:
        attribution, orig_plan = self.attribution_service.extract_attribution_and_plan(ep.orders, bundle)
        events = self.lifecycle_service.build_events_for_episode(ep, attribution, bundle, recorded_at=synced_iso)
        execution = self.execution_service.analyze_episode(ep, orig_plan, bundle)
        pnl = self.pnl_service.compute_pnl(ep, execution, bundle, as_of=as_of)
        risk_reward = self.risk_analytics.analyze(ep, orig_plan, execution, pnl, events)

        data_qual = "STALE_MARK" if pnl.open_mark_is_stale else "VALID"
        quality = self.quality_analyzer.evaluate(
            trade_id=ep.trade_id,
            trade_status=ep.trade_status,
            attribution=attribution,
            plan=orig_plan,
            execution=execution,
            pnl=pnl,
            risk_reward=risk_reward,
            data_quality_status=data_qual,
        )

        # Authoritative sector strictly from order/position/Stock.sector -> UNKNOWN
        order_sector = next((o.sector for o in ep.orders if o.sector and str(o.sector).strip()), None)
        pos_sector = next((p.sector for p in bundle.positions if p.symbol == ep.symbol and p.sector), None)
        sector = order_sector or pos_sector or bundle.sector_map.get(ep.symbol) or "UNKNOWN"

        entry_ts = ep.entry_timestamp or (ep.orders[0].submitted_at if ep.orders else None)
        hold_sec = _compute_holding_seconds(ep.entry_timestamp, ep.exit_timestamp)

        # Point-in-time PS-08 news context & protective stop linkage
        pit_cutoff = attribution.signal_timestamp or entry_ts
        pit_news = self.source_loader.find_point_in_time_events(
            bundle.ps08_events_by_symbol.get(ep.symbol, []),
            cutoff_iso=pit_cutoff,
        )
        pstop_id = next(
            (o.order_id for o in ep.orders if o.order_type.value == "STOP_MARKET" and o.side.value == "SELL"),
            None,
        )
        narr = PlainLanguageJournalNarrator.build_narratives(
            ep=ep,
            attribution=attribution,
            plan=orig_plan,
            execution=execution,
            pnl=pnl,
            pit_news_events=pit_news,
            protective_stop_order_id=pstop_id,
            agent_session_id=agent_session_id,
            user_objective=user_objective,
            benchmark_context=benchmark_context,
        )

        entry = TradeJournalEntry(
            trade_id=ep.trade_id,
            account_id=ep.account_id,
            symbol=ep.symbol,
            instrument_id=ep.symbol,
            direction=ep.direction,
            trade_status=ep.trade_status,
            is_executed=ep.is_executed,
            has_open_position=ep.has_open_position,
            sector=sector,
            data_quality_status=data_qual,
            attribution=attribution,
            original_plan=orig_plan,
            execution=execution,
            pnl=pnl,
            risk_reward=risk_reward,
            quality=quality,
            total_entered_quantity=ep.total_entered_qty,
            closed_quantity=ep.closed_qty,
            remaining_quantity=ep.remaining_qty,
            entry_timestamp=entry_ts,
            exit_timestamp=ep.exit_timestamp,
            holding_duration_seconds=hold_sec,
            position_id=ep.position_id,
            source_order_ids=[o.order_id for o in ep.orders],
            source_fill_ids=[f.fill_id for f in ep.fills],
            created_at=existing_created_at or synced_iso,
            updated_at=synced_iso,
            agent_session_id=agent_session_id,
            user_objective=user_objective,
            protective_stop_order_id=pstop_id,
            news_events_used=pit_news,
            news_context_summary=narr["news_context_summary"],
            entry_rationale=narr["entry_rationale"],
            sizing_explanation=narr["sizing_explanation"],
            stop_loss_explanation=narr["stop_loss_explanation"],
            exit_rationale=narr["exit_rationale"],
            benchmark_context=narr["benchmark_context"],
            retail_plain_explanation=narr["retail_plain_explanation"],
        )
        return entry, events

    def sync_trade_lifecycle(
        self,
        account_id_or_name: Optional[str] = None,
        as_of: Optional[str] = None,
        agent_session_id: Optional[str] = None,
        user_objective: Optional[str] = None,
        benchmark_context: Optional[str] = None,
    ) -> JournalSyncResult:
        """Deterministic, idempotent 17-step PS-03 -> PS-06 synchronization cycle."""
        eval_iso = as_of or get_current_ist_time().isoformat()
        bundle = self.source_loader.load_account_bundle(account_id_or_name)
        acc_id = bundle.account.account_id
        sync_id = f"JSYNC_{uuid.uuid4().hex[:10].upper()}"

        episodes = self.discovery_service.discover(bundle)

        # Preserve original `created_at` timestamps cleanly for existing projections
        existing = {
            e.trade_id: e
            for e in self.repository.query_trades(acc_id, TradeFilter(limit=1000))
        }

        all_entries: List[TradeJournalEntry] = []
        all_events: List[TradeLifecycleEvent] = []

        for ep in episodes:
            ex = existing.get(ep.trade_id)
            eff_sess = agent_session_id or (ex.agent_session_id if ex else None)
            eff_obj = user_objective or (ex.user_objective if ex else None)
            eff_bm = benchmark_context or (ex.benchmark_context if ex and ex.benchmark_context else None)
            entry, evts = self._build_entry_for_episode(
                ep,
                bundle,
                existing_created_at=ex.created_at if ex else None,
                synced_iso=eval_iso,
                as_of=as_of,
                agent_session_id=eff_sess,
                user_objective=eff_obj,
                benchmark_context=eff_bm,
            )
            # Ensure immutable original_plan stays preserved from first capture if already persisted
            if ex is not None and ex.original_plan.planned_entry is not None and entry.original_plan.planned_entry is None:
                entry.original_plan = ex.original_plan
            all_entries.append(entry)
            all_events.extend(evts)

        # Reconcile before persisting so journal_entries store latest reconciliation_status
        recon = self.reconciliation_service.reconcile(bundle, all_entries, checked_at=eval_iso)
        for entry in all_entries:
            entry.reconciliation_status = recon.status

        self.repository.upsert_journal_entries(all_entries)
        new_events_cnt = self.repository.insert_events_idempotent(all_events)
        total_events_cnt = len(self.repository.load_events(acc_id, limit=5000))

        unexecuted_signals = sum(1 for s in bundle.signals if not s.order_submitted)
        overall = self.strategy_analytics.summarize_overall(
            acc_id, all_entries, signal_only_count=unexecuted_signals
        )
        self.repository.save_analytics_snapshot(
            account_id=acc_id,
            scope="SYNC_SUMMARY",
            config_hash=self.config.compute_hash(),
            payload=overall.model_dump(mode="json"),
        )

        notes: List[str] = []
        if overall.executed_trades_count == 0:
            notes.append(
                f"Zero discovered executed trades in PS-03 for account '{bundle.account.account_name}'. "
                f"({unexecuted_signals} unexecuted signal record(s) observed.)"
            )

        return JournalSyncResult(
            sync_id=sync_id,
            account_id=acc_id,
            synced_at=eval_iso,
            config_hash=self.config.compute_hash(),
            trades_discovered=len(all_entries),
            executed_trades_count=overall.executed_trades_count,
            completed_trades_count=overall.completed_trades_count,
            open_trades_count=overall.open_trades_count,
            signal_only_candidates_count=unexecuted_signals,
            events_ingested_new=new_events_cnt,
            events_total_for_account=total_events_cnt,
            reconciliation_status=recon.status,
            notes=notes,
        )

    # ------------------------------------------------------------------
    # Account-Isolated Queries & Analytical Endpoints
    # ------------------------------------------------------------------
    def _resolve_id(self, account_id_or_name: Optional[str]) -> str:
        return self.source_loader.resolve_account_id(account_id_or_name)

    def get_trade(self, account_id_or_name: Optional[str], trade_id: str) -> Optional[TradeJournalEntry]:
        return self.repository.get_trade(self._resolve_id(account_id_or_name), trade_id)

    def get_trade_history(
        self,
        account_id_or_name: Optional[str] = None,
        filters: Optional[TradeFilter] = None,
    ) -> List[TradeJournalEntry]:
        return self.repository.query_trades(self._resolve_id(account_id_or_name), filters)

    def get_open_trades(self, account_id_or_name: Optional[str] = None) -> List[TradeJournalEntry]:
        return self.repository.query_trades(
            self._resolve_id(account_id_or_name),
            TradeFilter(open_only=True, limit=500),
        )

    def get_closed_trades(self, account_id_or_name: Optional[str] = None) -> List[TradeJournalEntry]:
        return self.repository.query_trades(
            self._resolve_id(account_id_or_name),
            TradeFilter(closed_only=True, limit=500),
        )

    def get_trade_events(
        self,
        account_id_or_name: Optional[str],
        trade_id: str,
    ) -> List[TradeLifecycleEvent]:
        return self.repository.load_events(self._resolve_id(account_id_or_name), trade_id=trade_id)

    def get_trade_execution_analytics(
        self,
        account_id_or_name: Optional[str],
        trade_id: str,
    ) -> Optional[TradeExecutionAnalytics]:
        t = self.get_trade(account_id_or_name, trade_id)
        return t.execution if t else None

    def get_trade_performance(
        self,
        account_id_or_name: Optional[str],
        trade_id: str,
    ) -> Optional[TradePnLSummary]:
        t = self.get_trade(account_id_or_name, trade_id)
        return t.pnl if t else None

    def get_trade_quality(
        self,
        account_id_or_name: Optional[str],
        trade_id: str,
    ) -> Optional[TradeQualityReport]:
        t = self.get_trade(account_id_or_name, trade_id)
        return t.quality if t else None

    def get_overall_performance(self, account_id_or_name: Optional[str] = None) -> OverallPerformanceSummary:
        bundle = self.source_loader.load_account_bundle(account_id_or_name)
        acc_id = bundle.account.account_id
        entries = self.repository.query_trades(acc_id, TradeFilter(limit=1000))
        sig_only = sum(1 for s in bundle.signals if not s.order_submitted)
        return self.strategy_analytics.summarize_overall(acc_id, entries, signal_only_count=sig_only)

    def get_strategy_performance(
        self,
        account_id_or_name: Optional[str] = None,
        strategy_id: Optional[str] = None,
    ) -> List[StrategyPerformanceSummary]:
        acc_id = self._resolve_id(account_id_or_name)
        entries = self.repository.query_trades(
            acc_id, TradeFilter(strategy_id=strategy_id, limit=1000)
        )
        return self.strategy_analytics.summarize_by_strategy(entries)

    def get_execution_summary(self, account_id_or_name: Optional[str] = None) -> ExecutionAnalyticsSummary:
        acc_id = self._resolve_id(account_id_or_name)
        entries = self.repository.query_trades(acc_id, TradeFilter(limit=1000))
        return self.strategy_analytics.summarize_execution(acc_id, entries)

    def get_behavioral_analytics(self, account_id_or_name: Optional[str] = None) -> BehavioralAnalyticsSummary:
        acc_id = self._resolve_id(account_id_or_name)
        entries = self.repository.query_trades(acc_id, TradeFilter(limit=1000))
        return self.strategy_analytics.summarize_behavioral_process(acc_id, entries)

    def get_historical_breakdowns(self, account_id_or_name: Optional[str] = None) -> Dict[str, Any]:
        acc_id = self._resolve_id(account_id_or_name)
        entries = self.repository.query_trades(acc_id, TradeFilter(limit=1000))
        return self.strategy_analytics.build_breakdowns(entries)

    def add_trade_annotation(
        self,
        account_id_or_name: Optional[str],
        trade_id: str,
        annotation: TradeAnnotationCreate,
    ) -> TradeAnnotation:
        acc_id = self._resolve_id(account_id_or_name)
        return self.repository.add_annotation(acc_id, trade_id, annotation)

    def get_trade_annotations(
        self,
        account_id_or_name: Optional[str],
        trade_id: str,
    ) -> List[TradeAnnotation]:
        acc_id = self._resolve_id(account_id_or_name)
        return self.repository.get_annotations(acc_id, trade_id)

    def run_journal_reconciliation(
        self,
        account_id_or_name: Optional[str] = None,
        sync_first: bool = False,
    ) -> JournalReconciliationReport:
        if sync_first:
            self.sync_trade_lifecycle(account_id_or_name)
        bundle = self.source_loader.load_account_bundle(account_id_or_name)
        entries = self.repository.query_trades(bundle.account.account_id, TradeFilter(limit=1000))
        return self.reconciliation_service.reconcile(bundle, entries)

    def generate_trade_journal_report(
        self,
        account_id_or_name: Optional[str] = None,
        output_format: str = "markdown",
        export_files: bool = True,
        sync_first: bool = True,
    ) -> Dict[str, Any]:
        if sync_first:
            self.sync_trade_lifecycle(account_id_or_name)
        bundle = self.source_loader.load_account_bundle(account_id_or_name)
        acc_id = bundle.account.account_id
        entries = self.repository.query_trades(acc_id, TradeFilter(limit=1000))
        events = self.repository.load_events(acc_id, limit=5000)
        sig_only = sum(1 for s in bundle.signals if not s.order_submitted)

        overall = self.strategy_analytics.summarize_overall(acc_id, entries, signal_only_count=sig_only)
        exec_sum = self.strategy_analytics.summarize_execution(acc_id, entries)
        strategies = self.strategy_analytics.summarize_by_strategy(entries)
        behavioral = self.strategy_analytics.summarize_behavioral_process(acc_id, entries)
        breakdowns = self.strategy_analytics.build_breakdowns(entries)
        recon = self.reconciliation_service.reconcile(bundle, entries)

        exported = (
            self.report_generator.export_all(
                acc_id, overall, exec_sum, strategies, behavioral, recon, entries, events, breakdowns
            )
            if export_files
            else {}
        )
        if output_format == "json":
            import json
            formatted = json.dumps(
                {
                    "account_id": acc_id,
                    "overall_performance": overall.model_dump(mode="json"),
                    "execution_analytics": exec_sum.model_dump(mode="json"),
                    "strategy_performance": [s.model_dump(mode="json") for s in strategies],
                    "behavioral_analytics": behavioral.model_dump(mode="json"),
                    "reconciliation": recon.model_dump(mode="json"),
                },
                indent=2,
                default=str,
            )
        elif output_format == "csv":
            formatted = self.report_generator._trades_csv(entries)
        else:
            formatted = self.report_generator.render_markdown(
                acc_id, overall, exec_sum, strategies, behavioral, recon, entries
            )

        return {
            "account_id": acc_id,
            "formatted": formatted,
            "exported_paths": exported,
            "overall": overall,
            "reconciliation": recon,
        }

