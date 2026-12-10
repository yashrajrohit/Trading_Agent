"""
Benchmark Analyzer for PS-02 Backtesting Engine.
Evaluates date-aligned excess return, tracking error, information ratio, and relative drawdown
with explicit price-return vs total-return labeling.
"""

import math
from datetime import datetime
from typing import Any, Dict, List, Optional
import pandas as pd
import numpy as np

from backend.backtesting.backtest_config import SlippageConfig, TransactionCostConfig
from backend.backtesting.execution.slippage_model import SlippageModel
from backend.backtesting.execution.transaction_cost_model import TransactionCostModel
from backend.backtesting.portfolio.corporate_action_handler import CorporateActionEvent, CorporateActionHandler
from backend.backtesting.schemas.execution_schema import OrderSide
from backend.backtesting.schemas.portfolio_schema import PortfolioSnapshot, SimulatedPosition
from backend.backtesting.schemas.performance_schema import (
    BenchmarkComparison,
    BuyAndHoldComparison,
    PerformanceMetrics,
)


class BenchmarkAnalyzer:
    """Computes date-aligned ^NSEI reference & cost-matched same-universe Buy-and-Hold comparison."""

    @staticmethod
    def simulate_same_universe_buy_and_hold(
        bars_index: Dict[str, Dict[str, Dict[str, Any]]],
        trading_dates: List[str],
        initial_capital: float,
        portfolio_total_return_pct: float,
        universe_label: str = "NIFTY_50",
        universe_symbols: Optional[List[str]] = None,
        slippage_config: Optional[SlippageConfig] = None,
        cost_config: Optional[TransactionCostConfig] = None,
        corporate_actions: Optional[List[CorporateActionEvent]] = None,
    ) -> Optional[BuyAndHoldComparison]:
        """
        Simulate equal-capital whole-share Buy-and-Hold across initial eligible symbols
        using identical dates, starting capital, slippage, corporate actions, and NSE delivery costs.
        """
        if not trading_dates or initial_capital <= 0 or not bars_index:
            return None

        t_start = trading_dates[0]
        t_end = trading_dates[-1]
        cand_syms = sorted(universe_symbols or list(bars_index.keys()))
        if not cand_syms:
            return None

        slip_model = SlippageModel(slippage_config or SlippageConfig())
        cost_model = TransactionCostModel(cost_config or TransactionCostConfig())
        ca_handler = CorporateActionHandler(adjustment_basis="unadjusted_with_adj_close")
        ca_events = corporate_actions or []

        # Determine symbols eligible at t_start (point-in-time: no hindsight inclusion of later IPOs)
        entry_prices: Dict[str, float] = {}
        entry_vols: Dict[str, Optional[float]] = {}
        for sym in cand_syms:
            bar0 = bars_index.get(sym, {}).get(t_start)
            if not bar0:
                continue
            ref = float(bar0.get("open") or 0.0)
            if ref <= 0:
                ref = float(bar0.get("close") or 0.0)
            if ref > 0:
                entry_prices[sym] = ref
                entry_vols[sym] = float(bar0.get("volume")) if bar0.get("volume") is not None else None

        if not entry_prices:
            return BuyAndHoldComparison(
                universe_or_symbols=universe_label,
                symbols_evaluated=len(cand_syms),
                symbols_purchased=0,
                start_date=t_start,
                end_date=t_end,
                initial_capital=initial_capital,
                final_equity=initial_capital,
                unallocated_cash=initial_capital,
                total_return_pct=0.0,
                cagr_pct=0.0,
                max_drawdown_pct=0.0,
                excess_return_vs_bh_pct=round(portfolio_total_return_pct, 2),
                data_coverage_pct=0.0,
                matched_sessions=len(trading_dates),
                corporate_action_note="No symbols had valid price bar at t_start.",
            )

        per_budget = initial_capital / len(entry_prices)
        cash = float(initial_capital)
        holdings: Dict[str, int] = {}
        last_valid_px: Dict[str, float] = {}
        total_tx_costs = 0.0
        total_slip_costs = 0.0

        for sym, ref_px in entry_prices.items():
            # Conservative cost+slippage headroom so whole-share purchase fits cleanly inside budget
            fill_px, _, _, _ = slip_model.apply_slippage(ref_px, OrderSide.BUY, 1, session_volume=entry_vols.get(sym))
            max_affordable = int(per_budget // (fill_px * 1.004))
            while max_affordable > 0:
                f_px, _, slip_c, _ = slip_model.apply_slippage(
                    ref_px, OrderSide.BUY, max_affordable, session_volume=entry_vols.get(sym)
                )
                cb = cost_model.calculate_costs(f_px, max_affordable, OrderSide.BUY, slippage_cost=slip_c)
                total_debit = round((f_px * max_affordable) + cb.total_transaction_cost, 2)
                if total_debit <= cash + 1e-6 and total_debit <= per_budget + 1.0:
                    cash = round(cash - total_debit, 2)
                    holdings[sym] = max_affordable
                    last_valid_px[sym] = float(bars_index[sym][t_start].get("close") or f_px)
                    total_tx_costs += cb.total_transaction_cost
                    total_slip_costs += cb.slippage_cost
                    break
                max_affordable -= 1

        unallocated_cash = round(cash, 2)
        if not holdings:
            return BuyAndHoldComparison(
                universe_or_symbols=universe_label,
                symbols_evaluated=len(cand_syms),
                symbols_purchased=0,
                start_date=t_start,
                end_date=t_end,
                initial_capital=initial_capital,
                final_equity=initial_capital,
                unallocated_cash=initial_capital,
                total_return_pct=0.0,
                cagr_pct=0.0,
                max_drawdown_pct=0.0,
                excess_return_vs_bh_pct=round(portfolio_total_return_pct, 2),
                data_coverage_pct=round((len(entry_prices) / len(cand_syms)) * 100.0, 2),
                matched_sessions=len(trading_dates),
                corporate_action_note="Insufficient budget per symbol to purchase whole shares.",
            )

        peak = -1.0
        max_dd = 0.0
        eq_series: List[float] = []
        div_cash_total = 0.0

        for s_idx, d_str in enumerate(trading_dates):
            if ca_events:
                mock_positions = [
                    SimulatedPosition(
                        position_id=f"BH_{sym}",
                        backtest_id="BH_REF",
                        symbol=sym,
                        strategy_id="BUY_AND_HOLD",
                        entry_date=t_start,
                        entry_price=entry_prices[sym],
                        quantity=qty,
                        initial_quantity=qty,
                        stop_loss=0.0,
                        target_price=0.0,
                        entry_transaction_cost=0.0,
                        entry_slippage_cost=0.0,
                    )
                    for sym, qty in holdings.items()
                ]
                div_c, _ = ca_handler.apply_events_for_date(d_str, ca_events, mock_positions)
                if div_c > 0:
                    cash = round(cash + div_c, 2)
                    div_cash_total += div_c

            is_last = s_idx == (len(trading_dates) - 1)
            mkt_val = 0.0
            for sym, qty in holdings.items():
                bar = bars_index.get(sym, {}).get(d_str)
                if bar and float(bar.get("close") or 0.0) > 0:
                    last_valid_px[sym] = float(bar["close"])
                px = last_valid_px.get(sym, entry_prices[sym])

                if is_last:
                    vol = float(bar.get("volume")) if (bar and bar.get("volume") is not None) else None
                    exit_px, _, slip_exit, _ = slip_model.apply_slippage(px, OrderSide.SELL, qty, session_volume=vol)
                    cb_exit = cost_model.calculate_costs(exit_px, qty, OrderSide.SELL, slippage_cost=slip_exit)
                    net_liq = round((exit_px * qty) - cb_exit.total_transaction_cost, 2)
                    mkt_val += net_liq
                    total_tx_costs += cb_exit.total_transaction_cost
                    total_slip_costs += cb_exit.slippage_cost
                else:
                    mkt_val += px * qty

            equity = round(cash + mkt_val, 2)
            eq_series.append(equity)
            peak = max(peak, equity)
            if peak > 0:
                max_dd = max(max_dd, ((peak - equity) / peak) * 100.0)

        final_eq = eq_series[-1]
        bh_ret = ((final_eq / initial_capital) - 1.0) * 100.0
        d0 = datetime.strptime(t_start, "%Y-%m-%d").date()
        d1 = datetime.strptime(t_end, "%Y-%m-%d").date()
        elapsed = max(1, (d1 - d0).days)
        bh_cagr = (((final_eq / initial_capital) ** (365.25 / elapsed)) - 1.0) * 100.0 if final_eq > 0 else None

        cov_pct = round((len(entry_prices) / len(cand_syms)) * 100.0, 2)
        return BuyAndHoldComparison(
            universe_or_symbols=universe_label,
            symbols_evaluated=len(cand_syms),
            symbols_purchased=len(holdings),
            start_date=t_start,
            end_date=t_end,
            initial_capital=round(initial_capital, 2),
            final_equity=round(final_eq, 2),
            unallocated_cash=unallocated_cash,
            total_return_pct=round(bh_ret, 2),
            cagr_pct=round(bh_cagr, 2) if bh_cagr is not None and not math.isnan(bh_cagr) else None,
            max_drawdown_pct=round(max_dd, 2),
            excess_return_vs_bh_pct=round(portfolio_total_return_pct - bh_ret, 2),
            total_transaction_costs=round(total_tx_costs, 2),
            total_slippage_cost=round(total_slip_costs, 2),
            data_coverage_pct=cov_pct,
            matched_sessions=len(trading_dates),
            cost_model="NSE_CASH_DELIVERY_MATCHED",
            corporate_action_note=(
                f"Dividends credited: ₹{div_cash_total:,.2f}; split-adjusted OHLC basis."
                if ca_events
                else "Split-adjusted Yahoo OHLC basis; no explicit CorporateActionEvents supplied."
            ),
        )

    @staticmethod
    def analyze(
        benchmark_symbol: str,
        benchmark_df: Optional[pd.DataFrame],
        snapshots: List[PortfolioSnapshot],
        portfolio_metrics: PerformanceMetrics,
        bars_index: Optional[Dict[str, Dict[str, Dict[str, Any]]]] = None,
        trading_dates: Optional[List[str]] = None,
        universe_symbols: Optional[List[str]] = None,
        initial_capital: Optional[float] = None,
        slippage_config: Optional[SlippageConfig] = None,
        cost_config: Optional[TransactionCostConfig] = None,
        corporate_actions: Optional[List[CorporateActionEvent]] = None,
        universe_label: str = "NIFTY_50",
    ) -> BenchmarkComparison:
        bh_comp: Optional[BuyAndHoldComparison] = None
        if bars_index and trading_dates and initial_capital:
            bh_comp = BenchmarkAnalyzer.simulate_same_universe_buy_and_hold(
                bars_index=bars_index,
                trading_dates=trading_dates,
                initial_capital=initial_capital,
                portfolio_total_return_pct=portfolio_metrics.total_return_pct,
                universe_label=universe_label,
                universe_symbols=universe_symbols,
                slippage_config=slippage_config,
                cost_config=cost_config,
                corporate_actions=corporate_actions,
            )

        if benchmark_df is None or benchmark_df.empty or not snapshots or "date" not in benchmark_df.columns:
            return BenchmarkComparison(benchmark_symbol=benchmark_symbol, matched_sessions=0, buy_and_hold=bh_comp)

        snap_dates = [s.timestamp for s in snapshots]
        b_map = dict(zip(benchmark_df["date"].astype(str), benchmark_df["close"].astype(float)))

        matched_dates = [d for d in snap_dates if d in b_map and b_map[d] > 0]
        if len(matched_dates) < 2:
            return BenchmarkComparison(benchmark_symbol=benchmark_symbol, matched_sessions=len(matched_dates), buy_and_hold=bh_comp)

        b_start = b_map[matched_dates[0]]
        b_end = b_map[matched_dates[-1]]
        b_ret_pct = ((b_end / b_start) - 1.0) * 100.0

        d0 = datetime.strptime(matched_dates[0], "%Y-%m-%d").date()
        d1 = datetime.strptime(matched_dates[-1], "%Y-%m-%d").date()
        elapsed = max(1, (d1 - d0).days)
        b_cagr = (((b_end / b_start) ** (365.25 / elapsed)) - 1.0) * 100.0 if b_end > 0 and b_start > 0 else None

        # Benchmark running peak & max drawdown over matched dates
        peak = -1.0
        b_max_dd = 0.0
        for d in matched_dates:
            val = b_map[d]
            if val > peak:
                peak = val
            dd = ((peak - val) / peak) * 100.0 if peak > 0 else 0.0
            b_max_dd = max(b_max_dd, dd)

        # Daily active returns for tracking error and information ratio
        snap_ret_map = {s.timestamp: s.daily_return / 100.0 for s in snapshots}
        active_rets = []
        for idx in range(1, len(matched_dates)):
            d_prev = matched_dates[idx - 1]
            d_cur = matched_dates[idx]
            b_daily = (b_map[d_cur] / b_map[d_prev]) - 1.0
            p_daily = snap_ret_map.get(d_cur, 0.0)
            active_rets.append(p_daily - b_daily)

        te_pct = None
        ir = None
        if len(active_rets) >= 2:
            arr = np.array(active_rets, dtype=float)
            std_act = float(np.std(arr, ddof=1))
            if std_act > 1e-12:
                te_pct = round(math.sqrt(252.0) * std_act * 100.0, 2)
                mean_act = float(np.mean(arr))
                ir = round(math.sqrt(252.0) * (mean_act / std_act), 3)

        excess_ret = round(portfolio_metrics.total_return_pct - b_ret_pct, 2)

        return BenchmarkComparison(
            benchmark_symbol=benchmark_symbol,
            benchmark_convention="PRICE_RETURN_ONLY (spot index ^NSEI vs net price-return + transaction cost portfolio)",
            benchmark_total_return_pct=round(b_ret_pct, 2),
            benchmark_cagr_pct=round(b_cagr, 2) if b_cagr is not None and not math.isnan(b_cagr) else None,
            benchmark_max_drawdown_pct=round(b_max_dd, 2),
            excess_return_pct=excess_ret,
            tracking_error_pct=te_pct,
            information_ratio=ir,
            matched_sessions=len(matched_dates),
            buy_and_hold=bh_comp,
        )

