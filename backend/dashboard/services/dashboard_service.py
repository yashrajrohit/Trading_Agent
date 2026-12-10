"""
Unified Dashboard Facade Service for PS-12.
Coordinates bounded TTL caching, read-only platform readers, experiment comparison,
global search, and system observability strictly in RESEARCH_ONLY mode.
"""

from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from backend.dashboard.adapters.platform_reader import PlatformReadOnlyReader
from backend.dashboard.cache.cache_service import DashboardCacheService
from backend.dashboard.config import DashboardConfig
from backend.dashboard.observability.observability_service import SystemObservabilityService
from backend.dashboard.schemas import (
    OverviewCardMetric,
    OverviewChartMeta,
    OverviewDashboardData,
)
from backend.paper_trading.market.market_session_manager import MarketSessionManager


class DashboardService:
    """Master read-only coordinator for PS-12 API endpoints."""

    def __init__(
        self,
        config: Optional[DashboardConfig] = None,
        reader: Optional[PlatformReadOnlyReader] = None,
        observability: Optional[SystemObservabilityService] = None,
        cache_service: Optional[DashboardCacheService] = None,
    ):
        self.config = config or DashboardConfig()
        self.cache = cache_service or DashboardCacheService(self.config.cache.max_entries)
        self.reader = reader or PlatformReadOnlyReader()
        self.observability = observability or SystemObservabilityService(config=self.config, cache_service=self.cache, market_data_service=self.reader.mds)
        self.session_mgr = MarketSessionManager()

    def get_overview(self, force_refresh: bool = False) -> tuple[OverviewDashboardData, Dict[str, Any]]:
        def _build() -> OverviewDashboardData:
            now_ist = self.session_mgr.ensure_ist()
            phase = self.session_mgr.get_session_phase(now_ist)
            obs = self.observability.get_observability_snapshot(log_limit=20, persist_snapshot=False)
            mkt = self.reader.get_market_overview(limit_bars=60)
            bts = self.reader.list_backtests(limit=20)
            pt = self.reader.get_paper_trading_overview()
            ps11 = self.reader.get_strategy_intelligence_overview()
            ps10 = self.reader.get_execution_research_overview()
            ps09 = self.reader.get_portfolio_overview()

            # Build cards strictly from observed records (show N/A when unavailable, never silent zero)
            reg_strats = len((ps11.get("universe_report") or {}).get("strategies") or [])
            if reg_strats == 0:
                reg_strats = len(self.reader.get_strategy_research_overview().get("versions") or [])
            elig_cnt = (ps11.get("universe_report") or {}).get("eligible_count", 0)
            res_only_cnt = (ps11.get("universe_report") or {}).get("research_only_count", 0)

            acc0 = (pt.get("accounts") or [None])[0]
            latest_bt = (bts.get("items") or [None])[0]
            tca = ps10.get("latest_cost_analysis") or {}
            ps09_run = (ps09.get("ps09_allocation_runs") or [None])[0]
            ps09_cap = (ps09_run.get("allocated_capital") if ps09_run else None)

            cards = [
                OverviewCardMetric(
                    key="nifty50",
                    label="NIFTY 50 Index (^NSEI)",
                    value=f"{mkt.latest_close:,.2f}" if mkt.latest_close is not None else "N/A",
                    sublabel=(
                        f"{mkt.latest_date or 'No Date'} | Regime: {mkt.current_regime} "
                        f"({mkt.available_constituents}/{mkt.expected_constituents} local EOD)"
                    ),
                    status="WARN" if mkt.missing_or_inactive_symbols else "INFO",
                ),
                OverviewCardMetric(
                    key="strategies",
                    label="Strategies (PS-07 / PS-11)",
                    value=f"{reg_strats} Registered" if reg_strats else "N/A",
                    sublabel=f"Promoted: {elig_cnt} | Research-Only: {res_only_cnt}",
                    status="WARN",
                ),
                OverviewCardMetric(
                    key="latest_backtest",
                    label="Latest Backtest",
                    value=f"{latest_bt['total_return_pct']:+.2f}%" if latest_bt and latest_bt.get("total_return_pct") is not None else "N/A",
                    sublabel=f"{latest_bt['strategy']} ({latest_bt['start_date']}..{latest_bt['end_date']})" if latest_bt else "No backtest runs",
                    status="NEGATIVE" if (latest_bt and (latest_bt.get("total_return_pct") or 0) < 0) else "INFO",
                ),
                OverviewCardMetric(
                    key="paper_account",
                    label="Paper Account (SIGNAL_ONLY)",
                    value=f"₹{acc0['total_equity']:,.2f}" if acc0 else "N/A",
                    sublabel=f"{acc0['account_name']} | Orders: {acc0['orders_count']} (SIGNAL_ONLY)" if acc0 else "No paper account",
                    status="RESEARCH",
                ),
                OverviewCardMetric(
                    key="ps09_alloc",
                    label="PS-09 Latest Allocation",
                    value=f"₹{ps09_cap:,.2f}" if ps09_cap is not None else (f"{len(ps09.get('ps09_allocation_runs') or [])} Runs" if ps09.get("ps09_allocation_runs") else "N/A"),
                    sublabel=f"No persistent allocator edge established ({ps09_run['optimizer_type']})" if ps09_run else "No allocation runs",
                    status="INFO",
                ),
                OverviewCardMetric(
                    key="tca_cost",
                    label="PS-10 Avg One-Way Cost",
                    value=f"{tca['mean_cost_bps']:.2f} bps" if tca.get("mean_cost_bps") is not None else "N/A",
                    sublabel=f"L1/L2 Microstructure: UNAVAILABLE | {tca.get('total_orders_analyzed', 0)} orders analyzed",
                    status="WARN",
                ),
            ]
            comp_rows = (ps11.get("allocation_comparison") or {}).get("method_rows") or []
            ew_row = next((r for r in comp_rows if r.get("method") == "ALLOC_A_EQUAL_WEIGHT"), None)
            ad_row = next((r for r in comp_rows if r.get("method") == "ALLOC_I_COMBINED_ADAPTIVE"), None)
            ps11_sub = (
                f"Adaptive {ad_row.get('net_return_pct'):+.2f}% vs EW {ew_row.get('net_return_pct'):+.2f}% (net)"
                if ad_row and ew_row and ad_row.get("net_return_pct") is not None and ew_row.get("net_return_pct") is not None
                else ((ps11.get("allocation_comparison") or {}).get("conclusion") or "Multi-strategy adaptive allocation research")
            )
            ps11_card = OverviewCardMetric(
                key="ps11_verdict",
                label="PS-11 Adaptive Verdict",
                value=str(ps11.get("overall_conclusion") or "UNASSESSED"),
                sublabel=ps11_sub,
                status="WARN",
            )
            cards.extend(
                [
                    ps11_card,
                    OverviewCardMetric(
                        key="system_health",
                        label="System Health",
                        value=obs.overall_status.value,
                        sublabel=f"DB: {'OK' if obs.database.connected else 'ERR'} ({obs.database.probe_latency_ms} ms) | {obs.freshness[0].freshness_status.value if obs.freshness else 'UNKNOWN'}",
                        status="OK" if obs.database.connected else "ERROR",
                    ),
                ]
            )

            # Build chart from a real persisted backtest equity curve with full source provenance
            chart_meta = OverviewChartMeta()
            eq_series: List[Dict[str, Any]] = []
            if bts.get("items"):
                # Prefer primary portfolio/strategy 2026 run with rich curve
                pick = next((x for x in bts["items"] if x["start_date"] == "2026-01-01" and x["total_trades"] > 0), bts["items"][0])
                det = self.reader.get_backtest_detail(pick["backtest_id"])
                if det and det.get("equity_curve"):
                    eq_series = det["equity_curve"]
                    chart_meta = OverviewChartMeta(
                        source_experiment_id=det["backtest_id"],
                        date_range=f"{det['start_date']}..{det['end_date']}",
                        benchmark="^NSEI (NIFTY 50)",
                        data_frequency="1D_EOD",
                        return_basis="NET_AFTER_COSTS",
                        evaluation_type="SIMULATED_HISTORICAL_BACKTEST",
                        cost_assumptions=det.get("cost_model", "NSE_CASH_DELIVERY_2025_EST"),
                    )

            perf_snaps = (ps11.get("performance_report") or {}).get("snapshots") or []
            strat_rows = [
                {
                    "strategy_id": s["strategy_id"],
                    "total_trades": s["total_trades"],
                    "gross_return_pct": s.get("gross_return_pct"),
                    "net_return_pct": s.get("net_return_pct"),
                    "sharpe_ratio": s.get("sharpe_ratio"),
                    "max_drawdown_pct": s.get("max_drawdown_pct"),
                    "expectancy_inr": s.get("expectancy_inr"),
                    "cost_sensitive": (s.get("cost_sensitivity") or {}).get("cost_sensitive", False),
                    "last_span": f"{s.get('start_date')}..{s.get('end_date')}",
                }
                for s in perf_snaps
            ]

            ps11_rationale = (ps11.get("allocation_comparison") or {}).get("conclusion_rationale")
            warnings = [
                "RESEARCH_ONLY: No real-money execution or automated paper order placement is active.",
                f"PS-11 Adaptive Allocation verdict is {ps11.get('overall_conclusion') or 'UNASSESSED'}"
                + (f": {ps11_rationale}" if ps11_rationale else "."),
                "Historical NIFTY 50 constituent coverage is non-survivorship-free; genuine L1/L2 microstructure & VWAP remain UNAVAILABLE.",
            ]
            if mkt.missing_or_inactive_symbols:
                warnings.append(
                    f"Missing local OHLCV Parquet data for {len(mkt.missing_or_inactive_symbols)} NIFTY 50 symbol(s): "
                    f"{', '.join(mkt.missing_or_inactive_symbols)} (preserved as missing, not fabricated)."
                )
            miss_sec = (mkt.sector_coverage or {}).get("UNKNOWN_MISSING", 0)
            if miss_sec > 0:
                warnings.append(
                    f"Stock.sector metadata is NULL for {miss_sec}/{len(mkt.constituents) or 50} NIFTY 50 constituents "
                    "(sector constraints report INCOMPLETE_SECTOR_VALIDATION rather than fabricating sectors)."
                )

            return OverviewDashboardData(
                market_session_status=phase.value,
                current_ist_time=now_ist.isoformat(),
                last_market_data_date=mkt.latest_date,
                overall_health=obs.overall_status,
                key_findings_warnings=warnings,
                cards=cards,
                performance_chart_meta=chart_meta,
                equity_comparison_series=eq_series,
                strategies_summary=strat_rows,
                subsystems_health=obs.subsystems,
            )

        return self.cache.get_or_compute("overview", self.config.cache.system_health_ttl_sec, _build, force_refresh=force_refresh)

    def get_market(self, limit_bars: int = 180, force_refresh: bool = False) -> tuple[Any, Dict[str, Any]]:
        return self.cache.get_or_compute(
            f"market_{limit_bars}",
            self.config.cache.market_data_ttl_sec,
            lambda: self.reader.get_market_overview(limit_bars=limit_bars),
            force_refresh=force_refresh,
        )

    def get_watchlist_scanner(self, force_refresh: bool = False) -> tuple[Dict[str, Any], Dict[str, Any]]:
        return self.cache.get_or_compute(
            "watchlist_scanner",
            self.config.cache.market_data_ttl_sec,
            self.reader.get_watchlist_and_scanner,
            force_refresh=force_refresh,
        )

    def get_backtests(self, strategy: Optional[str] = None, limit: int = 50, offset: int = 0) -> tuple[Dict[str, Any], Dict[str, Any]]:
        return self.cache.get_or_compute(
            f"backtests_{strategy}_{limit}_{offset}",
            self.config.cache.research_ttl_sec,
            lambda: self.reader.list_backtests(strategy=strategy, limit=limit, offset=offset),
        )

    def get_backtest_detail(self, backtest_id: str) -> tuple[Optional[Dict[str, Any]], Dict[str, Any]]:
        return self.cache.get_or_compute(
            f"backtest_detail_{backtest_id}",
            self.config.cache.research_ttl_sec,
            lambda: self.reader.get_backtest_detail(backtest_id),
        )

    def get_strategy_research(self, force_refresh: bool = False) -> tuple[Dict[str, Any], Dict[str, Any]]:
        return self.cache.get_or_compute(
            "strategy_research",
            self.config.cache.research_ttl_sec,
            self.reader.get_strategy_research_overview,
            force_refresh=force_refresh,
        )

    def get_paper_trading(self, force_refresh: bool = False) -> tuple[Dict[str, Any], Dict[str, Any]]:
        return self.cache.get_or_compute(
            "paper_trading",
            self.config.cache.paper_trading_ttl_sec,
            self.reader.get_paper_trading_overview,
            force_refresh=force_refresh,
        )

    def get_portfolio(self, force_refresh: bool = False) -> tuple[Dict[str, Any], Dict[str, Any]]:
        return self.cache.get_or_compute(
            "portfolio",
            self.config.cache.paper_trading_ttl_sec,
            self.reader.get_portfolio_overview,
            force_refresh=force_refresh,
        )

    def get_trade_journal(self, strategy: Optional[str] = None, symbol: Optional[str] = None, limit: int = 100) -> tuple[Dict[str, Any], Dict[str, Any]]:
        return self.cache.get_or_compute(
            f"journal_{strategy}_{symbol}_{limit}",
            self.config.cache.paper_trading_ttl_sec,
            lambda: self.reader.get_trade_journal_overview(strategy=strategy, symbol=symbol, limit=limit),
        )

    def get_execution_research(self, force_refresh: bool = False) -> tuple[Dict[str, Any], Dict[str, Any]]:
        return self.cache.get_or_compute(
            "execution_research",
            self.config.cache.research_ttl_sec,
            self.reader.get_execution_research_overview,
            force_refresh=force_refresh,
        )

    def get_news_events(self, symbol: Optional[str] = None, limit: int = 50) -> tuple[Dict[str, Any], Dict[str, Any]]:
        return self.cache.get_or_compute(
            f"news_{symbol}_{limit}",
            self.config.cache.research_ttl_sec,
            lambda: self.reader.get_news_and_events_overview(symbol=symbol, limit=limit),
        )

    def get_strategy_intelligence(self, force_refresh: bool = False) -> tuple[Dict[str, Any], Dict[str, Any]]:
        return self.cache.get_or_compute(
            "strategy_intelligence",
            self.config.cache.research_ttl_sec,
            self.reader.get_strategy_intelligence_overview,
            force_refresh=force_refresh,
        )

    def get_experiments(self, subsystem: Optional[str] = None, limit: int = 100) -> tuple[Dict[str, Any], Dict[str, Any]]:
        items = self.reader.list_all_experiments(subsystem=subsystem, limit=limit)
        return {"total": len(items), "items": [i.model_dump() for i in items]}, {
            "cache_hit": False,
            "age_seconds": 0.0,
            "cached_at_utc": datetime.now(timezone.utc).isoformat(),
        }

    def compare_experiments(self, exp_a: str, exp_b: str) -> Dict[str, Any]:
        all_exps = {e.experiment_id: e for e in self.reader.list_all_experiments(limit=200)}
        ea = all_exps.get(exp_a)
        eb = all_exps.get(exp_b)
        if not ea or not eb:
            return {"found": False, "error": "One or both experiment IDs not found."}
        warnings: List[str] = []
        if ea.subsystem != eb.subsystem:
            warnings.append(f"DIFFERENT_SUBSYSTEMS:{ea.subsystem} vs {eb.subsystem}")
        if ea.start_date != eb.start_date or ea.end_date != eb.end_date:
            warnings.append(f"DATE_MISMATCH:{ea.start_date}..{ea.end_date} vs {eb.start_date}..{eb.end_date}")
        if ea.metadata.get("capital") != eb.metadata.get("capital"):
            warnings.append("CAPITAL_OR_COST_METADATA_DIFFERENT")
        return {
            "found": True,
            "compatible": len(warnings) == 0,
            "incompatibility_warnings": warnings,
            "experiment_a": ea.model_dump(),
            "experiment_b": eb.model_dump(),
        }

    def global_search(self, query: str, limit: int = 30) -> Dict[str, Any]:
        q = query.strip().lower()
        if not q:
            return {"query": query, "results": []}
        hits: List[Dict[str, str]] = []
        for e in self.reader.list_all_experiments(limit=200):
            if q in e.experiment_id.lower() or (e.strategy_id and q in e.strategy_id.lower()):
                hits.append({"type": e.subsystem, "id": e.experiment_id, "label": f"{e.experiment_type} ({e.strategy_id or '-'})"})
        mkt = self.reader.get_market_overview(limit_bars=5)
        for c in mkt.constituents:
            if q in c["symbol"].lower() or q in c["company_name"].lower():
                hits.append({"type": "STOCK", "id": c["symbol"], "label": c["company_name"]})
        for r in self.reader.list_reports():
            if q in r.filename.lower() or q in r.subsystem.lower():
                hits.append({"type": "REPORT", "id": r.report_id, "label": r.relative_path})
        return {"query": query, "count": len(hits[:limit]), "results": hits[:limit]}

