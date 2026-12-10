"""
Historical Drawdown & Peak Equity Monitor for PS-05 Portfolio Monitoring Engine.
Derives drawdowns strictly from chronologically ordered persisted snapshots
plus the current valuation. Never fabricates intraday drawdowns from daily bars.
"""

from datetime import datetime
from typing import List, Optional

from backend.portfolio_monitoring.config import PortfolioMonitoringConfig
from backend.portfolio_monitoring.schemas import (
    DrawdownStatus,
    PortfolioSnapshotModel,
    PortfolioValuationSummary,
    RiskLevel,
)
from backend.utils.helpers import MARKET_TZ


def _parse_iso(ts: Optional[str]) -> Optional[datetime]:
    if not ts:
        return None
    try:
        dt = datetime.fromisoformat(ts)
        if dt.tzinfo is None:
            dt = MARKET_TZ.localize(dt)
        return dt.astimezone(MARKET_TZ)
    except Exception:
        return None


class DrawdownMonitor:
    """Computes running peak equity, current drawdown, max historical drawdown, and recovery metrics."""

    def __init__(self, config: Optional[PortfolioMonitoringConfig] = None):
        self.config = config or PortfolioMonitoringConfig()

    def evaluate(
        self,
        account_id: str,
        initial_capital: float,
        snapshots: List[PortfolioSnapshotModel],
        current_valuation: Optional[PortfolioValuationSummary] = None,
    ) -> DrawdownStatus:
        ordered = sorted(snapshots, key=lambda s: s.snapshot_timestamp)

        series: List[tuple[str, float]] = []
        for s in ordered:
            if s.total_equity is not None and s.total_equity > 0:
                series.append((s.snapshot_timestamp, float(s.total_equity)))

        if current_valuation is not None:
            if not current_valuation.valuation_complete or current_valuation.total_equity is None:
                return DrawdownStatus(
                    account_id=account_id,
                    snapshots_evaluated=len(series),
                    risk_level=RiskLevel.UNKNOWN,
                    status_note="Drawdown evaluation paused: current portfolio valuation is incomplete.",
                )
            series.append((current_valuation.as_of, float(current_valuation.total_equity)))

        if not series:
            return DrawdownStatus(
                account_id=account_id,
                running_peak_equity=initial_capital,
                current_equity=initial_capital,
                current_drawdown_inr=0.0,
                current_drawdown_pct=0.0,
                max_drawdown_inr=0.0,
                max_drawdown_pct=0.0,
                recovery_needed_pct=0.0,
                time_under_water_seconds=0.0,
                snapshots_evaluated=0,
                risk_level=RiskLevel.NORMAL,
                status_note="Baseline initialized at initial capital (no historical snapshots recorded yet).",
            )

        peak_eq = float(initial_capital) if initial_capital > 0 else series[0][1]
        peak_ts = series[0][0]
        max_dd_inr = 0.0
        max_dd_pct = 0.0

        for ts, eq in series:
            if eq >= peak_eq:
                peak_eq = eq
                peak_ts = ts
            dd_inr = max(0.0, peak_eq - eq)
            dd_pct = (dd_inr / peak_eq) * 100.0 if peak_eq > 0 else 0.0
            if dd_pct > max_dd_pct:
                max_dd_pct = dd_pct
                max_dd_inr = dd_inr

        cur_ts, cur_eq = series[-1]
        cur_dd_inr = round(max(0.0, peak_eq - cur_eq), 2)
        cur_dd_pct = round((cur_dd_inr / peak_eq) * 100.0, 4) if peak_eq > 0 else 0.0
        rec_pct = round(((peak_eq / cur_eq) - 1.0) * 100.0, 4) if 0 < cur_eq < peak_eq else 0.0

        tuw_sec = 0.0
        if cur_dd_inr > 0:
            p_dt = _parse_iso(peak_ts)
            c_dt = _parse_iso(cur_ts)
            if p_dt is not None and c_dt is not None:
                tuw_sec = round(max(0.0, (c_dt - p_dt).total_seconds()), 1)

        cfg = self.config.drawdown
        if cur_dd_pct >= cfg.drawdown_critical_pct:
            lvl = RiskLevel.CRITICAL
        elif cur_dd_pct >= cfg.drawdown_warning_pct:
            lvl = RiskLevel.WARNING
        elif cur_dd_pct >= cfg.drawdown_warning_pct * 0.5:
            lvl = RiskLevel.ELEVATED
        else:
            lvl = RiskLevel.NORMAL

        note = (
            f"Peak equity ₹{peak_eq:,.2f}; current drawdown ₹{cur_dd_inr:,.2f} ({cur_dd_pct:.2f}%)."
            if cur_dd_inr > 0
            else f"At equity peak ₹{peak_eq:,.2f} (0.00% drawdown)."
        )

        return DrawdownStatus(
            account_id=account_id,
            running_peak_equity=round(peak_eq, 2),
            peak_timestamp=peak_ts,
            current_equity=round(cur_eq, 2),
            current_drawdown_inr=cur_dd_inr,
            current_drawdown_pct=cur_dd_pct,
            max_drawdown_inr=round(max_dd_inr, 2),
            max_drawdown_pct=round(max_dd_pct, 4),
            recovery_needed_pct=rec_pct,
            time_under_water_seconds=tuw_sec,
            snapshots_evaluated=len(ordered),
            risk_level=lvl,
            status_note=note,
        )

