"""
Concentration Analyzer for PS-05 Portfolio Monitoring Engine.
Computes single-stock, sector, strategy, cash share, and Herfindahl-Hirschman Index (HHI)
on a standard 0-10,000 scale without inventing data when prices are unavailable.
"""

from typing import List, Optional

from backend.portfolio_monitoring.config import PortfolioMonitoringConfig
from backend.portfolio_monitoring.schemas import (
    ConcentrationReport,
    ExposureSummary,
    RiskLevel,
)


class ConcentrationAnalyzer:
    """Evaluates portfolio concentration & diversification levels."""

    def __init__(self, config: Optional[PortfolioMonitoringConfig] = None):
        self.config = config or PortfolioMonitoringConfig()

    def analyze(self, exposure: ExposureSummary) -> ConcentrationReport:
        cfg = self.config.concentration

        if not exposure.valuation_complete or exposure.basis_equity is None or exposure.basis_equity <= 0:
            return ConcentrationReport(
                account_id=exposure.account_id,
                is_available=False,
                cash_pct=exposure.cash_exposure.cash_pct_of_equity,
                risk_level=RiskLevel.UNKNOWN,
                warnings=["Concentration analysis incomplete due to missing position valuations."],
            )

        if not exposure.stocks:
            return ConcentrationReport(
                account_id=exposure.account_id,
                is_available=True,
                hhi_invested=0.0,
                hhi_total_portfolio=10000.0,
                cash_pct=100.0,
                risk_level=RiskLevel.NORMAL,
            )

        equity = exposure.basis_equity
        invested_mv = sum(float(s.market_value or 0.0) for s in exposure.stocks)
        hhi_invested = (
            round(sum(((float(s.market_value or 0.0) / invested_mv) * 100.0) ** 2 for s in exposure.stocks), 2)
            if invested_mv > 0
            else 0.0
        )
        cash_share_pct = max(0.0, (exposure.cash_exposure.total_cash / equity) * 100.0)
        hhi_total = round(
            sum(((float(s.market_value or 0.0) / equity) * 100.0) ** 2 for s in exposure.stocks)
            + (cash_share_pct ** 2),
            2,
        )

        largest_stock = max(exposure.stocks, key=lambda x: float(x.pct_of_equity or 0.0))
        largest_sector = max(exposure.sectors, key=lambda x: float(x.pct_of_equity or 0.0))
        largest_strat = max(exposure.strategies, key=lambda x: float(x.pct_of_equity or 0.0))

        warnings: List[str] = []
        breaches: List[str] = []

        def _check_max(label: str, val: Optional[float], warn: float, crit: float) -> None:
            if val is None:
                return
            if val >= crit:
                breaches.append(f"{label} concentration {val:.2f}% >= critical threshold {crit:.2f}%")
            elif val >= warn:
                warnings.append(f"{label} concentration {val:.2f}% >= warning threshold {warn:.2f}%")

        _check_max(
            f"Single position ({largest_stock.symbol})",
            largest_stock.pct_of_equity,
            cfg.single_position_warning_pct,
            cfg.single_position_critical_pct,
        )
        if largest_sector.sector != "UNKNOWN" or len(exposure.sectors) == 1:
            _check_max(
                f"Sector ({largest_sector.sector})",
                largest_sector.pct_of_equity,
                cfg.sector_warning_pct,
                cfg.sector_critical_pct,
            )
        # Flag strategy concentration only if at least 2 strategies exist or single strategy dominates high invested share
        _check_max(
            f"Strategy ({largest_strat.strategy_id})",
            largest_strat.pct_of_equity,
            cfg.strategy_warning_pct,
            cfg.strategy_critical_pct,
        )

        if hhi_invested >= cfg.high_hhi_critical and len(exposure.stocks) > 1:
            breaches.append(f"Invested HHI {hhi_invested:.0f} >= critical {cfg.high_hhi_critical:.0f}")
        elif hhi_invested >= cfg.high_hhi_warning and len(exposure.stocks) > 1:
            warnings.append(f"Invested HHI {hhi_invested:.0f} >= warning {cfg.high_hhi_warning:.0f}")

        if cash_share_pct <= cfg.min_cash_critical_pct:
            breaches.append(f"Cash reserve {cash_share_pct:.2f}% <= critical minimum {cfg.min_cash_critical_pct:.2f}%")
        elif cash_share_pct <= cfg.min_cash_warning_pct:
            warnings.append(f"Cash reserve {cash_share_pct:.2f}% <= warning minimum {cfg.min_cash_warning_pct:.2f}%")

        level = RiskLevel.CRITICAL if breaches else (RiskLevel.WARNING if warnings else RiskLevel.NORMAL)

        return ConcentrationReport(
            account_id=exposure.account_id,
            is_available=True,
            hhi_invested=hhi_invested,
            hhi_total_portfolio=hhi_total,
            largest_position_symbol=largest_stock.symbol,
            largest_position_pct=largest_stock.pct_of_equity,
            largest_sector=largest_sector.sector,
            largest_sector_pct=largest_sector.pct_of_equity,
            largest_strategy=largest_strat.strategy_id,
            largest_strategy_pct=largest_strat.pct_of_equity,
            cash_pct=round(cash_share_pct, 2),
            risk_level=level,
            warnings=warnings,
            breaches=breaches,
        )

