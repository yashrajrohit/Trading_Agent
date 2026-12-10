"""
Strategy, Regime, Symbol, Exit Reason & Monthly Return Breakdown Analyzer.
"""

from collections import defaultdict
from typing import List, Callable
import numpy as np

from backend.backtesting.schemas.portfolio_schema import BacktestTrade, PortfolioSnapshot
from backend.backtesting.schemas.performance_schema import GroupBreakdown, MonthlyPerformance


class StrategyAnalyzer:
    """Computes granular trade attribution across strategies, regimes, symbols, and months."""

    @staticmethod
    def _group_trades(trades: List[BacktestTrade], key_fn: Callable[[BacktestTrade], str]) -> List[GroupBreakdown]:
        buckets = defaultdict(list)
        for t in trades:
            buckets[key_fn(t) or "UNKNOWN"].append(t)

        results: List[GroupBreakdown] = []
        for k in sorted(buckets.keys()):
            items = buckets[k]
            cnt = len(items)
            wins = [t for t in items if t.net_pnl > 0]
            losses = [t for t in items if t.net_pnl < 0]
            gross = sum(t.gross_pnl for t in items)
            cost = sum(t.transaction_cost for t in items)
            net = sum(t.net_pnl for t in items)
            gp = sum(t.net_pnl for t in wins)
            gl = abs(sum(t.net_pnl for t in losses))
            pf = round(gp / gl, 2) if gl > 1e-9 else None
            avg_w = float(np.mean([t.net_pnl for t in wins])) if wins else 0.0
            avg_l = float(np.mean([t.net_pnl for t in losses])) if losses else 0.0
            exp = ((len(wins) / cnt) * avg_w) - ((len(losses) / cnt) * abs(avg_l)) if cnt > 0 else 0.0
            r_vals = [t.realized_r_multiple for t in items if t.realized_r_multiple is not None]
            avg_r = round(float(np.mean(r_vals)), 3) if r_vals else None
            avg_hold = round(float(np.mean([t.holding_period for t in items])), 2) if items else 0.0

            results.append(
                GroupBreakdown(
                    group_key=k,
                    total_trades=cnt,
                    winning_trades=len(wins),
                    losing_trades=len(losses),
                    win_rate_pct=round((len(wins) / cnt) * 100.0, 2) if cnt > 0 else 0.0,
                    gross_pnl=round(gross, 2),
                    transaction_cost=round(cost, 2),
                    net_pnl=round(net, 2),
                    profit_factor=pf,
                    expectancy=round(exp, 2),
                    average_r_multiple=avg_r,
                    average_holding_period=avg_hold,
                )
            )
        results.sort(key=lambda b: (-b.net_pnl, b.group_key))
        return results

    @classmethod
    def analyze_by_strategy(cls, trades: List[BacktestTrade]) -> List[GroupBreakdown]:
        return cls._group_trades(trades, lambda t: t.strategy_id)

    @classmethod
    def analyze_by_regime(cls, trades: List[BacktestTrade]) -> List[GroupBreakdown]:
        return cls._group_trades(trades, lambda t: t.entry_regime)

    @classmethod
    def analyze_by_symbol(cls, trades: List[BacktestTrade]) -> List[GroupBreakdown]:
        return cls._group_trades(trades, lambda t: t.symbol)

    @classmethod
    def analyze_by_exit_reason(cls, trades: List[BacktestTrade]) -> List[GroupBreakdown]:
        return cls._group_trades(trades, lambda t: t.exit_reason)

    @staticmethod
    def analyze_monthly_performance(
        initial_capital: float,
        snapshots: List[PortfolioSnapshot],
        trades: List[BacktestTrade],
    ) -> List[MonthlyPerformance]:
        if not snapshots:
            return []

        month_snaps = defaultdict(list)
        for s in snapshots:
            month_snaps[s.timestamp[:7]].append(s)

        month_trades = defaultdict(int)
        for t in trades:
            month_trades[t.exit_date[:7]] += 1

        results: List[MonthlyPerformance] = []
        prev_month_end_eq = initial_capital

        for ym in sorted(month_snaps.keys()):
            snaps = month_snaps[ym]
            end_eq = float(snaps[-1].total_equity)
            pnl = round(end_eq - prev_month_end_eq, 2)
            ret_pct = round((pnl / prev_month_end_eq) * 100.0, 2) if prev_month_end_eq > 0 else 0.0
            results.append(
                MonthlyPerformance(
                    year_month=ym,
                    return_pct=ret_pct,
                    pnl=pnl,
                    trades_closed=month_trades.get(ym, 0),
                )
            )
            prev_month_end_eq = end_eq

        return results

