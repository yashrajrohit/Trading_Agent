"""
Unified Facade Service for PS-09 Portfolio Construction & Capital Allocation Engine.
Coordinates Candidate Aggregation, Ranking, Covariance/Correlation Analysis, Optimization,
Whole-Share Capital Allocation, Simulation-Only Rebalancing, Research/Walk-Forward/Robustness,
Persistence, Reporting, and strictly Read-Only Paper Portfolio Inspection.
"""

from typing import Dict, List, Optional, Tuple
import pandas as pd

from backend.data_engine.data_service import MarketDataService
from backend.indicators.indicator_service import IndicatorService
from backend.paper_trading.storage.paper_trading_storage import PaperTradingStorage
from backend.portfolio_construction.allocation.capital_allocator import CapitalAllocator
from backend.portfolio_construction.candidates.candidate_adapter import CandidateAdapter
from backend.portfolio_construction.candidates.candidate_aggregator import CandidateAggregator
from backend.portfolio_construction.config import PortfolioConstructionConfig
from backend.portfolio_construction.enums import (
    CandidateEligibilityStatus,
    CovarianceMethod,
    OptimizerType,
    RebalanceMode,
)
from backend.portfolio_construction.optimization.optimizer_registry import OptimizerRegistry
from backend.portfolio_construction.persistence.repository import PortfolioConstructionRepository
from backend.portfolio_construction.ranking.signal_ranker import SignalRanker
from backend.portfolio_construction.rebalancing.rebalance_engine import PortfolioRebalanceEngine
from backend.portfolio_construction.reporting.report_generator import PortfolioConstructionReportGenerator
from backend.portfolio_construction.research.portfolio_research_service import PortfolioResearchService
from backend.portfolio_construction.risk.correlation import CorrelationAnalyzer
from backend.portfolio_construction.risk.covariance import PortfolioRiskEstimator
from backend.portfolio_construction.schemas import (
    CandidateAggregationReport,
    CapitalAllocationPlan,
    CorrelationAnalysisReport,
    CovarianceMatrixResult,
    OptimizerResult,
    PortfolioCandidate,
    PortfolioResearchComparison,
    PortfolioRobustnessResult,
    PortfolioWalkForwardResult,
    RankedCandidate,
    RebalanceResult,
)
from backend.risk.risk_service import RiskService
from backend.strategy.strategy_service import StrategyService
from backend.watchlist.watchlist_builder import WatchlistBuilder


class PortfolioConstructionService:
    """Master facade for PS-09 Portfolio Construction & Capital Allocation."""

    def __init__(
        self,
        config: Optional[PortfolioConstructionConfig] = None,
        market_data_service: Optional[MarketDataService] = None,
        indicator_service: Optional[IndicatorService] = None,
        risk_service: Optional[RiskService] = None,
        repository: Optional[PortfolioConstructionRepository] = None,
        report_generator: Optional[PortfolioConstructionReportGenerator] = None,
        paper_storage: Optional[PaperTradingStorage] = None,
    ):
        self.config = config or PortfolioConstructionConfig()
        self.mds = market_data_service or MarketDataService(active_universe=self.config.universe)
        self.ind = indicator_service or IndicatorService(market_service=self.mds)
        self.risk_service = risk_service
        self.repository = repository or PortfolioConstructionRepository()
        self.reporter = report_generator or PortfolioConstructionReportGenerator()
        self.paper_storage = paper_storage or PaperTradingStorage()

        self.adapter = CandidateAdapter(market_data_service=self.mds)
        self.aggregator = CandidateAggregator(
            config=self.config, market_data_service=self.mds, risk_service=self.risk_service
        )
        self.ranker = SignalRanker(config=self.config)
        self.risk_estimator = PortfolioRiskEstimator(config=self.config, market_data_service=self.mds)
        self.corr_analyzer = CorrelationAnalyzer(config=self.config)
        self.optimizer_registry = OptimizerRegistry(config=self.config)
        self.allocator = CapitalAllocator(config=self.config, risk_service=self.risk_service)
        self.rebalance_engine = PortfolioRebalanceEngine(config=self.config)
        self.research_service = PortfolioResearchService(config=self.config, market_data_service=self.mds)

    def _resolve_decision_date(self, decision_date: Optional[str] = None) -> str:
        if decision_date:
            return decision_date
        bench = self.mds.get_benchmark_data()
        if bench is not None and not bench.empty and "date" in bench.columns:
            return str(bench["date"].astype(str).max())[:10]
        from backend.utils.helpers import get_current_ist_time
        return get_current_ist_time().strftime("%Y-%m-%d")

    def gather_platform_candidates(self, decision_date: Optional[str] = None) -> Tuple[str, List[PortfolioCandidate]]:
        """
        Gather point-in-time opportunities from StrategyService / WatchlistBuilder / MarketData
        strictly `<= decision_date`, never invoking network APIs or mutating existing DB tables.
        """
        dec_dt = self._resolve_decision_date(decision_date)
        raw: List[PortfolioCandidate] = []
        try:
            wb = WatchlistBuilder(market_data_service=self.mds, indicator_service=self.ind)
            wl = wb.generate_watchlist(trading_date=dec_dt, save=False)
            if wl and wl.candidates:
                strat = StrategyService(market_data_service=self.mds, indicator_service=self.ind)
                ctx = strat.build_market_context(wl, cutoff_date_str=dec_dt)
                batch = strat.run_for_watchlist(wl, ctx)
                for tp in batch.valid_trade_plans:
                    raw.append(self.adapter.from_trade_plan(tp))
                if not raw:
                    # Use watchlist candidates cleanly if no specific trade plan fired on this exact cutoff
                    raw.extend(self.adapter.from_watchlist_result(wl))
        except Exception:
            raw = []

        if not raw:
            # Clean point-in-time historical fallback from stored NIFTY 50 prices strictly <= dec_dt
            syms = sorted(self.mds.get_active_symbols())
            pmap = self.mds.get_multiple_historical_prices(syms) if syms else {}
            raw = PortfolioResearchService._build_point_in_time_candidates(syms, dec_dt, pmap, self.adapter)
        return dec_dt, raw

    def aggregate_candidates(
        self,
        raw_candidates: Optional[List[PortfolioCandidate]] = None,
        decision_date: Optional[str] = None,
        price_map: Optional[Dict[str, pd.DataFrame]] = None,
        export: bool = True,
    ) -> CandidateAggregationReport:
        dec_dt = self._resolve_decision_date(decision_date)
        if raw_candidates is None:
            dec_dt, raw_candidates = self.gather_platform_candidates(dec_dt)
        rep = self.aggregator.aggregate(raw_candidates, decision_date=dec_dt, price_map=price_map)
        if export:
            ranked = self.ranker.rank_candidates(rep.candidates)
            self.reporter.export_candidate_report(rep, ranked=ranked)
        return rep

    def rank_candidates(
        self,
        decision_date: Optional[str] = None,
        raw_candidates: Optional[List[PortfolioCandidate]] = None,
        export: bool = True,
    ) -> Tuple[CandidateAggregationReport, List[RankedCandidate]]:
        agg_rep = self.aggregate_candidates(raw_candidates=raw_candidates, decision_date=decision_date, export=False)
        ranked = self.ranker.rank_candidates(agg_rep.candidates)
        if export:
            self.reporter.export_candidate_report(agg_rep, ranked=ranked)
        return agg_rep, ranked

    def analyze_correlations(
        self,
        decision_date: Optional[str] = None,
        symbols: Optional[List[str]] = None,
        covariance_method: Optional[CovarianceMethod] = None,
        price_map: Optional[Dict[str, pd.DataFrame]] = None,
        export: bool = True,
    ) -> Tuple[CovarianceMatrixResult, CorrelationAnalysisReport]:
        dec_dt = self._resolve_decision_date(decision_date)
        cands: List[PortfolioCandidate] = []
        if not symbols:
            _, ranked = self.rank_candidates(decision_date=dec_dt, export=False)
            cands = [r.candidate for r in ranked[: max(self.config.constraints.max_holdings, 15)]]
            symbols = [c.symbol for c in cands]
        cov = self.risk_estimator.estimate_covariance(
            symbols, estimation_date=dec_dt, covariance_method=covariance_method, price_map=price_map
        )
        corr = self.corr_analyzer.analyze(cov, candidates=cands or None)
        if export:
            self.reporter.export_correlation_report(corr)
        return cov, corr

    def run_allocation(
        self,
        optimizer_type: Optional[OptimizerType] = None,
        decision_date: Optional[str] = None,
        raw_candidates: Optional[List[PortfolioCandidate]] = None,
        price_map: Optional[Dict[str, pd.DataFrame]] = None,
        available_capital: Optional[float] = None,
        current_holdings: Optional[Dict[str, int]] = None,
        persist: bool = True,
        export: bool = True,
    ) -> Tuple[CapitalAllocationPlan, OptimizerResult, CandidateAggregationReport, List[RankedCandidate], CovarianceMatrixResult]:
        opt_t = optimizer_type or self.config.optimizer.default_optimizer
        agg_rep = self.aggregate_candidates(raw_candidates=raw_candidates, decision_date=decision_date, price_map=price_map, export=False)
        ranked = self.ranker.rank_candidates(agg_rep.candidates)
        top_cands = [r.candidate for r in ranked[: max(self.config.constraints.max_holdings, 15)]]
        if not top_cands:
            top_cands = [c for c in agg_rep.candidates if c.eligibility_status != CandidateEligibilityStatus.REJECTED]

        cov_res = self.risk_estimator.estimate_covariance(
            [c.symbol for c in top_cands], estimation_date=agg_rep.decision_date, price_map=price_map
        )
        mu_map = None
        if opt_t == OptimizerType.MEAN_VARIANCE:
            pm = price_map or self.mds.get_multiple_historical_prices([c.symbol for c in top_cands])
            mu_map = PortfolioResearchService._trailing_expected_returns(
                [c.symbol for c in top_cands], agg_rep.decision_date, pm, self.config.risk_estimation.lookback_sessions
            )

        opt_res = self.optimizer_registry.run_optimizer(opt_t, top_cands, cov_res=cov_res, expected_returns=mu_map)
        plan = self.allocator.allocate(
            opt_res,
            top_cands,
            decision_date=agg_rep.decision_date,
            available_capital=available_capital,
            current_holdings=current_holdings,
            cov_res=cov_res,
        )
        if persist:
            self.repository.save_allocation_run(plan, opt_res, agg_rep.candidates, ranked=ranked, cov_res=cov_res)
        if export:
            self.reporter.export_candidate_report(agg_rep, ranked=ranked)
            corr = self.corr_analyzer.analyze(cov_res, candidates=top_cands)
            self.reporter.export_correlation_report(corr)
            self.reporter.export_allocation_and_risk_reports(plan)
        return plan, opt_res, agg_rep, ranked, cov_res

    def simulate_rebalance(
        self,
        optimizer_type: Optional[OptimizerType] = None,
        decision_date: Optional[str] = None,
        current_holdings: Optional[Dict[str, int]] = None,
        current_cash_inr: Optional[float] = None,
        rebalance_mode: Optional[RebalanceMode] = None,
        persist: bool = True,
        export: bool = True,
    ) -> RebalanceResult:
        opt_t = optimizer_type or self.config.optimizer.default_optimizer
        plan, opt_res, agg_rep, _, _ = self.run_allocation(
            optimizer_type=opt_t, decision_date=decision_date, persist=False, export=False
        )
        eligible = [c for c in agg_rep.candidates if c.eligibility_status != CandidateEligibilityStatus.REJECTED]
        px_map = {c.symbol.upper(): float(c.entry_price) for c in eligible if c.entry_price and c.entry_price > 0}
        # Fill price for any existing holding not in eligible set
        holdings = {k.upper(): int(v) for k, v in (current_holdings or {}).items()}
        for sym in holdings:
            if sym not in px_map:
                df = self.mds.get_historical_prices(sym)
                if df is not None and not df.empty:
                    sub = df[df["date"].astype(str).str[:10] <= agg_rep.decision_date].sort_values("date")
                    if not sub.empty:
                        px_map[sym] = float(sub["close"].iloc[-1])

        cash = float(current_cash_inr if current_cash_inr is not None else self.config.initial_capital)
        reb = self.rebalance_engine.plan_rebalance(
            opt_res,
            eligible,
            holdings,
            px_map,
            cash,
            decision_date=agg_rep.decision_date,
            rebalance_mode=rebalance_mode,
        )
        if persist:
            self.repository.save_rebalance(reb)
        if export:
            self.reporter.export_rebalance_report(reb)
        return reb

    def run_research_comparison(
        self,
        start_date: str,
        end_date: str,
        optimizers: Optional[List[OptimizerType]] = None,
        rebalance_frequency_sessions: int = 20,
        symbols: Optional[List[str]] = None,
        persist: bool = True,
        export: bool = True,
    ) -> PortfolioResearchComparison:
        comp = self.research_service.run_comparison(
            start_date=start_date,
            end_date=end_date,
            optimizers=optimizers,
            rebalance_frequency_sessions=rebalance_frequency_sessions,
            symbols=symbols,
        )
        if persist:
            self.repository.save_research_comparison(comp)
        if export:
            self.reporter.export_research_comparison_report(comp)
        return comp

    def run_walk_forward(
        self,
        start_date: str,
        end_date: str,
        optimizers: Optional[List[OptimizerType]] = None,
        train_months: int = 3,
        validation_months: int = 1,
        test_months: int = 1,
        step_months: int = 1,
        holdout_months: int = 1,
        symbols: Optional[List[str]] = None,
        persist: bool = True,
        export: bool = True,
    ) -> PortfolioWalkForwardResult:
        wf = self.research_service.run_walk_forward(
            start_date=start_date,
            end_date=end_date,
            optimizers=optimizers,
            train_months=train_months,
            validation_months=validation_months,
            test_months=test_months,
            step_months=step_months,
            holdout_months=holdout_months,
            symbols=symbols,
        )
        if persist:
            self.repository.save_walk_forward(wf)
        if export:
            self.reporter.export_walk_forward_report(wf)
        return wf

    def run_robustness(
        self,
        start_date: str,
        end_date: str,
        optimizers: Optional[List[OptimizerType]] = None,
        symbols: Optional[List[str]] = None,
        persist: bool = True,
        export: bool = True,
    ) -> PortfolioRobustnessResult:
        rob = self.research_service.run_robustness(start_date=start_date, end_date=end_date, optimizers=optimizers, symbols=symbols)
        if persist:
            self.repository.save_robustness(rob)
        if export:
            self.reporter.export_robustness_report(rob)
        return rob

    def inspect_paper_portfolio_readonly(self, account_id_or_name: str = "paper_nifty50_default") -> Optional[dict]:
        """Strictly read-only adapter inspecting PS-03 account balance & holdings without mutating anything."""
        acc = self.paper_storage.load_account_by_name(account_id_or_name) or self.paper_storage.load_account(account_id_or_name)
        if not acc:
            return None
        positions = self.paper_storage.load_positions(acc.account_id)
        return {
            "account_id": acc.account_id,
            "account_name": acc.account_name,
            "cash": float(acc.current_cash),
            "execution_mode": str(acc.config.execution_mode.value),
            "open_positions": {p.symbol: p.quantity for p in positions if p.quantity > 0},
        }
