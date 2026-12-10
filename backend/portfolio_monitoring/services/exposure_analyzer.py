"""
Exposure Analyzer for PS-05 Portfolio Monitoring Engine.
Calculates stock, sector, strategy, and cash vs invested exposure with zero double-counting.
Never guesses missing sector or strategy metadata (always assigns 'UNKNOWN').
"""

from collections import defaultdict
from typing import Dict, List

from backend.portfolio_monitoring.schemas import (
    CashExposure,
    ExposureSummary,
    MonitoredPosition,
    PortfolioStateView,
    PortfolioValuationSummary,
    SectorExposure,
    StockExposure,
    StrategyExposure,
)


class ExposureAnalyzer:
    """Computes clean, non-overlapping portfolio exposure dimensions."""

    def analyze(
        self,
        state: PortfolioStateView,
        positions: List[MonitoredPosition],
        valuation: PortfolioValuationSummary,
    ) -> ExposureSummary:
        total_cost = round(sum(p.cost_basis for p in positions), 2)
        basis_equity = valuation.total_equity if valuation.valuation_complete else None

        stock_rows: List[StockExposure] = []
        sector_acc: Dict[str, List[MonitoredPosition]] = defaultdict(list)
        strat_acc: Dict[str, List[MonitoredPosition]] = defaultdict(list)

        for p in sorted(positions, key=lambda x: x.symbol):
            sec = p.sector if p.sector and p.sector.strip() else "UNKNOWN"
            strat = p.strategy_id if p.strategy_id and p.strategy_id.strip() else "UNKNOWN"
            sector_acc[sec].append(p)
            strat_acc[strat].append(p)

            pct_cost = round((p.cost_basis / total_cost) * 100.0, 2) if total_cost > 0 else 0.0
            pct_eq = (
                round((p.market_value / basis_equity) * 100.0, 2)
                if basis_equity and basis_equity > 0 and p.market_value is not None
                else None
            )
            stock_rows.append(
                StockExposure(
                    symbol=p.symbol,
                    sector=sec,
                    strategy_id=strat,
                    quantity=p.net_quantity,
                    cost_basis=p.cost_basis,
                    market_value=p.market_value,
                    pct_of_invested_cost=pct_cost,
                    pct_of_equity=pct_eq,
                    is_unpriced=p.is_missing_price or p.market_value is None,
                )
            )

        sectors: List[SectorExposure] = []
        for sec in sorted(sector_acc.keys()):
            items = sector_acc[sec]
            sec_cost = round(sum(i.cost_basis for i in items), 2)
            all_priced = all(i.market_value is not None for i in items)
            sec_mv = round(sum(float(i.market_value or 0.0) for i in items), 2) if all_priced else None
            sectors.append(
                SectorExposure(
                    sector=sec,
                    positions_count=len(items),
                    symbols=[i.symbol for i in items],
                    cost_basis=sec_cost,
                    market_value=sec_mv,
                    pct_of_equity=(
                        round((sec_mv / basis_equity) * 100.0, 2)
                        if basis_equity and basis_equity > 0 and sec_mv is not None
                        else None
                    ),
                    pct_of_invested_cost=round((sec_cost / total_cost) * 100.0, 2) if total_cost > 0 else 0.0,
                )
            )

        strategies: List[StrategyExposure] = []
        for st_id in sorted(strat_acc.keys()):
            items = strat_acc[st_id]
            st_cost = round(sum(i.cost_basis for i in items), 2)
            all_priced = all(i.market_value is not None for i in items)
            st_mv = round(sum(float(i.market_value or 0.0) for i in items), 2) if all_priced else None
            strategies.append(
                StrategyExposure(
                    strategy_id=st_id,
                    positions_count=len(items),
                    symbols=[i.symbol for i in items],
                    cost_basis=st_cost,
                    market_value=st_mv,
                    pct_of_equity=(
                        round((st_mv / basis_equity) * 100.0, 2)
                        if basis_equity and basis_equity > 0 and st_mv is not None
                        else None
                    ),
                    pct_of_invested_cost=round((st_cost / total_cost) * 100.0, 2) if total_cost > 0 else 0.0,
                )
            )

        cash_pct = (
            round((state.current_cash / basis_equity) * 100.0, 2)
            if basis_equity and basis_equity > 0
            else None
        )
        inv_pct = (
            round((valuation.total_market_value / basis_equity) * 100.0, 2)
            if basis_equity and basis_equity > 0 and valuation.total_market_value is not None
            else None
        )

        return ExposureSummary(
            account_id=state.account_id,
            valuation_complete=valuation.valuation_complete,
            basis_equity=basis_equity,
            stocks=stock_rows,
            sectors=sectors,
            strategies=strategies,
            cash_exposure=CashExposure(
                total_cash=state.current_cash,
                available_cash=state.available_cash,
                reserved_cash=state.reserved_cash,
                invested_cost_basis=total_cost,
                known_market_value=valuation.known_market_value,
                cash_pct_of_equity=cash_pct,
                invested_pct_of_equity=inv_pct,
            ),
        )

