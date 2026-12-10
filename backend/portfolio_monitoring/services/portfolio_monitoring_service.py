"""
Unified Orchestration Service for PS-05 Portfolio Monitoring Engine.
Coordinates strictly read-only observation of PS-03 account ledgers and PS-04 market marks,
runs valuation, P&L, exposure, concentration, drawdown, risk utilization, read-only reconciliation,
alerting, immutable snapshotting, analytics, and report generation.
"""

from datetime import datetime
from typing import Any, Dict, List, Optional

from backend.market_feed.schemas.quote_schema import NormalizedQuote
from backend.market_feed.services.market_feed_service import MarketFeedService
from backend.market_feed.storage.forward_data_recorder import ForwardDataRecorder
from backend.paper_trading.market.market_session_manager import MarketSessionManager
from backend.paper_trading.storage.paper_trading_storage import PaperTradingStorage
from backend.portfolio_monitoring.config import PortfolioMonitoringConfig
from backend.portfolio_monitoring.reporting.portfolio_report import PortfolioReportGenerator
from backend.portfolio_monitoring.repositories.monitoring_repository import PortfolioMonitoringRepository
from backend.portfolio_monitoring.schemas import (
    ConcentrationReport,
    DrawdownStatus,
    ExposureSummary,
    MonitoredPosition,
    PortfolioAlertModel,
    PortfolioMonitoringResult,
    PortfolioSnapshotModel,
    ReconciliationCheckResult,
    RiskUtilizationReport,
    SnapshotType,
)
from backend.portfolio_monitoring.services.alert_service import AlertService
from backend.portfolio_monitoring.services.analytics_service import PortfolioAnalytics
from backend.portfolio_monitoring.services.concentration_analyzer import ConcentrationAnalyzer
from backend.portfolio_monitoring.services.drawdown_monitor import DrawdownMonitor
from backend.portfolio_monitoring.services.exposure_analyzer import ExposureAnalyzer
from backend.portfolio_monitoring.services.pnl_service import PnLService
from backend.portfolio_monitoring.services.portfolio_state_service import PortfolioStateService
from backend.portfolio_monitoring.services.position_monitor import PositionMonitor
from backend.portfolio_monitoring.services.reconciliation_monitor import ReconciliationMonitor
from backend.portfolio_monitoring.services.risk_utilization_monitor import RiskUtilizationMonitor
from backend.portfolio_monitoring.services.snapshot_service import SnapshotService
from backend.portfolio_monitoring.services.valuation_service import ValuationService
from backend.utils.helpers import MARKET_TZ, get_current_ist_time
from backend.utils.logger import get_logger

logger = get_logger("portfolio_monitoring_service")


class PortfolioMonitoringService:
    """Facade & orchestrator for PS-05 Portfolio Monitoring Engine."""

    def __init__(
        self,
        config: Optional[PortfolioMonitoringConfig] = None,
        paper_storage: Optional[PaperTradingStorage] = None,
        market_feed_service: Optional[MarketFeedService] = None,
        feed_recorder: Optional[ForwardDataRecorder] = None,
        repository: Optional[PortfolioMonitoringRepository] = None,
        session_manager: Optional[MarketSessionManager] = None,
        report_generator: Optional[PortfolioReportGenerator] = None,
    ):
        self.config = config or PortfolioMonitoringConfig()
        self.repository = repository or PortfolioMonitoringRepository()
        self.state_service = PortfolioStateService(storage=paper_storage)
        self.valuation_service = ValuationService(
            config=self.config,
            market_feed_service=market_feed_service,
            recorder=feed_recorder,
            session_manager=session_manager,
        )
        self.position_monitor = PositionMonitor(config=self.config)
        self.pnl_service = PnLService(config=self.config)
        self.exposure_analyzer = ExposureAnalyzer()
        self.concentration_analyzer = ConcentrationAnalyzer(config=self.config)
        self.drawdown_monitor = DrawdownMonitor(config=self.config)
        self.risk_utilization_monitor = RiskUtilizationMonitor(config=self.config)
        self.reconciliation_monitor = ReconciliationMonitor(config=self.config)
        self.snapshot_service = SnapshotService(config=self.config, repository=self.repository)
        self.alert_service = AlertService(config=self.config, repository=self.repository)
        self.report_generator = report_generator or PortfolioReportGenerator()

    def run_monitoring_cycle(
        self,
        account_id_or_name: Optional[str] = None,
        snapshot_type: SnapshotType = SnapshotType.MONITORING_CYCLE,
        quote_overrides: Optional[Dict[str, NormalizedQuote]] = None,
        attempt_live_fetch: bool = False,
        as_of: Optional[datetime] = None,
        persist_snapshot: bool = True,
        persist_alerts: bool = True,
    ) -> PortfolioMonitoringResult:
        """
        Execute deterministic 19-step read-only portfolio monitoring pipeline for one paper account.
        """
        eval_dt = (as_of or get_current_ist_time()).astimezone(MARKET_TZ)
        eval_iso = eval_dt.isoformat()

        # 1. Load read-only PS-03 account, positions, orders, fills, transactions
        bundle = self.state_service.observe_account(
            account_id_or_name=account_id_or_name,
            observed_at=eval_iso,
        )
        state = bundle.state

        # 2. Fetch latest PS-04 market observations and freshness classification
        symbols = [p.symbol for p in bundle.positions]
        marks = self.valuation_service.fetch_latest_marks(
            symbols=symbols,
            as_of=eval_dt,
            quote_overrides=quote_overrides,
            attempt_live_fetch=attempt_live_fetch,
        )

        # 3. Build per-position monitored records
        monitored_positions = self.position_monitor.build_positions(
            positions=bundle.positions,
            marks=marks,
            sector_map=bundle.sector_map,
            stop_target_map=bundle.stop_target_map,
            cash_balance=state.current_cash,
            as_of=eval_dt,
        )

        # 4. Aggregate portfolio valuation
        valuation = self.valuation_service.summarize_portfolio_valuation(
            state=state,
            positions=monitored_positions,
            as_of=eval_dt,
        )

        # 5. Compute Realized/Unrealized/Total P&L and check balance-sheet invariant
        hist_snaps = self.repository.load_snapshots(
            account_id=state.account_id,
            limit=500,
            ascending=True,
            before_timestamp=eval_iso,
        )
        prev_snap = hist_snaps[-1] if hist_snaps else None
        pnl = self.pnl_service.compute_pnl(
            state=state,
            positions=monitored_positions,
            valuation=valuation,
            fills=bundle.fills,
            previous_snapshot=prev_snap,
        )

        # 6. Exposure & Concentration
        exposure = self.exposure_analyzer.analyze(
            state=state,
            positions=monitored_positions,
            valuation=valuation,
        )
        concentration = self.concentration_analyzer.analyze(exposure=exposure)

        # 7. Historical Drawdown
        drawdown = self.drawdown_monitor.evaluate(
            account_id=state.account_id,
            initial_capital=state.initial_capital,
            snapshots=hist_snaps,
            current_valuation=valuation,
        )

        # 8. Passive Risk Limit Utilization (PS-02 RiskConfig observer)
        risk_util = self.risk_utilization_monitor.evaluate(
            state=state,
            exposure=exposure,
            pnl=pnl,
            drawdown=drawdown,
        )

        # 9. Strictly read-only reconciliation check
        recon = self.reconciliation_monitor.check(
            bundle=bundle,
            positions=monitored_positions,
            valuation=valuation,
            pnl=pnl,
            checked_at=eval_iso,
        )

        # 10. Alert evaluation & deduplicated lifecycle persistence
        if persist_alerts:
            active_alerts, new_alerts, resolved_cnt = self.alert_service.evaluate_and_persist(
                state=state,
                positions=monitored_positions,
                valuation=valuation,
                pnl=pnl,
                concentration=concentration,
                drawdown=drawdown,
                risk_utilization=risk_util,
                reconciliation=recon,
                evaluated_at=eval_iso,
            )
        else:
            active_alerts = self.alert_service.list_alerts(state.account_id, status="ACTIVE")
            new_alerts = []
            resolved_cnt = 0

        # 11. Immutable Snapshot creation (idempotent for cycle calls within dedupe bucket)
        persisted_snap: Optional[PortfolioSnapshotModel] = None
        if persist_snapshot:
            persisted_snap, _ = self.snapshot_service.create_and_persist_snapshot(
                state=state,
                positions=monitored_positions,
                valuation=valuation,
                pnl=pnl,
                exposure=exposure,
                concentration=concentration,
                drawdown=drawdown,
                risk_utilization=risk_util,
                reconciliation_status=recon.status,
                snapshot_type=snapshot_type,
                as_of=eval_dt,
            )

        # 12. Historical Analytics & Attribution
        all_snaps = hist_snaps + ([persisted_snap] if persisted_snap is not None and persisted_snap.snapshot_id not in {s.snapshot_id for s in hist_snaps} else [])
        analytics = PortfolioAnalytics.analyze(
            positions=monitored_positions,
            pnl=pnl,
            exposure=exposure,
            snapshots=all_snaps,
            as_of=eval_iso,
        )

        return PortfolioMonitoringResult(
            account_id=state.account_id,
            account_name=state.account_name,
            monitored_at=eval_iso,
            config_hash=self.config.compute_hash(),
            state=state,
            positions=monitored_positions,
            valuation=valuation,
            pnl=pnl,
            exposure=exposure,
            concentration=concentration,
            drawdown=drawdown,
            risk_utilization=risk_util,
            reconciliation=recon,
            snapshot=persisted_snap,
            active_alerts=active_alerts,
            newly_triggered_alerts=new_alerts,
            resolved_alerts_count=resolved_cnt,
            analytics_summary=analytics,
        )

    # Convenience focused query helpers
    def get_portfolio_status(
        self,
        account_id_or_name: Optional[str] = None,
        attempt_live_fetch: bool = False,
        quote_overrides: Optional[Dict[str, NormalizedQuote]] = None,
    ) -> PortfolioMonitoringResult:
        return self.run_monitoring_cycle(
            account_id_or_name=account_id_or_name,
            attempt_live_fetch=attempt_live_fetch,
            quote_overrides=quote_overrides,
            persist_snapshot=False,
            persist_alerts=False,
        )

    def get_positions(self, account_id_or_name: Optional[str] = None) -> List[MonitoredPosition]:
        return self.get_portfolio_status(account_id_or_name=account_id_or_name).positions

    def get_exposure(self, account_id_or_name: Optional[str] = None) -> tuple[ExposureSummary, ConcentrationReport]:
        res = self.get_portfolio_status(account_id_or_name=account_id_or_name)
        return res.exposure, res.concentration

    def get_risk_utilization(self, account_id_or_name: Optional[str] = None) -> RiskUtilizationReport:
        return self.get_portfolio_status(account_id_or_name=account_id_or_name).risk_utilization

    def get_drawdown_status(self, account_id_or_name: Optional[str] = None) -> DrawdownStatus:
        return self.get_portfolio_status(account_id_or_name=account_id_or_name).drawdown

    def create_snapshot(
        self,
        account_id_or_name: Optional[str] = None,
        snapshot_type: SnapshotType = SnapshotType.MANUAL,
        quote_overrides: Optional[Dict[str, NormalizedQuote]] = None,
        as_of: Optional[datetime] = None,
    ) -> PortfolioSnapshotModel:
        res = self.run_monitoring_cycle(
            account_id_or_name=account_id_or_name,
            snapshot_type=snapshot_type,
            quote_overrides=quote_overrides,
            as_of=as_of,
            persist_snapshot=True,
            persist_alerts=True,
        )
        assert res.snapshot is not None
        return res.snapshot

    def get_snapshot_history(self, account_id_or_name: Optional[str] = None, limit: int = 100) -> List[PortfolioSnapshotModel]:
        acc_id = self.state_service.resolve_account_id(account_id_or_name)
        return self.snapshot_service.get_history(account_id=acc_id, limit=limit)

    def get_alerts(
        self,
        account_id_or_name: Optional[str] = None,
        status: Optional[str] = None,
        severity: Optional[str] = None,
        limit: int = 100,
    ) -> List[PortfolioAlertModel]:
        acc_id = self.state_service.resolve_account_id(account_id_or_name)
        return self.alert_service.list_alerts(account_id=acc_id, status=status, severity=severity, limit=limit)

    def acknowledge_alert(self, alert_id: str, acknowledged_by: str = "cli_user") -> Optional[PortfolioAlertModel]:
        return self.alert_service.acknowledge_alert(alert_id=alert_id, acknowledged_by=acknowledged_by)

    def resolve_alert(self, alert_id: str) -> Optional[PortfolioAlertModel]:
        return self.alert_service.resolve_alert(alert_id=alert_id)

    def run_reconciliation(
        self,
        account_id_or_name: Optional[str] = None,
        quote_overrides: Optional[Dict[str, NormalizedQuote]] = None,
    ) -> ReconciliationCheckResult:
        return self.get_portfolio_status(
            account_id_or_name=account_id_or_name,
            quote_overrides=quote_overrides,
        ).reconciliation

    def generate_portfolio_report(
        self,
        account_id_or_name: Optional[str] = None,
        output_format: str = "markdown",
        export_files: bool = True,
        persist_snapshot: bool = False,
    ) -> Dict[str, Any]:
        res = self.run_monitoring_cycle(
            account_id_or_name=account_id_or_name,
            persist_snapshot=persist_snapshot,
            persist_alerts=persist_snapshot,
        )
        snaps = self.snapshot_service.get_history(account_id=res.account_id, limit=500)
        all_alerts = self.alert_service.list_alerts(account_id=res.account_id, limit=500)
        exported_paths = (
            self.report_generator.export_all_artifacts(res, snaps, all_alerts)
            if export_files
            else {}
        )
        formatted = self.report_generator.format_output(res, output_format=output_format)
        return {
            "account_id": res.account_id,
            "formatted": formatted,
            "exported_paths": exported_paths,
            "result": res,
        }

