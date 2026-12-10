"""
Unified Public Facade for PS-08A Historical Disclosure Research & Event-Risk Validation Engine.
Coordinates Resumable NSE Backfill, Quality Audits, Event Study Datasets, Empirical Impact Studies,
PS-07 Baseline Reproduction & Event-Aware Policy Validation, Forward Collection & Reporting.
"""

from typing import List, Optional, Tuple

from backend.backtesting.backtest_service import BacktestService
from backend.data_engine.data_service import MarketDataService
from backend.event_risk_research.backfill.coordinator import HistoricalDisclosureBackfillCoordinator
from backend.event_risk_research.config import EventRiskPolicyConfig, EventRiskResearchConfig
from backend.event_risk_research.datasets.event_dataset_builder import HistoricalEventDatasetService
from backend.event_risk_research.enums import UniverseBackfillMode
from backend.event_risk_research.event_studies.analysis_service import EventImpactAnalysisService
from backend.event_risk_research.forward_collection.collector import ForwardDisclosureCollector
from backend.event_risk_research.persistence.repository import EventRiskRepository
from backend.event_risk_research.policies.policy_registry import EventRiskPolicyRegistry
from backend.event_risk_research.quality.historical_quality import HistoricalDisclosureQualityService
from backend.event_risk_research.reporting.report_generator import EventRiskReportGenerator
from backend.event_risk_research.schemas import (
    BackfillJobState,
    EventAwareExperimentResult,
    EventStudyDatasetItem,
    EventStudyExperimentResult,
    ForwardCollectionRunSummary,
    HistoricalDisclosureQualityAudit,
)
from backend.event_risk_research.strategy_research.event_aware_runner import EventAwareStrategyResearchService
from backend.news_intelligence.repositories.news_repository import NewsIntelligenceRepository
from backend.news_intelligence.schemas import ResearchEventDatasetManifest, StructuredFinancialEvent
from backend.news_intelligence.services.intelligence_service import NewsIntelligenceService


class EventRiskResearchService:
    """Master orchestrator for PS-08A empirical disclosure & event-risk research."""

    def __init__(
        self,
        config: Optional[EventRiskResearchConfig] = None,
        repository: Optional[EventRiskRepository] = None,
        news_repository: Optional[NewsIntelligenceRepository] = None,
        news_service: Optional[NewsIntelligenceService] = None,
        market_data_service: Optional[MarketDataService] = None,
        backtest_service: Optional[BacktestService] = None,
        report_generator: Optional[EventRiskReportGenerator] = None,
        preloaded_events: Optional[List[StructuredFinancialEvent]] = None,
    ):
        self.config = config or EventRiskResearchConfig()
        self.repository = repository or EventRiskRepository()
        self.news_repo = news_repository or NewsIntelligenceRepository()
        self.mds = market_data_service or MarketDataService()
        self.news_service = news_service or NewsIntelligenceService(
            repository=self.news_repo, market_data_service=self.mds
        )
        self.reporter = report_generator or EventRiskReportGenerator()

        self.backfill_coordinator = HistoricalDisclosureBackfillCoordinator(
            config=self.config,
            repository=self.repository,
            news_service=self.news_service,
            market_data_service=self.mds,
        )
        self.quality_service = HistoricalDisclosureQualityService(
            market_data_service=self.mds,
            news_repository=self.news_repo,
            err_repository=self.repository,
        )
        self.dataset_builder = HistoricalEventDatasetService(
            config=self.config,
            market_data_service=self.mds,
            news_repository=self.news_repo,
        )
        self.event_study_service = EventImpactAnalysisService(
            config=self.config,
            repository=self.repository,
        )
        self.policy_registry = EventRiskPolicyRegistry(repository=self.repository)
        self.strategy_research = EventAwareStrategyResearchService(
            config=self.config,
            repository=self.repository,
            news_repository=self.news_repo,
            backtest_service=backtest_service,
            market_data_service=self.mds,
            preloaded_events=preloaded_events,
        )
        self.forward_collector = ForwardDisclosureCollector(
            config=self.config,
            repository=self.repository,
            news_service=self.news_service,
        )

    # ------------------------------------------------------------------
    # Phase 1: Historical Backfill
    # ------------------------------------------------------------------
    def run_nse_backfill(
        self,
        start_date: str,
        end_date: str,
        symbols: Optional[List[str]] = None,
        universe_mode: Optional[UniverseBackfillMode] = None,
        stop_after_windows: Optional[int] = None,
        export_report: bool = True,
    ) -> BackfillJobState:
        job = self.backfill_coordinator.create_and_run_backfill(
            start_date=start_date,
            end_date=end_date,
            symbols=symbols,
            universe_mode=universe_mode,
            stop_after_windows=stop_after_windows,
        )
        if export_report:
            self.reporter.export_backfill_report(job)
        return job

    def resume_nse_backfill(
        self,
        job_id: str,
        max_windows: Optional[int] = None,
        export_report: bool = True,
    ) -> BackfillJobState:
        job = self.backfill_coordinator.resume_job(job_id=job_id, max_windows_to_run=max_windows)
        if export_report:
            self.reporter.export_backfill_report(job)
        return job

    # ------------------------------------------------------------------
    # Phase 2-4: Quality Audit, Event Study Datasets & Impact Studies
    # ------------------------------------------------------------------
    def run_quality_audit(
        self,
        start_date: str,
        end_date: str,
        universe_mode: UniverseBackfillMode = UniverseBackfillMode.CURRENT_NIFTY50_BACKFILL,
        min_events: int = 5,
        export_report: bool = True,
    ) -> HistoricalDisclosureQualityAudit:
        audit = self.quality_service.run_quality_audit(
            start_date=start_date,
            end_date=end_date,
            universe=self.config.universe,
            universe_mode=universe_mode,
            min_events=min_events,
            persist=True,
        )
        if export_report:
            self.reporter.export_quality_report(audit)
        return audit

    def build_event_dataset(
        self,
        start_date: str,
        end_date: str,
        universe_mode: UniverseBackfillMode = UniverseBackfillMode.CURRENT_NIFTY50_BACKFILL,
        require_official_only: bool = True,
    ) -> Tuple[ResearchEventDatasetManifest, List[EventStudyDatasetItem]]:
        return self.dataset_builder.build_event_study_dataset(
            start_date=start_date,
            end_date=end_date,
            universe_mode=universe_mode,
            require_official_only=require_official_only,
            persist_manifest=True,
        )

    def run_event_impact_study(
        self,
        start_date: str,
        end_date: str,
        universe_mode: UniverseBackfillMode = UniverseBackfillMode.CURRENT_NIFTY50_BACKFILL,
        horizons: Optional[List[str]] = None,
        export_report: bool = True,
    ) -> EventStudyExperimentResult:
        manifest, items = self.build_event_dataset(
            start_date=start_date,
            end_date=end_date,
            universe_mode=universe_mode,
        )
        study = self.event_study_service.run_event_study(
            manifest=manifest,
            items=items,
            horizons=horizons,
            universe_mode=universe_mode.value,
            persist=True,
        )
        if export_report:
            self.reporter.export_event_study_report(study)
        return study

    # ------------------------------------------------------------------
    # Phase 5-6: Policies, Baseline vs Event-Aware & Walk-Forward
    # ------------------------------------------------------------------
    def list_policies(self) -> List[EventRiskPolicyConfig]:
        return self.policy_registry.ensure_builtins()

    def run_strategy_comparison(
        self,
        strategy_id: str,
        policy_id: str,
        start_date: str,
        end_date: str,
        experiment_mode: str = "SINGLE_COMPARISON",
        export_report: bool = True,
    ) -> EventAwareExperimentResult:
        res = self.strategy_research.run_policy_comparison(
            strategy_id=strategy_id,
            policy_id=policy_id,
            start_date=start_date,
            end_date=end_date,
            experiment_mode=experiment_mode,
            persist=True,
        )
        if export_report:
            self.reporter.export_strategy_validation_report(res)
        return res

    def run_walk_forward_comparison(
        self,
        strategy_id: str,
        policy_id: str,
        start_date: str,
        end_date: str,
        train_months: int = 2,
        validation_months: int = 1,
        test_months: int = 1,
        step_months: int = 1,
        window_mode: str = "ROLLING",
        export_report: bool = True,
    ) -> EventAwareExperimentResult:
        res = self.strategy_research.run_walk_forward_validation(
            strategy_id=strategy_id,
            policy_id=policy_id,
            start_date=start_date,
            end_date=end_date,
            train_months=train_months,
            validation_months=validation_months,
            test_months=test_months,
            step_months=step_months,
            window_mode=window_mode,
        )
        if export_report:
            self.reporter.export_strategy_validation_report(res)
        return res

    # ------------------------------------------------------------------
    # Phase 7: Forward Disclosure Collection
    # ------------------------------------------------------------------
    def collect_forward_disclosures(
        self,
        trigger_mode: str = "MANUAL",
        symbol: Optional[str] = None,
        export_report: bool = True,
    ) -> ForwardCollectionRunSummary:
        run = self.forward_collector.collect_once(trigger_mode=trigger_mode, symbol=symbol)
        if export_report:
            self.reporter.export_forward_collection_report(run)
        return run

