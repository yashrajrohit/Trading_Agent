"""
Core Event-Driven Backtesting Engine for PS-02.
Replays historical NSE trading sessions using genuine WatchlistBuilder, StrategyService,
and RiskService subsystems, coupled to deterministic order execution, position lifecycle
management, cash/equity accounting, and performance analytics.
"""

from datetime import datetime, timedelta
from typing import Dict, List, Optional, Any, Callable
import time
import pandas as pd

from backend.data_engine.data_service import MarketDataService
from backend.indicators.indicator_service import IndicatorService
from backend.watchlist.watchlist_builder import WatchlistBuilder
from backend.strategy.strategy_service import StrategyService
from backend.strategy.registry import StrategyRegistry, create_default_registry
from backend.risk.schemas.risk_schema import RiskDecisionType
from backend.utils.helpers import get_current_ist_time
from backend.utils.logger import get_logger

from backend.backtesting.backtest_config import (
    BacktestConfig,
    HistoricalUniverseMode,
)
from backend.backtesting.data import (
    HistoricalCalendar,
    HistoricalUniverseProvider,
    HistoricalDataLoader,
    CachedMarketDataProxy,
    CachedIndicatorProxy,
)
from backend.backtesting.engine.simulation_clock import SimulationClock
from backend.backtesting.engine.event_queue import EventQueue
from backend.backtesting.execution import ExecutionSimulator
from backend.backtesting.portfolio import (
    CorporateActionHandler,
    PositionManager,
    PortfolioManager,
)
from backend.backtesting.risk import HistoricalRiskAdapter
from backend.backtesting.analytics import (
    PerformanceAnalyzer,
    BenchmarkAnalyzer,
    StrategyAnalyzer,
)
from backend.backtesting.schemas import (
    BacktestStatus,
    EventType,
    BacktestRun,
    BacktestResult,
    BacktestDataQualityIssue,
    SimulatedOrder,
    OrderType,
    OrderSide,
    OrderStatus,
    CorporateActionEvent,
)

logger = get_logger("backtest_engine")


class BacktestEngine:
    """Deterministic Event-Driven Historical Simulation Engine."""

    def __init__(
        self,
        market_data_service: Optional[MarketDataService] = None,
        indicator_service: Optional[IndicatorService] = None,
        strategy_registry: Optional[StrategyRegistry] = None,
    ):
        self.market_data_service = market_data_service or MarketDataService()
        self.indicator_service = indicator_service or IndicatorService(market_service=self.market_data_service)
        self.strategy_registry = strategy_registry or create_default_registry()

    def run(
        self,
        config: BacktestConfig,
        corporate_actions: Optional[List[CorporateActionEvent]] = None,
        point_in_time_records: Optional[List[Dict[str, Optional[str]]]] = None,
        entry_gate: Optional[Callable[[Any, str], bool]] = None,
    ) -> BacktestResult:
        """Execute complete isolated event-driven backtest."""
        t0 = time.perf_counter()
        created_ts = get_current_ist_time().isoformat()
        cfg_hash = config.compute_hash()
        bt_id = config.backtest_id or f"BT_{config.start_date.replace('-', '')}_{config.end_date.replace('-', '')}_{cfg_hash[:8]}"

        logger.info(
            f"[BacktestEngine] Starting backtest '{bt_id}' ({config.universe}) | "
            f"{config.start_date} to {config.end_date} | Capital=₹{config.initial_capital:,.0f} | Risk={config.risk_profile}"
        )

        # 1. Resolve Universe & Calendar
        universe_provider = HistoricalUniverseProvider(
            universe=config.universe,
            mode=config.historical_universe_mode,
            allow_current_universe_fallback=config.allow_current_universe_fallback,
            custom_symbols=config.custom_universe_symbols,
            market_data_service=self.market_data_service,
            point_in_time_records=point_in_time_records,
        )

        all_candidate_syms = universe_provider.get_all_candidate_symbols_for_range(
            config.start_date, config.end_date
        )

        # Fetch benchmark up to end_date for trading calendar & warmup start
        e_dt = datetime.strptime(config.end_date, "%Y-%m-%d").date()
        raw_bench = self.market_data_service.get_benchmark_data(end_date=e_dt)
        warmup_start = HistoricalCalendar.get_warmup_start_date(
            config.start_date, config.warmup_period, benchmark_df=raw_bench
        )

        # Batch-load all prices & indicators once
        loader = HistoricalDataLoader(self.market_data_service, self.indicator_service)
        dataset = loader.load_backtest_dataset(
            universe=config.universe,
            symbols=all_candidate_syms,
            warmup_start_date=warmup_start,
            end_date=config.end_date,
        )

        price_cache = dataset["price_cache"]
        indicator_cache = dataset["indicator_cache"]
        benchmark_df = dataset["benchmark_df"]
        bars_index = dataset["bars_index"]
        constituent_schemas = dataset["constituent_schemas"]

        trading_dates = HistoricalCalendar.build_trading_dates(
            start_date=config.start_date,
            end_date=config.end_date,
            benchmark_df=benchmark_df,
            price_map=price_cache,
        )
        if not trading_dates:
            raise ValueError(
                f"No valid historical trading dates available between {config.start_date} and {config.end_date}."
            )

        # 2. Initialize In-Memory Proxies & Real PS-02 Services
        market_proxy = CachedMarketDataProxy(
            universe=config.universe,
            price_cache=price_cache,
            benchmark_df=benchmark_df,
            constituent_schemas=constituent_schemas,
            universe_provider=universe_provider,
        )
        ind_proxy = CachedIndicatorProxy(indicator_cache=indicator_cache)

        watchlist_builder = WatchlistBuilder(
            market_data_service=market_proxy,  # type: ignore
            indicator_service=ind_proxy,      # type: ignore
        )
        strategy_service = StrategyService(
            registry=self.strategy_registry,
            config=config.strategy_config,
            market_data_service=market_proxy,  # type: ignore
            indicator_service=ind_proxy,      # type: ignore
        )
        risk_adapter = HistoricalRiskAdapter(backtest_id=bt_id, risk_config=config.risk_config)

        # 3. Initialize Execution, Position, Cash & Corporate Action Engines
        exec_sim = ExecutionSimulator(
            execution_config=config.execution_config,
            slippage_config=config.slippage_config,
            cost_config=config.transaction_cost_config,
        )
        pos_mgr = PositionManager(backtest_id=bt_id, execution_config=config.execution_config)
        port_mgr = PortfolioManager(backtest_id=bt_id, initial_capital=config.initial_capital)
        ca_handler = CorporateActionHandler(adjustment_basis="unadjusted_with_adj_close")
        ca_events = corporate_actions or []

        dq_issues: List[BacktestDataQualityIssue] = []
        clock = SimulationClock(trading_dates)
        event_queue = EventQueue(max_events=max(100_000, clock.total_sessions * 50))
        order_seq = 0
        order_entry_regime: Dict[str, str] = {}

        # Track daily realized P&L per session
        for sess_idx, cur_date, next_date, is_final in clock.iter_sessions():
            # Build daily event schedule
            event_queue.push(cur_date, EventType.SESSION_START)
            event_queue.push(cur_date, EventType.CORPORATE_ACTION)
            event_queue.push(cur_date, EventType.NEXT_SESSION_ENTRY_FILL)
            event_queue.push(cur_date, EventType.POSITION_STOP_CHECK)
            event_queue.push(cur_date, EventType.ORDER_EXPIRY_CHECK)
            event_queue.push(cur_date, EventType.PORTFOLIO_SNAPSHOT)
            if not is_final and next_date is not None:
                event_queue.push(cur_date, EventType.STRATEGY_EVALUATION, payload={"next_date": next_date})
            event_queue.push(cur_date, EventType.SESSION_END)

            # Session-local state
            session_bars: Dict[str, Dict[str, Any]] = {}
            for sym, sym_bars in bars_index.items():
                if cur_date in sym_bars:
                    session_bars[sym] = sym_bars[cur_date]

            entered_today_intraday_limit_pos_ids: set = set()
            daily_realized_pnl = 0.0
            last_detected_regime = "UNKNOWN"

            while not event_queue.is_empty():
                evt = event_queue.pop()
                if evt is None:
                    break

                if evt.event_type == EventType.SESSION_START:
                    continue

                elif evt.event_type == EventType.CORPORATE_ACTION:
                    if ca_events:
                        div_cash, _ = ca_handler.apply_events_for_date(
                            cur_date, ca_events, pos_mgr.get_open_positions()
                        )
                        if div_cash > 0:
                            port_mgr.credit_dividend_cash(div_cash)
                            daily_realized_pnl += div_cash

                elif evt.event_type == EventType.NEXT_SESSION_ENTRY_FILL:
                    # Only BUY orders with eligible_execution_date <= cur_date can fill here
                    fills = exec_sim.process_market_event(cur_date, session_bars)
                    for fill in fills:
                        if fill.side == OrderSide.BUY:
                            ord_obj = exec_sim.orders[fill.order_id]
                            # Guard against cash overdraft due to open gap > estimated buffer
                            total_req = round((fill.fill_price * fill.quantity) + fill.transaction_cost, 2)
                            if total_req > port_mgr.cash + 1e-6:
                                # Undo fill if cash insufficient (or shouldn't happen due to reservation buffer)
                                continue
                            port_mgr.apply_entry_fill(fill, ord_obj)
                            pos = pos_mgr.open_or_add_from_fill(
                                fill, ord_obj, entry_regime=order_entry_regime.get(ord_obj.order_id, "UNKNOWN")
                            )
                            if ord_obj.order_type == OrderType.LIMIT and fill.execution_reason == "BUY_LIMIT_INTRADAY_FILL":
                                entered_today_intraday_limit_pos_ids.add(pos.position_id)

                elif evt.event_type == EventType.POSITION_STOP_CHECK:
                    # Check stops, targets, ambiguity, max holding period, and final liquidation
                    trades_before = len(pos_mgr.closed_trades)
                    exit_fills, _ = pos_mgr.process_session_exits(
                        date_str=cur_date,
                        market_bars=session_bars,
                        exec_sim=exec_sim,
                        is_final_session=is_final,
                        entered_today_ids=entered_today_intraday_limit_pos_ids,
                    )
                    new_trades = pos_mgr.closed_trades[trades_before:]
                    for ef, tr in zip(exit_fills, new_trades):
                        port_mgr.apply_exit_fill(ef, realized_trade_net_pnl=tr.net_pnl)
                        daily_realized_pnl += tr.net_pnl

                elif evt.event_type == EventType.ORDER_EXPIRY_CHECK:
                    expired_orders = exec_sim.expire_stale_orders(cur_date)
                    for ex_ord in expired_orders:
                        port_mgr.release_order_reservation(ex_ord.order_id)

                elif evt.event_type == EventType.PORTFOLIO_SNAPSHOT:
                    # Update regime tag from latest watchlist evaluation if available
                    port_mgr.mark_to_market_and_snapshot(
                        date_str=cur_date,
                        open_positions=pos_mgr.get_open_positions(),
                        market_bars=session_bars,
                        market_regime=last_detected_regime,
                        dq_issues=dq_issues,
                    )

                elif evt.event_type == EventType.STRATEGY_EVALUATION:
                    nxt_date = evt.payload["next_date"]
                    # Strictly restrict proxies to <= cur_date so zero future data exists!
                    market_proxy.set_as_of_date(cur_date)
                    ind_proxy.set_as_of_date(cur_date)

                    # 1. Generate Historical Point-in-Time Watchlist (using bars <= cur_date)
                    wl = watchlist_builder.generate_watchlist(
                        trading_date=nxt_date,
                        config=config.watchlist_config,
                        save=False,
                        generate_report=False,
                    )
                    last_detected_regime = wl.market_regime.value
                    if port_mgr.snapshots:
                        port_mgr.snapshots[-1].market_regime = last_detected_regime

                    if not wl.candidates:
                        continue

                    # 2. Evaluate Watchlist via genuine StrategyService
                    strat_batch = strategy_service.evaluate_watchlist(
                        watchlist=wl,
                        config=config.strategy_config,
                    )
                    if not strat_batch.valid_trade_plans:
                        continue

                    candidate_plans = strat_batch.valid_trade_plans
                    if entry_gate is not None:
                        candidate_plans = [p for p in candidate_plans if entry_gate(p, cur_date)]
                        if not candidate_plans:
                            continue

                    # 3. Validate via genuine RiskService against updated historical PortfolioState
                    plan_decisions = risk_adapter.evaluate_plans(
                        plans=candidate_plans,
                        trading_date=cur_date,
                        portfolio_mgr=port_mgr,
                        position_mgr=pos_mgr,
                        daily_realized_pnl=daily_realized_pnl,
                        price_history_map={
                            s: df[df["date"].astype(str) <= cur_date]
                            for s, df in price_cache.items()
                            if not df.empty
                        },
                    )

                    # 4. Submit Risk-Approved Orders eligible ONLY on next session (nxt_date)
                    entry_otype = (
                        OrderType.LIMIT
                        if config.execution_config.default_entry_order_type == "LIMIT"
                        else OrderType.MARKET
                    )
                    for plan, dec in plan_decisions:
                        if dec.decision not in {RiskDecisionType.APPROVED, RiskDecisionType.APPROVED_WITH_RESTRICTIONS}:
                            continue
                        if dec.approved_quantity <= 0:
                            continue

                        order_seq += 1
                        ord_id = f"ORD_{cur_date.replace('-', '')}_{order_seq:05d}"
                        exp_date = (
                            nxt_date
                            if config.execution_config.unfilled_order_expiry_days <= 1
                            else (
                                datetime.strptime(nxt_date, "%Y-%m-%d").date()
                                + timedelta(days=config.execution_config.unfilled_order_expiry_days)
                            ).isoformat()
                        )
                        sim_order = SimulatedOrder(
                            order_id=ord_id,
                            backtest_id=bt_id,
                            trade_plan_id=plan.trade_plan_id,
                            signal_id=plan.signal_id,
                            symbol=plan.symbol,
                            strategy_id=plan.strategy_id,
                            order_type=entry_otype,
                            side=OrderSide.BUY,
                            quantity=dec.approved_quantity,
                            limit_price=(plan.entry_price if entry_otype == OrderType.LIMIT else None),
                            submitted_at=f"{cur_date}T16:00:00+05:30",
                            eligible_execution_date=nxt_date,
                            expiry_date=exp_date,
                            planned_stop_loss=plan.stop_loss,
                            planned_target_price=plan.target_price,
                            planned_risk_per_share=plan.risk_per_share,
                            sector=plan.sector,
                            sector_is_missing=plan.sector_is_missing,
                            metadata={"planned_entry_price": plan.entry_price},
                        )

                        if port_mgr.reserve_cash_for_order(sim_order):
                            exec_sim.submit_order(sim_order)
                            order_entry_regime[ord_id] = last_detected_regime
                        else:
                            rejected_ord = sim_order.model_copy(
                                update={"order_status": OrderStatus.REJECTED, "rejection_reason": "INSUFFICIENT_UNRESERVED_CASH"}
                            )
                            exec_sim.orders[ord_id] = rejected_ord
                            exec_sim.stats.total_orders += 1
                            exec_sim.stats.rejected_orders += 1

        # 4. Analytics & Reliability Compilation
        all_trades = pos_mgr.closed_trades
        snapshots = port_mgr.snapshots
        exec_stats = exec_sim.stats

        if exec_stats.total_fills > 0:
            total_notional = sum(f.reference_price * f.quantity for f in exec_sim.fills)
            if total_notional > 0:
                exec_stats.average_slippage_bps = round((exec_stats.total_slippage_cost / total_notional) * 10_000.0, 2)

        metrics = PerformanceAnalyzer.analyze(
            initial_capital=config.initial_capital,
            snapshots=snapshots,
            trades=all_trades,
            exec_stats=exec_stats,
            risk_free_rate_annual=config.risk_free_rate_annual,
        )
        bench_comp = BenchmarkAnalyzer.analyze(
            benchmark_symbol=config.benchmark_symbol,
            benchmark_df=benchmark_df,
            snapshots=snapshots,
            portfolio_metrics=metrics,
            bars_index=bars_index,
            trading_dates=trading_dates,
            universe_symbols=all_candidate_syms,
            initial_capital=config.initial_capital,
            slippage_config=config.slippage_config,
            cost_config=config.transaction_cost_config,
            corporate_actions=ca_events,
            universe_label=config.universe,
        )
        reliability = PerformanceAnalyzer.build_reliability_report(
            trades=all_trades,
            snapshots=snapshots,
            dq_warnings_count=len(dq_issues),
        )

        # 5. Explicit Warnings & Limitations Documentation
        warnings: List[str] = list(reliability.statistical_warnings)
        limitations: List[str] = [
            "Daily OHLCV bars cannot resolve exact intraday execution sequences; same-candle ambiguity uses configurable policy.",
            "Yahoo Finance OHLC prices are split-adjusted (`unadjusted_with_adj_close`); cash dividends are not reflected unless explicit CorporateActionEvents are provided.",
            "Slippage and NSE cash-delivery transaction fees are configurable model estimates, not guaranteed exchange fills.",
        ]
        if not universe_provider.is_survivorship_bias_free:
            sb_msg = (
                f"SURVIVORSHIP BIAS WARNING: Universe resolved via '{universe_provider.methodology_label}'. "
                "Historical pre-2026 NIFTY 50 constituent additions/removals are not archived in current DB."
            )
            warnings.insert(0, sb_msg)
            limitations.insert(0, sb_msg)

        duration_sec = round(time.perf_counter() - t0, 2)
        completed_ts = get_current_ist_time().isoformat()
        final_status = BacktestStatus.COMPLETED_WITH_WARNINGS if warnings else BacktestStatus.COMPLETED

        run_summary = BacktestRun(
            backtest_id=bt_id,
            backtest_name=config.backtest_name,
            status=final_status,
            universe=config.universe,
            historical_universe_methodology=universe_provider.methodology_label,
            is_survivorship_bias_free=universe_provider.is_survivorship_bias_free,
            start_date=config.start_date,
            end_date=config.end_date,
            initial_capital=config.initial_capital,
            final_equity=metrics.final_equity,
            total_return=metrics.total_return_pct,
            annualized_return=metrics.cagr_pct,
            maximum_drawdown=metrics.maximum_drawdown_pct,
            sharpe_ratio=metrics.sharpe_ratio,
            sortino_ratio=metrics.sortino_ratio,
            win_rate=metrics.win_rate_pct,
            profit_factor=metrics.profit_factor,
            total_trades=metrics.total_trades,
            benchmark_return=bench_comp.benchmark_total_return_pct,
            created_at=created_ts,
            completed_at=completed_ts,
            configuration_hash=cfg_hash,
            execution_duration_sec=duration_sec,
        )

        result = BacktestResult(
            run=run_summary,
            config=config,
            metrics=metrics,
            benchmark_comparison=bench_comp,
            execution_stats=exec_stats,
            reliability=reliability,
            risk_summary={
                "risk_profile": config.risk_profile,
                "total_risk_approvals": risk_adapter.total_approvals,
                "total_risk_rejections": risk_adapter.total_rejections,
                "daily_loss_breaches": risk_adapter.daily_loss_breaches,
                "kill_switch_activations": risk_adapter.kill_switch_trips,
                "max_consecutive_losses": metrics.max_consecutive_losses,
                "maximum_drawdown_pct": metrics.maximum_drawdown_pct,
                "maximum_exposure_pct": metrics.maximum_exposure_pct,
            },
            monthly_performance=StrategyAnalyzer.analyze_monthly_performance(
                config.initial_capital, snapshots, all_trades
            ),
            strategy_breakdowns=StrategyAnalyzer.analyze_by_strategy(all_trades),
            regime_breakdowns=StrategyAnalyzer.analyze_by_regime(all_trades),
            symbol_breakdowns=StrategyAnalyzer.analyze_by_symbol(all_trades),
            exit_reason_breakdowns=StrategyAnalyzer.analyze_by_exit_reason(all_trades),
            orders=list(exec_sim.orders.values()),
            fills=exec_sim.fills,
            trades=all_trades,
            open_positions_at_end=pos_mgr.get_open_positions(),
            snapshots=snapshots,
            data_quality_issues=dq_issues,
            warnings=warnings,
            limitations=limitations,
        )

        logger.info(
            f"[BacktestEngine] Completed '{bt_id}' in {duration_sec:.2f}s | Trades={metrics.total_trades} | "
            f"Return={metrics.total_return_pct:+.2f}% | MaxDD={metrics.maximum_drawdown_pct:.2f}% | Sharpe={metrics.sharpe_ratio}"
        )
        return result

