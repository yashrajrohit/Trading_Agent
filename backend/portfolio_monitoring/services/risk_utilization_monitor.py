"""
Risk Limit Utilization Monitor for PS-05 Portfolio Monitoring Engine.
Consumes PS-02 RiskConfig rules passively to report live utilization percentages
and approaching/breached risk thresholds without making trade decisions.
"""

from typing import List, Optional

from backend.portfolio_monitoring.config import PortfolioMonitoringConfig
from backend.portfolio_monitoring.schemas import (
    DrawdownStatus,
    ExposureSummary,
    PnLSummary,
    PortfolioStateView,
    RiskLevel,
    RiskLimitUtilization,
    RiskUtilizationReport,
)
from backend.risk.risk_config import RiskConfig


class RiskUtilizationMonitor:
    """Evaluates live portfolio utilization against PS-02 RiskConfig boundaries."""

    def __init__(self, config: Optional[PortfolioMonitoringConfig] = None):
        self.config = config or PortfolioMonitoringConfig()

    def _classify(self, util_pct: Optional[float]) -> RiskLevel:
        if util_pct is None:
            return RiskLevel.UNKNOWN
        if util_pct >= 100.0:
            return RiskLevel.CRITICAL
        if util_pct >= self.config.alerts.risk_utilization_critical_pct:
            return RiskLevel.CRITICAL
        if util_pct >= self.config.alerts.risk_utilization_warning_pct:
            return RiskLevel.WARNING
        if util_pct >= 50.0:
            return RiskLevel.ELEVATED
        return RiskLevel.NORMAL

    def evaluate(
        self,
        state: PortfolioStateView,
        exposure: ExposureSummary,
        pnl: PnLSummary,
        drawdown: DrawdownStatus,
    ) -> RiskUtilizationReport:
        risk_cfg = RiskConfig.from_profile(self.config.risk_profile)
        limits: List[RiskLimitUtilization] = []
        warnings: List[str] = []
        breaches: List[str] = []
        unknowns: List[str] = []

        def _record(name: str, current: Optional[float], limit: Optional[float], unit: str, detail: Optional[str] = None) -> None:
            if current is None or limit is None or limit <= 0:
                limits.append(
                    RiskLimitUtilization(
                        limit_name=name,
                        current_value=current,
                        limit_value=limit,
                        utilization_pct=None,
                        unit=unit,
                        status=RiskLevel.UNKNOWN,
                        detail=detail or "Unavailable due to incomplete valuation/data.",
                    )
                )
                unknowns.append(name)
                return
            util = round((current / limit) * 100.0, 2)
            lvl = self._classify(util)
            limits.append(
                RiskLimitUtilization(
                    limit_name=name,
                    current_value=round(current, 2),
                    limit_value=round(limit, 2),
                    utilization_pct=util,
                    unit=unit,
                    status=lvl,
                    detail=detail,
                )
            )
            if util >= 100.0 or lvl == RiskLevel.CRITICAL:
                breaches.append(f"{name}: {current:.2f}{unit} / {limit:.2f}{unit} ({util:.1f}%)")
            elif lvl == RiskLevel.WARNING:
                warnings.append(f"{name}: {current:.2f}{unit} / {limit:.2f}{unit} ({util:.1f}%)")

        # 1. Total Capital Exposure %
        _record(
            "total_exposure_pct",
            exposure.cash_exposure.invested_pct_of_equity,
            risk_cfg.max_portfolio_exposure_pct,
            "%",
        )

        # 2. Open Positions Count
        _record(
            "open_positions_count",
            float(state.open_positions_count),
            float(risk_cfg.max_open_positions),
            "count",
        )

        # 3. Single Position Max Allocation %
        max_pos_pct = (
            max((float(s.pct_of_equity or 0.0) for s in exposure.stocks), default=0.0)
            if exposure.valuation_complete
            else None
        )
        _record(
            "max_single_position_pct",
            max_pos_pct,
            risk_cfg.max_single_position_pct,
            "%",
        )

        # 4. Max Sector Exposure %
        known_sectors = [s for s in exposure.sectors if s.sector != "UNKNOWN"]
        unknown_sec = [s for s in exposure.sectors if s.sector == "UNKNOWN"]
        max_sec_pct = (
            max((float(s.pct_of_equity or 0.0) for s in known_sectors), default=0.0)
            if exposure.valuation_complete
            else None
        )
        _record(
            "max_sector_exposure_pct",
            max_sec_pct,
            risk_cfg.max_sector_exposure_pct,
            "%",
            detail=(
                f"UNKNOWN sector bucket holds {unknown_sec[0].pct_of_equity:.2f}%"
                if unknown_sec and unknown_sec[0].pct_of_equity is not None
                else None
            ),
        )

        # 5. Daily Loss Limit Utilization %
        daily_loss_pct: Optional[float] = None
        if pnl.day_pnl is not None and state.initial_capital > 0:
            daily_loss_pct = max(0.0, (-pnl.day_pnl / state.initial_capital) * 100.0)
        _record(
            "daily_loss_pct",
            daily_loss_pct,
            risk_cfg.max_daily_loss_pct,
            "%",
            detail=f"Basis: {pnl.day_pnl_basis}",
        )

        # 6. Drawdown vs Critical Threshold
        _record(
            "drawdown_pct",
            drawdown.current_drawdown_pct,
            self.config.drawdown.drawdown_critical_pct,
            "%",
        )

        # 7. Reserved Capital vs Cash Balance
        reserved_pct = (
            (state.reserved_cash / state.current_cash) * 100.0
            if state.current_cash > 0
            else 0.0
        )
        _record(
            "reserved_cash_pct_of_cash",
            reserved_pct,
            100.0,
            "%",
        )

        if state.kill_switch_state == "HALTED":
            breaches.append(f"PS-03 kill switch is HALTED ({state.kill_switch_reason or 'no reason specified'}).")
        elif state.kill_switch_state == "WARNING":
            warnings.append(f"PS-03 kill switch is WARNING ({state.kill_switch_reason or 'near limit'}).")

        if breaches:
            overall = RiskLevel.CRITICAL
        elif warnings:
            overall = RiskLevel.WARNING
        elif any(l.status == RiskLevel.ELEVATED for l in limits):
            overall = RiskLevel.ELEVATED
        elif unknowns and len(unknowns) >= len(limits) // 2:
            overall = RiskLevel.UNKNOWN
        else:
            overall = RiskLevel.NORMAL

        return RiskUtilizationReport(
            account_id=state.account_id,
            risk_profile=self.config.risk_profile,
            overall_risk_level=overall,
            kill_switch_state=state.kill_switch_state,
            kill_switch_reason=state.kill_switch_reason,
            limits=limits,
            warnings=warnings,
            breaches=breaches,
            unknown_limits=unknowns,
        )
