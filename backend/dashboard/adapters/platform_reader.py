"""
Strictly Read-Only Platform Data Reader for PS-12 (Reuses PS-02 through PS-11).
Zero order placement, zero balance edits, zero strategy promotion, zero duplicated math.
Enforces strict path-traversal jail on all report reads.
"""

import csv
from datetime import datetime, timezone
import json
from pathlib import Path
from typing import Any, Dict, List, Optional

from backend.config.settings import settings
from backend.data_engine.data_service import MarketDataService
from backend.database.connection import get_db_session
from backend.database.models import (
    AdaptiveAllocationRobustnessRecord,
    BacktestRunRecord,
    BacktestSnapshotRecord,
    BacktestTradeRecord,
    DataQualityLog,
    DisclosureBackfillJobRecord,
    EventAwareStrategyExperimentRecord,
    EventClassificationRecord,
    EventImpactRecord,
    EventStudyExperimentRecord,
    ExecutionCapacityAnalysisRecord,
    ExecutionCostAnalysisRecord,
    ExecutionLiquiditySnapshotRecord,
    ExecutionPolicyRecord,
    ExecutionQualityAuditRecord,
    ExecutionResearchExperimentRecord,
    FinancialEventRecord,
    IndexMembership,
    MarketImpactEstimateRecord,
    NewsArticleRecord,
    NewsSourceRecord,
    PaperReconciliationRecord,
    PaperRiskDecisionRecord,
    PaperSignalRecord,
    PortfolioAllocationAuditRecord,
    PortfolioAllocationRecord,
    PortfolioConstructionRunRecord,
    PortfolioMetricRecord,
    PortfolioResearchExperimentRecord,
    PortfolioRiskSnapshotRecord,
    PortfolioSnapshotRecord,
    ResearchExperimentRecord,
    RobustnessResultRecord,
    SentimentAnalysisRecord,
    StatisticalValidationRecord,
    Stock,
    StrategyAllocationExperimentRecord,
    StrategyCapitalBudgetRecord,
    StrategyCorrelationSnapshotRecord,
    StrategyEligibilityRecord,
    StrategyIntelligenceExperimentRecord,
    StrategyPerformanceSnapshotRecord,
    StrategyPromotionRecord,
    StrategyRankingRecord,
    StrategyResearchVersionRecord,
    TradeAnalyticsRecord,
    TradeJournalRecord,
    WalkForwardFoldRecord,
)
from backend.dashboard.exceptions import UnsafePathError
from backend.dashboard.schemas import ExperimentSummaryItem, MarketDashboardData, ReportIndexItem
from backend.indicators.trend import calculate_sma
from backend.paper_trading.storage.paper_trading_storage import PaperTradingStorage
from backend.utils.helpers import clean_numeric
from backend.watchlist.market_regime import MarketRegimeDetector


class PlatformReadOnlyReader:
    """Consolidated read-only adapter across PS-02..PS-11 SQLite & file stores."""

    ALLOWED_REPORT_EXTS = {".md", ".json", ".csv"}

    def __init__(
        self,
        market_data_service: Optional[MarketDataService] = None,
        paper_storage: Optional[PaperTradingStorage] = None,
    ):
        self.mds = market_data_service or MarketDataService(active_universe="NIFTY_50")
        self.paper_storage = paper_storage or PaperTradingStorage()
        self.regime_detector = MarketRegimeDetector()
        self.reports_root = (settings.base_dir / "reports").resolve()

    # ------------------------------------------------------------------
    # PS-02 Market Overview, Watchlist & Scanner
    # ------------------------------------------------------------------
    def get_market_overview(self, limit_bars: int = 180) -> MarketDashboardData:
        bench = self.mds.get_benchmark_data()
        latest_dt = None
        latest_close = None
        chg_pct = None
        regime_name = "UNKNOWN"
        reg_strength = 0.0
        reg_expl = "Benchmark data unavailable."
        index_series: List[Dict[str, Any]] = []

        if bench is not None and not bench.empty and "date" in bench.columns:
            df = bench.sort_values("date").copy()
            assess = self.regime_detector.detect_regime(df)
            regime_name = assess.regime.value
            reg_strength = float(assess.evidence.evidence_strength)
            reg_expl = assess.evidence.explanation
            closes = df["close"].astype(float)
            sma20 = calculate_sma(closes, 20)
            sma50 = calculate_sma(closes, 50)
            df["sma20"] = sma20
            df["sma50"] = sma50
            df["cummax"] = closes.cummax()
            df["dd_pct"] = ((df["cummax"] - closes) / df["cummax"]) * 100.0

            sub = df.tail(limit_bars)
            latest_dt = str(sub["date"].iloc[-1])[:10]
            latest_close = round(float(sub["close"].iloc[-1]), 2)
            if len(sub) >= 2:
                prev = float(sub["close"].iloc[-2])
                if prev > 0:
                    chg_pct = round(((latest_close - prev) / prev) * 100.0, 2)
            for _, row in sub.iterrows():
                index_series.append(
                    {
                        "date": str(row["date"])[:10],
                        "close": round(float(row["close"]), 2),
                        "volume": float(row["volume"]) if clean_numeric(row.get("volume")) is not None else None,
                        "sma20": round(float(row["sma20"]), 2) if clean_numeric(row.get("sma20")) is not None else None,
                        "sma50": round(float(row["sma50"]), 2) if clean_numeric(row.get("sma50")) is not None else None,
                        "drawdown_pct": round(float(row["dd_pct"]), 2) if clean_numeric(row.get("dd_pct")) is not None else 0.0,
                    }
                )

        constituents: List[Dict[str, Any]] = []
        missing_syms: List[str] = []
        sector_counts: Dict[str, int] = {}
        dq_summary: Dict[str, int] = {}
        with get_db_session() as db:
            mem_syms = {
                m.symbol
                for m in db.query(IndexMembership)
                .filter(IndexMembership.index_name == "NIFTY 50", IndexMembership.is_active == True)  # noqa: E712
                .all()
            }
            stocks = db.query(Stock).order_by(Stock.symbol.asc()).all()
            for s in stocks:
                if mem_syms and s.symbol not in mem_syms:
                    continue
                sec = s.sector if (s.sector and str(s.sector).strip()) else "UNKNOWN_MISSING"
                sector_counts[sec] = sector_counts.get(sec, 0) + 1
                has_price = (settings.prices_dir / f"{s.symbol}.parquet").exists()
                has_ind = (settings.indicators_dir / f"{s.symbol}.parquet").exists()
                if (not s.is_active) or (not has_price):
                    missing_syms.append(s.symbol)
                constituents.append(
                    {
                        "symbol": s.symbol,
                        "nse_symbol": s.nse_symbol,
                        "company_name": s.company_name,
                        "sector": s.sector,
                        "industry": s.industry,
                        "sector_is_missing": sec == "UNKNOWN_MISSING",
                        "is_active": bool(s.is_active),
                        "has_price_data": has_price,
                        "has_indicator_data": has_ind,
                    }
                )
            for q in db.query(DataQualityLog).all():
                dq_summary[q.status] = dq_summary.get(q.status, 0) + 1

        avail_cnt = sum(1 for c in constituents if c["is_active"] and c["has_price_data"])
        return MarketDashboardData(
            latest_date=latest_dt,
            latest_close=latest_close,
            change_1d_pct=chg_pct,
            current_regime=regime_name,
            regime_strength=reg_strength,
            regime_explanation=reg_expl,
            expected_constituents=50,
            available_constituents=avail_cnt,
            missing_or_inactive_symbols=missing_syms,
            quality_logs_summary=dq_summary,
            index_series=index_series,
            sector_coverage=sector_counts,
            constituents=constituents,
        )

    def get_watchlist_and_scanner(self) -> Dict[str, Any]:
        wl_path = settings.watchlists_dir / "latest_NIFTY_50.json"
        sc_path = settings.scans_dir / "latest_NIFTY_50.json"
        wl_data: Dict[str, Any] = {}
        sc_data: Dict[str, Any] = {}
        if wl_path.exists():
            try:
                wl_data = json.loads(wl_path.read_text(encoding="utf-8"))
            except Exception:
                wl_data = {}
        if sc_path.exists():
            try:
                sc_data = json.loads(sc_path.read_text(encoding="utf-8"))
            except Exception:
                sc_data = {}
        return {
            "watchlist_available": bool(wl_data),
            "watchlist_id": wl_data.get("watchlist_id"),
            "trading_date": wl_data.get("trading_date"),
            "market_regime": wl_data.get("market_regime"),
            "selected_candidates": (wl_data.get("candidates") or wl_data.get("selected_candidates") or [])[:50],
            "rejected_count": len(wl_data.get("rejected_candidates") or []),
            "scanner_available": bool(sc_data),
            "scan_id": sc_data.get("scan_id"),
            "scan_date": sc_data.get("scan_date"),
            "rankings": (sc_data.get("rankings") or sc_data.get("candidates") or [])[:50],
        }

    # ------------------------------------------------------------------
    # PS-02 Backtesting
    # ------------------------------------------------------------------
    def list_backtests(self, strategy: Optional[str] = None, limit: int = 50, offset: int = 0) -> Dict[str, Any]:
        with get_db_session() as db:
            rows = db.query(BacktestRunRecord).order_by(BacktestRunRecord.id.desc()).all()
            items: List[Dict[str, Any]] = []
            for r in rows:
                cfg = json.loads(r.config_json) if r.config_json else {}
                en_strats = (cfg.get("strategy_config") or {}).get("enabled_strategies") or []
                strat_label = en_strats[0] if len(en_strats) == 1 else ("combined" if len(en_strats) > 1 else "UNKNOWN")
                if strategy and strategy.lower() not in strat_label.lower() and strategy.lower() not in (r.backtest_name or "").lower():
                    continue
                items.append(
                    {
                        "backtest_id": r.backtest_id,
                        "backtest_name": r.backtest_name,
                        "strategy": strat_label,
                        "universe": r.universe,
                        "start_date": r.start_date,
                        "end_date": r.end_date,
                        "initial_capital": r.initial_capital,
                        "final_equity": r.final_equity,
                        "total_return_pct": r.total_return_pct,
                        "cagr_pct": r.cagr_pct,
                        "sharpe_ratio": r.sharpe_ratio,
                        "max_drawdown_pct": r.maximum_drawdown_pct,
                        "total_trades": r.total_trades,
                        "win_rate_pct": r.win_rate_pct,
                        "profit_factor": r.profit_factor,
                        "status": r.status,
                        "created_at": r.created_at,
                    }
                )
            total = len(items)
            return {"total": total, "items": items[offset : offset + limit]}

    def get_backtest_detail(self, backtest_id: str) -> Optional[Dict[str, Any]]:
        with get_db_session() as db:
            run = db.query(BacktestRunRecord).filter_by(backtest_id=backtest_id).first()
            if not run:
                return None
            snaps = (
                db.query(BacktestSnapshotRecord)
                .filter_by(backtest_id=backtest_id)
                .order_by(BacktestSnapshotRecord.timestamp.asc())
                .all()
            )
            trades = (
                db.query(BacktestTradeRecord)
                .filter_by(backtest_id=backtest_id)
                .order_by(BacktestTradeRecord.id.asc())
                .limit(200)
                .all()
            )
            summary = json.loads(run.metrics_json) if run.metrics_json else {}
            warnings = json.loads(run.warnings_json) if getattr(run, "warnings_json", None) else summary.get("warnings", [])
            cfg = json.loads(run.config_json) if run.config_json else {}
            eq_series = [
                {
                    "date": str(s.timestamp)[:10],
                    "equity": round(float(s.total_equity), 2),
                    "cash": round(float(s.cash), 2),
                    "drawdown_pct": round(float(s.drawdown_pct), 2),
                    "exposure_pct": round(float(s.portfolio_exposure_pct), 2),
                }
                for s in snaps
            ]
            trade_list = [
                {
                    "trade_id": t.trade_id,
                    "symbol": t.symbol,
                    "strategy_id": t.strategy_id,
                    "entry_date": t.entry_date,
                    "exit_date": t.exit_date,
                    "entry_price": t.entry_price,
                    "exit_price": t.exit_price,
                    "quantity": t.quantity,
                    "gross_pnl": t.gross_pnl,
                    "transaction_cost": t.transaction_cost,
                    "net_pnl": t.net_pnl,
                    "holding_period": t.holding_period,
                    "exit_reason": t.exit_reason,
                }
                for t in trades
            ]
            return {
                "backtest_id": run.backtest_id,
                "backtest_name": run.backtest_name,
                "universe": run.universe,
                "start_date": run.start_date,
                "end_date": run.end_date,
                "initial_capital": run.initial_capital,
                "final_equity": run.final_equity,
                "total_return_pct": run.total_return_pct,
                "cagr_pct": run.cagr_pct,
                "sharpe_ratio": run.sharpe_ratio,
                "max_drawdown_pct": run.maximum_drawdown_pct,
                "total_trades": run.total_trades,
                "status": run.status,
                "metrics": summary.get("metrics", summary),
                "benchmark_comparison": summary.get("benchmark_comparison", {}),
                "warnings": warnings,
                "limitations": summary.get("limitations", []) + ["Non-survivorship-free historical constituents; simulated EOD execution."],
                "cost_model": (cfg.get("transaction_cost_config") or {}).get("cost_model_name", "NSE_CASH_DELIVERY_2025_EST"),
                "equity_curve": eq_series,
                "trades": trade_list,
            }

    # ------------------------------------------------------------------
    # PS-07 Strategy Research
    # ------------------------------------------------------------------
    def get_strategy_research_overview(self) -> Dict[str, Any]:
        with get_db_session() as db:
            vers = db.query(StrategyResearchVersionRecord).all()
            exps = db.query(ResearchExperimentRecord).order_by(ResearchExperimentRecord.id.desc()).limit(50).all()
            stats = db.query(StatisticalValidationRecord).all()
            robs = db.query(RobustnessResultRecord).all()
            folds = db.query(WalkForwardFoldRecord).all()
            promos = db.query(StrategyPromotionRecord).all()

            return {
                "versions": [
                    {
                        "version_id": v.version_id,
                        "strategy_id": v.strategy_id,
                        "strategy_name": v.strategy_name,
                        "implementation_version": v.implementation_version,
                        "config_hash": v.config_hash,
                        "universe": v.universe,
                        "created_at": v.created_at,
                    }
                    for v in vers
                ],
                "experiments": [
                    {
                        "experiment_id": e.experiment_id,
                        "experiment_name": e.experiment_name,
                        "experiment_type": e.experiment_type,
                        "strategy_id": e.strategy_id,
                        "start_date": e.start_date,
                        "end_date": e.end_date,
                        "eligibility_status": e.eligibility_status,
                        "status": e.experiment_status,
                        "is_survivorship_bias_free": e.is_survivorship_bias_free,
                        "created_at": e.created_at,
                    }
                    for e in exps
                ],
                "statistical_validations": [json.loads(s.result_json) for s in stats],
                "robustness_results": [json.loads(r.result_json) for r in robs],
                "walk_forward_folds": [json.loads(f.fold_json) for f in folds],
                "promotions": [
                    {
                        "promotion_id": p.promotion_id,
                        "experiment_id": p.experiment_id,
                        "strategy_version_id": p.strategy_version_id,
                        "status": p.status,
                        "manual_review_approved": p.manual_review_approved,
                        "created_at": p.created_at,
                    }
                    for p in promos
                ],
            }

    # ------------------------------------------------------------------
    # PS-03 Paper Trading & PS-04 Feed (Read-Only)
    # ------------------------------------------------------------------
    def get_paper_trading_overview(self) -> Dict[str, Any]:
        accounts = self.paper_storage.list_accounts()
        acc_list = []
        for acc in accounts:
            orders = self.paper_storage.load_orders(acc.account_id)
            fills = self.paper_storage.load_fills(acc.account_id)
            positions = self.paper_storage.load_positions(acc.account_id)
            events = self.paper_storage.load_broker_events(acc.account_id)
            acc_list.append(
                {
                    "account_id": acc.account_id,
                    "account_name": acc.account_name,
                    "account_type": acc.account_type.value,
                    "account_status": acc.account_status.value,
                    "kill_switch_state": acc.kill_switch_state.value,
                    "initial_capital": acc.initial_capital,
                    "current_cash": acc.current_cash,
                    "available_cash": acc.available_cash,
                    "total_equity": acc.total_equity,
                    "realized_pnl": acc.realized_pnl,
                    "unrealized_pnl": acc.unrealized_pnl,
                    "orders_count": len(orders),
                    "fills_count": len(fills),
                    "positions_count": len(positions),
                    "orders": [o.model_dump(mode="json") if hasattr(o, "model_dump") else o for o in orders[:50]],
                    "fills": [f.model_dump(mode="json") if hasattr(f, "model_dump") else f for f in fills[:50]],
                    "positions": [p.model_dump(mode="json") if hasattr(p, "model_dump") else p for p in positions],
                    "recent_events": [e.model_dump(mode="json") if hasattr(e, "model_dump") else e for e in events[-15:]],
                }
            )
        with get_db_session() as db:
            recons = [
                json.loads(r.report_json) if getattr(r, "report_json", None) else {"id": r.reconciliation_id, "status": r.status}
                for r in db.query(PaperReconciliationRecord).order_by(PaperReconciliationRecord.id.desc()).limit(10).all()
            ]
            sig_cnt = db.query(PaperSignalRecord).count()
            rsk_cnt = db.query(PaperRiskDecisionRecord).count()
        return {
            "execution_mode_note": "SIGNAL_ONLY / RESEARCH_ONLY: Dashboard never places or cancels orders.",
            "accounts": acc_list,
            "paper_signals_count": sig_cnt,
            "paper_risk_decisions_count": rsk_cnt,
            "reconciliations": recons,
        }

    # ------------------------------------------------------------------
    # PS-05 Portfolio Monitoring & PS-09 Portfolio Construction (Separated)
    # ------------------------------------------------------------------
    def get_portfolio_overview(self) -> Dict[str, Any]:
        with get_db_session() as db:
            snaps = db.query(PortfolioSnapshotRecord).order_by(PortfolioSnapshotRecord.id.desc()).limit(10).all()
            pmets = db.query(PortfolioMetricRecord).order_by(PortfolioMetricRecord.id.desc()).limit(10).all()
            runs = db.query(PortfolioConstructionRunRecord).order_by(PortfolioConstructionRunRecord.id.desc()).limit(10).all()
            allocs = db.query(PortfolioAllocationRecord).order_by(PortfolioAllocationRecord.id.desc()).limit(30).all()
            r_snaps = db.query(PortfolioRiskSnapshotRecord).order_by(PortfolioRiskSnapshotRecord.id.desc()).limit(10).all()
            res_exps = db.query(PortfolioResearchExperimentRecord).order_by(PortfolioResearchExperimentRecord.id.desc()).limit(10).all()

            ps05_list = [
                json.loads(s.snapshot_json)
                if getattr(s, "snapshot_json", None)
                else {
                    "snapshot_id": s.snapshot_id,
                    "account_id": s.account_id,
                    "timestamp": s.snapshot_timestamp,
                    "total_equity": s.total_equity,
                    "cash": s.cash_balance,
                }
                for s in snaps
            ]
            ps09_runs = [
                {
                    "run_id": r.allocation_run_id,
                    "decision_date": r.decision_date,
                    "optimizer_type": r.optimizer_used,
                    "total_capital": r.total_capital_inr,
                    "allocated_capital": r.invested_capital_inr,
                    "cash_reserve": r.cash_reserve_inr,
                    "fallback_used": bool(r.fallback_used),
                    "created_at_utc": r.created_at_utc,
                    "payload": json.loads(r.plan_json) if getattr(r, "plan_json", None) else {},
                }
                for r in runs
            ]
            ps09_exps = [json.loads(e.result_json) for e in res_exps if e.result_json]
            ps09_risks = [json.loads(rk.risk_json) for rk in r_snaps if hasattr(rk, "risk_json") and rk.risk_json]

        return {
            "separation_notice": "PS-05 Paper Account Snapshots and PS-09 Research Allocations are strictly separated.",
            "ps05_paper_snapshots": ps05_list,
            "ps05_metrics_count": len(pmets),
            "ps09_allocation_runs": ps09_runs,
            "ps09_allocations_count": len(allocs),
            "ps09_risk_snapshots": ps09_risks,
            "ps09_research_experiments": ps09_exps,
        }

    # ------------------------------------------------------------------
    # PS-06 Trade Journal
    # ------------------------------------------------------------------
    def get_trade_journal_overview(self, strategy: Optional[str] = None, symbol: Optional[str] = None, limit: int = 100) -> Dict[str, Any]:
        with get_db_session() as db:
            q = db.query(TradeJournalRecord)
            if strategy:
                q = q.filter(TradeJournalRecord.strategy_id == strategy)
            if symbol:
                q = q.filter(TradeJournalRecord.symbol == symbol.upper())
            entries = q.order_by(TradeJournalRecord.id.desc()).limit(limit).all()
            analytics = db.query(TradeAnalyticsRecord).order_by(TradeAnalyticsRecord.id.desc()).limit(10).all()
            return {
                "journal_entries_count": len(entries),
                "entries": [
                    json.loads(e.journal_json)
                    if getattr(e, "journal_json", None)
                    else {
                        "trade_id": e.trade_id,
                        "symbol": e.symbol,
                        "strategy_id": e.strategy_id,
                        "realized_pnl": e.net_realized_pnl,
                    }
                    for e in entries
                ],
                "analytics_snapshots": [json.loads(a.analytics_json) if hasattr(a, "analytics_json") and a.analytics_json else {"analytics_id": a.analytics_id} for a in analytics],
                "note": "0 episodes expected while paper_nifty50_default remains in SIGNAL_ONLY mode." if not entries else "",
            }

    # ------------------------------------------------------------------
    # PS-10 Execution Research, Liquidity & TCA
    # ------------------------------------------------------------------
    def get_execution_research_overview(self) -> Dict[str, Any]:
        with get_db_session() as db:
            audits = [json.loads(r.audit_json) for r in db.query(ExecutionQualityAuditRecord).order_by(ExecutionQualityAuditRecord.id.desc()).limit(5).all()]
            costs = [json.loads(r.report_json) for r in db.query(ExecutionCostAnalysisRecord).order_by(ExecutionCostAnalysisRecord.id.desc()).limit(5).all()]
            liqs = [json.loads(r.liquidity_json) for r in db.query(ExecutionLiquiditySnapshotRecord).order_by(ExecutionLiquiditySnapshotRecord.id.desc()).limit(2).all()]
            pols = [json.loads(r.policy_json) for r in db.query(ExecutionPolicyRecord).all()]
            exps = [json.loads(r.result_json) for r in db.query(ExecutionResearchExperimentRecord).order_by(ExecutionResearchExperimentRecord.id.desc()).limit(10).all()]
            impts = [json.loads(r.impact_json) for r in db.query(MarketImpactEstimateRecord).order_by(MarketImpactEstimateRecord.id.desc()).limit(5).all()]
            caps = [json.loads(r.capacity_json) for r in db.query(ExecutionCapacityAnalysisRecord).order_by(ExecutionCapacityAnalysisRecord.id.desc()).limit(5).all()]

        # Strip huge item lists on costs/liqs where needed to keep payload fast
        if costs:
            costs[0].pop("shortfall_samples", None)
        return {
            "microstructure_limitations": {
                "eod_only": True,
                "l1_bid_ask_spread": "UNAVAILABLE",
                "l2_order_book": "UNAVAILABLE",
                "true_vwap_twap": "UNAVAILABLE_DISABLED",
                "exchange_wire_latency": "UNAVAILABLE",
            },
            "latest_quality_audit": audits[0] if audits else None,
            "latest_cost_analysis": costs[0] if costs else None,
            "latest_liquidity_snapshot": liqs[0] if liqs else None,
            "policies": pols,
            "experiments": exps,
            "market_impact": impts[0] if impts else None,
            "portfolio_capacity": caps[0] if caps else None,
        }

    # ------------------------------------------------------------------
    # PS-08 News Intelligence & PS-08A Event-Risk Research
    # ------------------------------------------------------------------
    def get_news_and_events_overview(self, symbol: Optional[str] = None, limit: int = 50) -> Dict[str, Any]:
        with get_db_session() as db:
            sources = [
                {
                    "source_id": s.source_id,
                    "source_name": s.provider_name,
                    "source_type": s.source_type,
                    "health_status": s.health_status,
                    "reliability_score": s.reliability_score,
                    "last_success_at": s.last_success_at,
                }
                for s in db.query(NewsSourceRecord).all()
            ]
            aq = db.query(NewsArticleRecord)
            if symbol:
                aq = aq.filter(NewsArticleRecord.primary_symbol_hint.like(f"%{symbol.upper()}%"))
            articles = [
                {
                    "article_id": a.article_id,
                    "source_id": a.source_id,
                    "symbol": a.primary_symbol_hint,
                    "headline": a.headline,
                    "published_at_utc": a.published_at_utc,
                    "available_at_utc": a.available_at_utc,
                    "ingested_at_utc": a.ingested_at_utc,
                    "timestamp_quality": a.timestamp_quality,
                    "processing_status": a.processing_status,
                }
                for a in aq.order_by(NewsArticleRecord.id.desc()).limit(limit).all()
            ]
            ev_q = db.query(FinancialEventRecord)
            if symbol:
                ev_q = ev_q.filter(FinancialEventRecord.primary_symbol.like(f"%{symbol.upper()}%"))
            events = ev_q.order_by(FinancialEventRecord.id.desc()).limit(limit).all()
            ev_ids = [e.event_id for e in events]
            cls_map = {c.event_id: c.primary_event_type for c in db.query(EventClassificationRecord).filter(EventClassificationRecord.event_id.in_(ev_ids)).all()} if ev_ids else {}
            sent_map = {s.event_id: s.sentiment_label for s in db.query(SentimentAnalysisRecord).filter(SentimentAnalysisRecord.event_id.in_(ev_ids)).all()} if ev_ids else {}

            event_list = []
            for e in events:
                ej = json.loads(e.event_json) if getattr(e, "event_json", None) else {}
                event_list.append(
                    {
                        "event_id": e.event_id,
                        "symbol": e.primary_symbol,
                        "title": ej.get("headline") or ej.get("title") or e.event_subtype or e.event_type,
                        "category": cls_map.get(e.event_id, e.event_type or "UNKNOWN"),
                        "sentiment": sent_map.get(e.event_id, e.sentiment_label or "NEUTRAL"),
                        "available_at_utc": e.available_at_utc,
                        "importance_level": e.importance_level,
                    }
                )
            bf_jobs = [json.loads(b.job_json) for b in db.query(DisclosureBackfillJobRecord).order_by(DisclosureBackfillJobRecord.id.desc()).limit(5).all()]
            studies = [json.loads(s.study_json) for s in db.query(EventImpactRecord).order_by(EventImpactRecord.id.desc()).limit(10).all() if hasattr(s, "study_json") and s.study_json]
            study_exps = [json.loads(e.result_json) for e in db.query(EventStudyExperimentRecord).order_by(EventStudyExperimentRecord.id.desc()).limit(5).all() if hasattr(e, "result_json") and e.result_json]
            ea_exps = [json.loads(x.result_json) for x in db.query(EventAwareStrategyExperimentRecord).order_by(EventAwareStrategyExperimentRecord.id.desc()).limit(10).all()]

        return {
            "sources": sources,
            "articles": articles,
            "events": event_list,
            "backfill_jobs": bf_jobs,
            "event_study_experiments": study_exps,
            "event_impact_studies": studies,
            "event_aware_experiments": ea_exps,
        }

    # ------------------------------------------------------------------
    # PS-11 Strategy Intelligence
    # ------------------------------------------------------------------
    def get_strategy_intelligence_overview(self) -> Dict[str, Any]:
        with get_db_session() as db:
            m_row = (
                db.query(StrategyIntelligenceExperimentRecord)
                .filter_by(experiment_type="FULL_STRATEGY_INTELLIGENCE")
                .order_by(StrategyIntelligenceExperimentRecord.id.desc())
                .first()
            )
            if m_row:
                return json.loads(m_row.result_json)
            rnk = db.query(StrategyRankingRecord).order_by(StrategyRankingRecord.id.desc()).first()
            cor = db.query(StrategyCorrelationSnapshotRecord).order_by(StrategyCorrelationSnapshotRecord.id.desc()).first()
            cmp_r = db.query(StrategyAllocationExperimentRecord).order_by(StrategyAllocationExperimentRecord.id.desc()).first()
            rob = db.query(AdaptiveAllocationRobustnessRecord).order_by(AdaptiveAllocationRobustnessRecord.id.desc()).first()
            bud = db.query(StrategyCapitalBudgetRecord).order_by(StrategyCapitalBudgetRecord.id.desc()).first()
            return {
                "experiment_id": None,
                "overall_conclusion": "INSUFFICIENT_EVIDENCE",
                "ranking_report": json.loads(rnk.ranking_json) if rnk else None,
                "correlation_report": json.loads(cor.correlation_json) if cor else None,
                "allocation_comparison": json.loads(cmp_r.experiment_json) if cmp_r else None,
                "robustness_report": json.loads(rob.robustness_json) if rob else None,
                "capital_budget_report": json.loads(bud.budget_json) if bud else None,
            }

    # ------------------------------------------------------------------
    # Unified Experiment Explorer & Compatibility Check (Phase 13)
    # ------------------------------------------------------------------
    def list_all_experiments(self, subsystem: Optional[str] = None, limit: int = 100) -> List[ExperimentSummaryItem]:
        def _s(v: Any) -> Optional[str]:
            return v.isoformat() if hasattr(v, "isoformat") else (str(v) if v is not None else None)

        out: List[ExperimentSummaryItem] = []
        with get_db_session() as db:
            if not subsystem or subsystem == "PS02_BACKTEST":
                for b in db.query(BacktestRunRecord).order_by(BacktestRunRecord.id.desc()).limit(limit).all():
                    out.append(
                        ExperimentSummaryItem(
                            experiment_id=b.backtest_id,
                            subsystem="PS02_BACKTEST",
                            experiment_type="BACKTEST",
                            start_date=_s(b.start_date),
                            end_date=_s(b.end_date),
                            status=b.status,
                            conclusion=f"Ret={b.total_return_pct}% | Sharpe={b.sharpe_ratio}",
                            created_at_utc=_s(b.created_at),
                            metadata={"universe": b.universe, "capital": b.initial_capital, "trades": b.total_trades},
                        )
                    )
            if not subsystem or subsystem == "PS07_STRATEGY_RESEARCH":
                for e in db.query(ResearchExperimentRecord).order_by(ResearchExperimentRecord.id.desc()).limit(limit).all():
                    out.append(
                        ExperimentSummaryItem(
                            experiment_id=e.experiment_id,
                            subsystem="PS07_STRATEGY_RESEARCH",
                            experiment_type=e.experiment_type,
                            strategy_id=e.strategy_id,
                            start_date=_s(e.start_date),
                            end_date=_s(e.end_date),
                            config_hash=e.experiment_config_hash,
                            status=e.experiment_status,
                            conclusion=e.eligibility_status,
                            created_at_utc=_s(e.created_at),
                            metadata={"universe": e.universe_id, "benchmark": e.benchmark_id},
                        )
                    )
            if not subsystem or subsystem == "PS08A_EVENT_RISK":
                for e in db.query(EventAwareStrategyExperimentRecord).order_by(EventAwareStrategyExperimentRecord.id.desc()).limit(limit).all():
                    out.append(
                        ExperimentSummaryItem(
                            experiment_id=e.experiment_id,
                            subsystem="PS08A_EVENT_RISK",
                            experiment_type="EVENT_AWARE_STRATEGY",
                            strategy_id=e.strategy_id,
                            start_date=_s(e.start_date),
                            end_date=_s(e.end_date),
                            config_hash=e.config_hash,
                            status="COMPLETED",
                            conclusion=e.policy_id,
                            created_at_utc=_s(e.created_at_utc),
                        )
                    )
            if not subsystem or subsystem == "PS09_PORTFOLIO":
                for e in db.query(PortfolioResearchExperimentRecord).order_by(PortfolioResearchExperimentRecord.id.desc()).limit(limit).all():
                    out.append(
                        ExperimentSummaryItem(
                            experiment_id=e.experiment_id,
                            subsystem="PS09_PORTFOLIO",
                            experiment_type=e.experiment_type,
                            start_date=_s(e.start_date),
                            end_date=_s(e.end_date),
                            config_hash=e.config_hash,
                            status="COMPLETED",
                            created_at_utc=_s(e.created_at_utc),
                        )
                    )
            if not subsystem or subsystem == "PS10_EXECUTION":
                for e in db.query(ExecutionResearchExperimentRecord).order_by(ExecutionResearchExperimentRecord.id.desc()).limit(limit).all():
                    out.append(
                        ExperimentSummaryItem(
                            experiment_id=e.experiment_id,
                            subsystem="PS10_EXECUTION",
                            experiment_type=e.experiment_type,
                            strategy_id=e.strategy_id,
                            start_date=_s(e.start_date),
                            end_date=_s(e.end_date),
                            config_hash=e.config_hash,
                            status="COMPLETED",
                            created_at_utc=_s(e.created_at_utc),
                        )
                    )
            if not subsystem or subsystem == "PS11_INTELLIGENCE":
                for e in db.query(StrategyIntelligenceExperimentRecord).order_by(StrategyIntelligenceExperimentRecord.id.desc()).limit(limit).all():
                    out.append(
                        ExperimentSummaryItem(
                            experiment_id=e.experiment_id,
                            subsystem="PS11_INTELLIGENCE",
                            experiment_type=e.experiment_type,
                            start_date=_s(e.start_date),
                            end_date=_s(e.end_date),
                            config_hash=e.config_hash,
                            status="COMPLETED",
                            conclusion=e.conclusion,
                            created_at_utc=_s(e.created_at_utc),
                        )
                    )
        return out[:limit]

    # ------------------------------------------------------------------
    # Report Explorer & Safe Path Jailed Reader (Phase 17)
    # ------------------------------------------------------------------
    def list_reports(self, subsystem: Optional[str] = None, fmt: Optional[str] = None) -> List[ReportIndexItem]:
        if not self.reports_root.exists():
            return []
        items: List[ReportIndexItem] = []
        for p in sorted(self.reports_root.rglob("*")):
            if not p.is_file() or p.suffix.lower() not in self.ALLOWED_REPORT_EXTS:
                continue
            rel = p.relative_to(self.reports_root)
            parts = rel.parts
            if any(part.startswith(".") for part in parts):
                continue
            sub = parts[0] if len(parts) > 1 else "root"
            if subsystem and subsystem.lower() not in sub.lower():
                continue
            f_ext = p.suffix.lower().lstrip(".")
            if fmt and fmt.lower() != f_ext:
                continue
            st = p.stat()
            items.append(
                ReportIndexItem(
                    report_id=rel.as_posix().replace("/", "__"),
                    filename=p.name,
                    relative_path=rel.as_posix(),
                    subsystem=sub,
                    format=f_ext,
                    size_bytes=st.st_size,
                    modified_at_utc=datetime.fromtimestamp(st.st_mtime, tz=timezone.utc).isoformat(),
                )
            )
        items.sort(key=lambda x: x.modified_at_utc, reverse=True)
        return items

    def read_report_safe(self, report_id: str, csv_page: int = 1, csv_page_size: int = 50) -> Dict[str, Any]:
        # Reconstruct path safely & prevent any traversal/secret read
        if not report_id or ".." in report_id or "\x00" in report_id or report_id.startswith(("/", "\\")):
            raise UnsafePathError("Invalid report identifier: path traversal blocked.")
        candidate_rel = report_id.replace("__", "/")
        if candidate_rel.startswith(".") or "/." in candidate_rel:
            raise UnsafePathError("Access to hidden files is forbidden.")
        target = (self.reports_root / candidate_rel).resolve()
        if not target.is_relative_to(self.reports_root):
            raise UnsafePathError("Path escapes authorized reports directory.")
        if target.suffix.lower() not in self.ALLOWED_REPORT_EXTS or not target.exists() or not target.is_file():
            raise FileNotFoundError(f"Report '{report_id}' not found.")

        fmt = target.suffix.lower().lstrip(".")
        if fmt == "csv":
            rows: List[Dict[str, Any]] = []
            headers: List[str] = []
            with target.open("r", encoding="utf-8", errors="replace", newline="") as fh:
                reader = csv.DictReader(fh)
                headers = list(reader.fieldnames or [])
                start_idx = max(0, (csv_page - 1) * csv_page_size)
                for idx, row in enumerate(reader):
                    if start_idx <= idx < start_idx + csv_page_size:
                        rows.append(dict(row))
                    elif idx >= start_idx + csv_page_size:
                        break
            return {"report_id": report_id, "filename": target.name, "format": "csv", "headers": headers, "rows": rows, "page": csv_page, "page_size": csv_page_size}
        elif fmt == "json":
            raw = target.read_text(encoding="utf-8", errors="replace")
            return {"report_id": report_id, "filename": target.name, "format": "json", "content": json.loads(raw)}
        else:
            raw = target.read_text(encoding="utf-8", errors="replace")
            return {"report_id": report_id, "filename": target.name, "format": "md", "content": raw}
