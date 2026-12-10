"""
Portfolio Analytics & Attribution Engine for PS-05 Portfolio Monitoring Engine.
Operates strictly on historical persisted snapshots + current observed positions
(zero look-ahead) and never fabricates statistical ratios when history is insufficient.
"""

import math
from typing import Any, Dict, List

from backend.portfolio_monitoring.schemas import (
    ExposureSummary,
    MonitoredPosition,
    PnLSummary,
    PortfolioSnapshotModel,
)


class PortfolioAnalytics:
    """Historical performance, attribution, and risk-adjusted return diagnostics."""

    @staticmethod
    def analyze(
        positions: List[MonitoredPosition],
        pnl: PnLSummary,
        exposure: ExposureSummary,
        snapshots: List[PortfolioSnapshotModel],
        as_of: str,
    ) -> Dict[str, Any]:
        # Strictly no look-ahead: exclude any snapshot timestamp > as_of
        past_snaps = sorted(
            [s for s in snapshots if s.snapshot_timestamp <= as_of],
            key=lambda s: s.snapshot_timestamp,
        )

        equity_points = [
            float(s.total_equity)
            for s in past_snaps
            if s.total_equity is not None and s.total_equity > 0
        ]

        sharpe_note = "INSUFFICIENT_HISTORY (< 10 valid snapshot returns)"
        annualized_vol_pct = None
        sharpe_approx = None

        if len(equity_points) >= 11:
            rets = [
                (equity_points[i] - equity_points[i - 1]) / equity_points[i - 1]
                for i in range(1, len(equity_points))
                if equity_points[i - 1] > 0
            ]
            if len(rets) >= 10:
                mean_r = sum(rets) / len(rets)
                var_r = sum((r - mean_r) ** 2 for r in rets) / max(1, len(rets) - 1)
                std_r = math.sqrt(var_r)
                if std_r > 1e-12:
                    annualized_vol_pct = round(std_r * math.sqrt(252) * 100.0, 2)
                    sharpe_approx = round((mean_r / std_r) * math.sqrt(252), 2)
                    sharpe_note = "COMPUTED_FROM_SNAPSHOT_SERIES"
                else:
                    sharpe_note = "ZERO_VARIANCE_EQUITY_SERIES"

        priced_positions = [p for p in positions if p.unrealized_pnl is not None and p.unrealized_pnl_pct is not None]
        best_pos = max(priced_positions, key=lambda p: p.unrealized_pnl_pct) if priced_positions else None
        worst_pos = min(priced_positions, key=lambda p: p.unrealized_pnl_pct) if priced_positions else None
        highest_exp = (
            max(priced_positions, key=lambda p: float(p.market_value or 0.0))
            if priced_positions
            else None
        )

        sector_attr = [
            {
                "sector": sec.sector,
                "positions_count": sec.positions_count,
                "cost_basis": sec.cost_basis,
                "market_value": sec.market_value,
                "pct_of_equity": sec.pct_of_equity,
            }
            for sec in exposure.sectors
        ]
        strategy_attr = [
            {
                "strategy_id": st.strategy_id,
                "positions_count": st.positions_count,
                "cost_basis": st.cost_basis,
                "market_value": st.market_value,
                "pct_of_equity": st.pct_of_equity,
            }
            for st in exposure.strategies
        ]

        return {
            "snapshots_available": len(past_snaps),
            "valid_equity_points": len(equity_points),
            "statistical_ratios_status": sharpe_note,
            "annualized_volatility_pct": annualized_vol_pct,
            "sharpe_ratio_approx": sharpe_approx,
            "realized_vs_unrealized": {
                "realized_pnl": pnl.realized_pnl,
                "unrealized_pnl": pnl.unrealized_pnl,
                "total_pnl": pnl.total_pnl,
                "fees_and_slippage_paid": pnl.total_fees_and_slippage_paid,
            },
            "best_open_position": (
                {
                    "symbol": best_pos.symbol,
                    "unrealized_pnl": best_pos.unrealized_pnl,
                    "unrealized_pnl_pct": best_pos.unrealized_pnl_pct,
                }
                if best_pos
                else None
            ),
            "worst_open_position": (
                {
                    "symbol": worst_pos.symbol,
                    "unrealized_pnl": worst_pos.unrealized_pnl,
                    "unrealized_pnl_pct": worst_pos.unrealized_pnl_pct,
                }
                if worst_pos
                else None
            ),
            "highest_exposure_position": (
                {
                    "symbol": highest_exp.symbol,
                    "market_value": highest_exp.market_value,
                    "allocation_pct_of_equity": highest_exp.allocation_pct_of_equity,
                }
                if highest_exp
                else None
            ),
            "sector_attribution": sector_attr,
            "strategy_attribution": strategy_attr,
        }

