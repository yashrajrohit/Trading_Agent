"""
Alert Engine Service for PS-05 Portfolio Monitoring Engine.
Evaluates all 7 alert categories (PNL, EXPOSURE, DRAWDOWN, RISK, DATA, RECONCILIATION, SYSTEM),
enforces deduplication keys & cooldown windows, suppresses false outage alerts outside NSE hours,
and auto-resolves conditions once cleared.
"""

from typing import Any, Dict, List, Optional, Tuple

from backend.portfolio_monitoring.config import PortfolioMonitoringConfig
from backend.portfolio_monitoring.repositories.monitoring_repository import PortfolioMonitoringRepository
from backend.portfolio_monitoring.schemas import (
    AlertCategory,
    AlertSeverity,
    AlertStatus,
    ConcentrationReport,
    DrawdownStatus,
    MonitoredPosition,
    PnLSummary,
    PortfolioAlertModel,
    PortfolioStateView,
    PortfolioValuationSummary,
    PositionMonitorStatus,
    ReconciliationCheckResult,
    ReconciliationStatus,
    RiskLevel,
    RiskUtilizationReport,
)


class AlertService:
    """Deterministic multi-category alert generator with cooldown & resolution lifecycle."""

    def __init__(
        self,
        config: Optional[PortfolioMonitoringConfig] = None,
        repository: Optional[PortfolioMonitoringRepository] = None,
    ):
        self.config = config or PortfolioMonitoringConfig()
        self.repository = repository or PortfolioMonitoringRepository()

    def evaluate_and_persist(
        self,
        state: PortfolioStateView,
        positions: List[MonitoredPosition],
        valuation: PortfolioValuationSummary,
        pnl: PnLSummary,
        concentration: ConcentrationReport,
        drawdown: DrawdownStatus,
        risk_utilization: RiskUtilizationReport,
        reconciliation: ReconciliationCheckResult,
        evaluated_at: Optional[str] = None,
    ) -> Tuple[List[PortfolioAlertModel], List[PortfolioAlertModel], int]:
        ts = evaluated_at or valuation.as_of
        acc_id = state.account_id
        candidates: List[Dict[str, Any]] = []
        alert_cfg = self.config.alerts
        dd_cfg = self.config.drawdown

        def _add(
            category: AlertCategory,
            alert_type: str,
            severity: AlertSeverity,
            message: str,
            symbol: Optional[str] = None,
            metric_name: Optional[str] = None,
            metric_value: Optional[float] = None,
            threshold_value: Optional[float] = None,
            details: Optional[Dict[str, Any]] = None,
        ) -> None:
            key = f"{acc_id}:{alert_type}:{symbol or 'PORTFOLIO'}"
            candidates.append(
                {
                    "category": category.value,
                    "alert_type": alert_type,
                    "severity": severity.value,
                    "deduplication_key": key,
                    "symbol": symbol,
                    "metric_name": metric_name,
                    "metric_value": metric_value,
                    "threshold_value": threshold_value,
                    "message": message,
                    "details": details or {},
                }
            )

        # A. P&L Alerts
        for pos in positions:
            if pos.unrealized_pnl_pct is not None:
                loss_pct = -pos.unrealized_pnl_pct if pos.unrealized_pnl_pct < 0 else 0.0
                if loss_pct >= alert_cfg.unrealized_position_loss_critical_pct:
                    _add(
                        AlertCategory.PNL,
                        "POSITION_UNREALIZED_LOSS",
                        AlertSeverity.CRITICAL,
                        f"{pos.symbol} unrealized loss {pos.unrealized_pnl_pct:.2f}% exceeds critical threshold -{alert_cfg.unrealized_position_loss_critical_pct:.2f}%.",
                        symbol=pos.symbol,
                        metric_name="unrealized_pnl_pct",
                        metric_value=pos.unrealized_pnl_pct,
                        threshold_value=-alert_cfg.unrealized_position_loss_critical_pct,
                    )
                elif loss_pct >= alert_cfg.unrealized_position_loss_warning_pct:
                    _add(
                        AlertCategory.PNL,
                        "POSITION_UNREALIZED_LOSS",
                        AlertSeverity.WARNING,
                        f"{pos.symbol} unrealized loss {pos.unrealized_pnl_pct:.2f}% exceeds warning threshold -{alert_cfg.unrealized_position_loss_warning_pct:.2f}%.",
                        symbol=pos.symbol,
                        metric_name="unrealized_pnl_pct",
                        metric_value=pos.unrealized_pnl_pct,
                        threshold_value=-alert_cfg.unrealized_position_loss_warning_pct,
                    )

        if pnl.day_pnl_pct is not None and pnl.day_pnl_pct < 0:
            day_loss = -pnl.day_pnl_pct
            if day_loss >= dd_cfg.daily_loss_critical_pct:
                _add(
                    AlertCategory.PNL,
                    "DAILY_LOSS_LIMIT_PROXIMITY",
                    AlertSeverity.CRITICAL,
                    f"Portfolio day loss {pnl.day_pnl_pct:.2f}% (₹{pnl.day_pnl:,.2f}) reached critical threshold -{dd_cfg.daily_loss_critical_pct:.2f}%.",
                    metric_name="day_pnl_pct",
                    metric_value=pnl.day_pnl_pct,
                    threshold_value=-dd_cfg.daily_loss_critical_pct,
                )
            elif day_loss >= dd_cfg.daily_loss_warning_pct:
                _add(
                    AlertCategory.PNL,
                    "DAILY_LOSS_LIMIT_PROXIMITY",
                    AlertSeverity.WARNING,
                    f"Portfolio day loss {pnl.day_pnl_pct:.2f}% (₹{pnl.day_pnl:,.2f}) reached warning threshold -{dd_cfg.daily_loss_warning_pct:.2f}%.",
                    metric_name="day_pnl_pct",
                    metric_value=pnl.day_pnl_pct,
                    threshold_value=-dd_cfg.daily_loss_warning_pct,
                )

        # B. Exposure / Concentration Alerts
        if concentration.is_available:
            for msg in concentration.breaches:
                _add(
                    AlertCategory.EXPOSURE,
                    "CONCENTRATION_BREACH",
                    AlertSeverity.CRITICAL,
                    msg,
                    details={"hhi_invested": concentration.hhi_invested},
                )
            if not concentration.breaches:
                for msg in concentration.warnings:
                    _add(
                        AlertCategory.EXPOSURE,
                        "CONCENTRATION_WARNING",
                        AlertSeverity.WARNING,
                        msg,
                        details={"hhi_invested": concentration.hhi_invested},
                    )

        # C. Drawdown Alerts
        if drawdown.current_drawdown_pct is not None:
            if drawdown.current_drawdown_pct >= dd_cfg.drawdown_critical_pct:
                _add(
                    AlertCategory.DRAWDOWN,
                    "PORTFOLIO_DRAWDOWN",
                    AlertSeverity.CRITICAL,
                    f"Portfolio drawdown {drawdown.current_drawdown_pct:.2f}% (₹{drawdown.current_drawdown_inr:,.2f}) >= critical {dd_cfg.drawdown_critical_pct:.2f}%.",
                    metric_name="drawdown_pct",
                    metric_value=drawdown.current_drawdown_pct,
                    threshold_value=dd_cfg.drawdown_critical_pct,
                )
            elif drawdown.current_drawdown_pct >= dd_cfg.drawdown_warning_pct:
                _add(
                    AlertCategory.DRAWDOWN,
                    "PORTFOLIO_DRAWDOWN",
                    AlertSeverity.WARNING,
                    f"Portfolio drawdown {drawdown.current_drawdown_pct:.2f}% (₹{drawdown.current_drawdown_inr:,.2f}) >= warning {dd_cfg.drawdown_warning_pct:.2f}%.",
                    metric_name="drawdown_pct",
                    metric_value=drawdown.current_drawdown_pct,
                    threshold_value=dd_cfg.drawdown_warning_pct,
                )

        # D. Risk Utilization & Kill Switch Alerts
        if state.kill_switch_state == "HALTED":
            _add(
                AlertCategory.RISK,
                "KILL_SWITCH_ACTIVE",
                AlertSeverity.CRITICAL,
                f"PS-03 kill switch is HALTED: {state.kill_switch_reason or 'Risk limit triggered'}",
            )
        elif state.kill_switch_state == "WARNING":
            _add(
                AlertCategory.RISK,
                "KILL_SWITCH_WARNING",
                AlertSeverity.WARNING,
                f"PS-03 kill switch is WARNING: {state.kill_switch_reason or 'Approaching loss limit'}",
            )

        for lim in risk_utilization.limits:
            if lim.status == RiskLevel.CRITICAL and lim.utilization_pct is not None:
                _add(
                    AlertCategory.RISK,
                    f"RISK_LIMIT_{lim.limit_name.upper()}",
                    AlertSeverity.CRITICAL,
                    f"Risk limit '{lim.limit_name}' at CRITICAL utilization {lim.utilization_pct:.1f}% ({lim.current_value}/{lim.limit_value} {lim.unit}).",
                    metric_name=lim.limit_name,
                    metric_value=lim.utilization_pct,
                    threshold_value=alert_cfg.risk_utilization_critical_pct,
                )
            elif lim.status == RiskLevel.WARNING and lim.utilization_pct is not None:
                _add(
                    AlertCategory.RISK,
                    f"RISK_LIMIT_{lim.limit_name.upper()}",
                    AlertSeverity.WARNING,
                    f"Risk limit '{lim.limit_name}' approaching threshold at {lim.utilization_pct:.1f}% ({lim.current_value}/{lim.limit_value} {lim.unit}).",
                    metric_name=lim.limit_name,
                    metric_value=lim.utilization_pct,
                    threshold_value=alert_cfg.risk_utilization_warning_pct,
                )

        # E. Data / Valuation Staleness & Missing Price Alerts (Market-Closed Aware)
        if valuation.unpriced_positions_count > 0:
            missing_syms = [p.symbol for p in positions if p.is_missing_price]
            _add(
                AlertCategory.DATA,
                "MISSING_OR_INVALID_POSITION_PRICE",
                AlertSeverity.CRITICAL,
                f"{valuation.unpriced_positions_count} open position(s) lack valid PS-04 price ({', '.join(missing_syms)}); total equity unavailable.",
                metric_name="unpriced_positions_count",
                metric_value=float(valuation.unpriced_positions_count),
                threshold_value=0.0,
                details={"symbols": missing_syms},
            )

        if valuation.total_positions_count > 0 and valuation.stale_positions_count > 0:
            stale_pct = (valuation.stale_positions_count / valuation.total_positions_count) * 100.0
            stale_syms = [p.symbol for p in positions if p.status == PositionMonitorStatus.OPEN_STALE]
            sev = (
                AlertSeverity.CRITICAL
                if stale_pct >= alert_cfg.stale_feed_pct_critical
                else AlertSeverity.WARNING
            )
            _add(
                AlertCategory.DATA,
                "STALE_MARKET_FEED",
                sev,
                f"{valuation.stale_positions_count}/{valuation.total_positions_count} open position(s) valued on STALE PS-04 quotes ({', '.join(stale_syms)}).",
                metric_name="stale_positions_pct",
                metric_value=round(stale_pct, 2),
                threshold_value=alert_cfg.stale_feed_pct_warning,
                details={"symbols": stale_syms, "session_phase": valuation.session_phase},
            )

        # F. Reconciliation Alerts (Read-Only Evidence)
        if reconciliation.status in {ReconciliationStatus.MISMATCH, ReconciliationStatus.FAILED}:
            rec_sev = AlertSeverity(alert_cfg.reconciliation_alert_severity)
            _add(
                AlertCategory.RECONCILIATION,
                "RECONCILIATION_MISMATCH",
                rec_sev,
                reconciliation.summary,
                metric_name="ps03_critical_count",
                metric_value=float(reconciliation.ps03_critical_count),
                threshold_value=0.0,
                details={"discrepancies": reconciliation.discrepancies},
            )
        elif reconciliation.status == ReconciliationStatus.WARNING and valuation.unpriced_positions_count == 0:
            _add(
                AlertCategory.RECONCILIATION,
                "RECONCILIATION_WARNING",
                AlertSeverity.WARNING,
                reconciliation.summary,
                metric_name="ps03_warning_count",
                metric_value=float(reconciliation.ps03_warning_count),
                threshold_value=0.0,
            )

        # G. System Alerts
        if state.account_status != "ACTIVE":
            _add(
                AlertCategory.SYSTEM,
                "ACCOUNT_STATUS_ABNORMAL",
                AlertSeverity.WARNING,
                f"Paper account '{state.account_name}' status is '{state.account_status}'.",
            )

        newly_created, resolved_cnt = self.repository.upsert_or_update_alerts(
            account_id=acc_id,
            candidates=candidates,
            evaluated_at=ts,
            cooldown_minutes=alert_cfg.cooldown_minutes,
        )
        active = self.repository.load_alerts(account_id=acc_id, status=AlertStatus.ACTIVE.value, limit=200)
        return active, newly_created, resolved_cnt

    def list_alerts(
        self,
        account_id: str,
        status: Optional[str] = None,
        severity: Optional[str] = None,
        limit: int = 100,
    ) -> List[PortfolioAlertModel]:
        return self.repository.load_alerts(account_id=account_id, status=status, severity=severity, limit=limit)

    def acknowledge_alert(self, alert_id: str, acknowledged_by: str = "cli_user") -> Optional[PortfolioAlertModel]:
        return self.repository.acknowledge_alert(alert_id=alert_id, acknowledged_by=acknowledged_by)

    def resolve_alert(self, alert_id: str) -> Optional[PortfolioAlertModel]:
        return self.repository.resolve_alert(alert_id=alert_id)

