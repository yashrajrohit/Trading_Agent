"""
Unified Facade Service for PS-10 Execution Quality & Market Microstructure Research Engine.
Coordinates PS-03/PS-06/PS-02 read-only normalization, TCA & Implementation Shortfall,
Slippage, Point-in-Time Liquidity, Fill Quality, Market Impact, Simulator, Policy Comparison,
Strategy Sensitivity, Walk-Forward, Robustness, and PS-09 Portfolio Capacity Evaluation.
"""

from typing import Dict, List, Optional

from backend.backtesting.backtest_service import BacktestService
from backend.data_engine.data_service import MarketDataService
from backend.execution_research.adapters.execution_data_normalizer import ExecutionDataNormalizer
from backend.execution_research.adapters.intraday_interface import DisabledIntradayMicrostructureProvider
from backend.execution_research.config import ExecutionPolicyConfig, ExecutionResearchConfig
from backend.execution_research.cost_analysis.tca_service import TransactionCostAnalyzer
from backend.execution_research.enums import ExecutionOrderStyle, ImpactModelType
from backend.execution_research.execution_quality.fill_quality import FillQualityAnalyzer
from backend.execution_research.liquidity.liquidity_analyzer import LiquidityAnalyzer
from backend.execution_research.market_impact.impact_models import MarketImpactEstimator
from backend.execution_research.persistence.repository import ExecutionResearchRepository
from backend.execution_research.policies.policy_registry import ExecutionPolicyRegistry
from backend.execution_research.portfolio_capacity.portfolio_capacity_analyzer import PortfolioExecutionCapacityAnalyzer
from backend.execution_research.reporting.report_generator import ExecutionResearchReportGenerator
from backend.execution_research.research.strategy_execution_service import StrategyExecutionResearchService
from backend.execution_research.schemas import (
    ExecutionDataQualityReport,
    ExecutionRobustnessResult,
    ExecutionSimulationOutput,
    ExecutionWalkForwardResult,
    FillQualityReport,
    LiquidityAnalysisReport,
    MarketImpactReport,
    NormalizedExecutionOrder,
    PortfolioCapacityReport,
    SlippageAnalysisReport,
    StrategyExecutionResearchReport,
    TransactionCostAnalysisReport,
)
from backend.execution_research.simulation.execution_simulator import ResearchExecutionSimulator
from backend.execution_research.slippage.slippage_analyzer import SlippageAnalyzer
from backend.paper_trading.storage.paper_trading_storage import PaperTradingStorage
from backend.portfolio_construction.persistence.repository import PortfolioConstructionRepository
from backend.portfolio_construction.schemas import CapitalAllocationPlan


class ExecutionResearchService:
    """Master research facade for PS-10."""

    def __init__(
        self,
        config: Optional[ExecutionResearchConfig] = None,
        market_data_service: Optional[MarketDataService] = None,
        paper_storage: Optional[PaperTradingStorage] = None,
        backtest_service: Optional[BacktestService] = None,
        repository: Optional[ExecutionResearchRepository] = None,
        report_generator: Optional[ExecutionResearchReportGenerator] = None,
        ps09_repository: Optional[PortfolioConstructionRepository] = None,
    ):
        self.config = config or ExecutionResearchConfig()
        self.mds = market_data_service or MarketDataService(active_universe=self.config.universe)
        self.paper_storage = paper_storage or PaperTradingStorage()
        self.repository = repository or ExecutionResearchRepository()
        self.reporter = report_generator or ExecutionResearchReportGenerator()
        self.intraday_provider = DisabledIntradayMicrostructureProvider()

        self.normalizer = ExecutionDataNormalizer(paper_storage=self.paper_storage)
        self.tca = TransactionCostAnalyzer(config=self.config)
        self.slippage_analyzer = SlippageAnalyzer(config=self.config)
        self.liquidity_analyzer = LiquidityAnalyzer(config=self.config, market_data_service=self.mds)
        self.impact_estimator = MarketImpactEstimator(config=self.config)
        self.simulator = ResearchExecutionSimulator(config=self.config)
        self.policy_registry = ExecutionPolicyRegistry()
        self.strategy_research = StrategyExecutionResearchService(
            config=self.config,
            market_data_service=self.mds,
            backtest_service=backtest_service,
            policy_registry=self.policy_registry,
        )
        self.capacity_analyzer = PortfolioExecutionCapacityAnalyzer(
            config=self.config,
            market_data_service=self.mds,
            ps09_repository=ps09_repository,
        )
        self.repository.sync_policies(self.policy_registry.list_policies())

    def _default_as_of_date(self, as_of_date: Optional[str] = None) -> str:
        if as_of_date:
            return as_of_date
        bench = self.mds.get_benchmark_data()
        if bench is not None and not bench.empty and "date" in bench.columns:
            return str(bench["date"].astype(str).max())[:10]
        from backend.utils.helpers import get_current_ist_time
        return get_current_ist_time().strftime("%Y-%m-%d")

    def run_execution_quality_audit(
        self,
        account_id_or_name: str = "paper_nifty50_default",
        include_simulated_backtests: bool = True,
        persist: bool = True,
        export: bool = True,
    ) -> tuple[ExecutionDataQualityReport, FillQualityReport, List[NormalizedExecutionOrder]]:
        orders, dq, ps06_metrics = self.normalizer.audit_execution_data(
            account_id_or_name=account_id_or_name,
            include_simulated_backtests=include_simulated_backtests,
        )
        fq = FillQualityAnalyzer.analyze(orders, ps06_reused_metrics=ps06_metrics)
        if persist:
            self.repository.save_quality_audit(dq)
        if export:
            self.reporter.export_quality_and_fill_reports(dq, fq)
        return dq, fq, orders

    def run_cost_analysis(
        self,
        account_id_or_name: str = "paper_nifty50_default",
        include_simulated_backtests: bool = True,
        as_of_date: Optional[str] = None,
        persist: bool = True,
        export: bool = True,
    ) -> TransactionCostAnalysisReport:
        orders, _, _ = self.normalizer.audit_execution_data(
            account_id_or_name=account_id_or_name,
            include_simulated_backtests=include_simulated_backtests,
        )
        dt = self._default_as_of_date(as_of_date)
        syms = sorted({o.symbol for o in orders if o.filled_quantity > 0})
        adv_map: Dict[str, float] = {}
        vol_map: Dict[str, float] = {}
        for s in syms[:60]:
            liq = self.liquidity_analyzer.evaluate_symbol(s, dt)
            if liq.adv_shares:
                adv_map[s] = liq.adv_shares
            if liq.annualized_price_vol_pct:
                vol_map[s] = liq.annualized_price_vol_pct / 15.8745

        tca_rep, items = self.tca.analyze_orders(orders, adv_by_symbol=adv_map, vol_by_symbol=vol_map)
        if persist:
            self.repository.save_cost_analysis(tca_rep)
        if export:
            self.reporter.export_tca_report(tca_rep, items)
        return tca_rep

    def run_slippage_analysis(
        self,
        account_id_or_name: str = "paper_nifty50_default",
        include_simulated_backtests: bool = True,
        export: bool = True,
    ) -> SlippageAnalysisReport:
        orders, _, _ = self.normalizer.audit_execution_data(
            account_id_or_name=account_id_or_name,
            include_simulated_backtests=include_simulated_backtests,
        )
        rep = self.slippage_analyzer.analyze(orders)
        if export:
            self.reporter.export_slippage_report(rep)
        return rep

    def run_liquidity_analysis(
        self,
        as_of_date: Optional[str] = None,
        symbols: Optional[List[str]] = None,
        persist: bool = True,
        export: bool = True,
    ) -> LiquidityAnalysisReport:
        dt = self._default_as_of_date(as_of_date)
        rep = self.liquidity_analyzer.analyze_universe(as_of_date=dt, symbols=symbols)
        if persist:
            self.repository.save_liquidity_analysis(rep)
        if export:
            self.reporter.export_liquidity_report(rep)
        return rep

    def run_market_impact_analysis(
        self,
        symbol: str = "RELIANCE.NS",
        as_of_date: Optional[str] = None,
        order_quantities: Optional[List[int]] = None,
        persist: bool = True,
        export: bool = True,
    ) -> MarketImpactReport:
        dt = self._default_as_of_date(as_of_date)
        orders, _, _ = self.normalizer.audit_execution_data(include_simulated_backtests=False)
        obs_fills = sum(len(o.fills) for o in orders)
        liq = self.liquidity_analyzer.evaluate_symbol(symbol, dt)
        px = liq.last_close or 1000.0
        dvol = (liq.annualized_price_vol_pct / 15.8745) if liq.annualized_price_vol_pct else 1.5
        rep = self.impact_estimator.build_sensitivity_report(
            as_of_date=dt,
            symbol=symbol,
            price=px,
            adv_shares=liq.adv_shares,
            daily_vol_pct=dvol,
            order_quantities=order_quantities,
            observed_calibration_samples=obs_fills,
        )
        if persist:
            self.repository.save_market_impact(rep)
        if export:
            self.reporter.export_market_impact_report(rep)
        return rep

    def simulate_execution(
        self,
        symbol: str = "RELIANCE.NS",
        side: str = "BUY",
        quantity: int = 100,
        as_of_date: Optional[str] = None,
        order_style: ExecutionOrderStyle = ExecutionOrderStyle.MARKET,
        policy_id: Optional[str] = None,
        persist: bool = True,
    ) -> ExecutionSimulationOutput:
        dt = self._default_as_of_date(as_of_date)
        liq = self.liquidity_analyzer.evaluate_symbol(symbol, dt)
        pol = self.policy_registry.get_policy(policy_id) if policy_id else None
        dvol = (liq.annualized_price_vol_pct / 15.8745) if liq.annualized_price_vol_pct else None
        out = self.simulator.simulate_order(
            symbol=symbol,
            side=side,
            requested_quantity=quantity,
            reference_price=liq.last_close,
            decision_date=dt,
            adv_shares=liq.adv_shares,
            daily_vol_pct=dvol,
            order_style=order_style,
            policy=pol,
        )
        if persist:
            self.repository.save_simulation(out)
        return out

    def list_policies(self) -> List[ExecutionPolicyConfig]:
        return self.policy_registry.list_policies()

    def run_strategy_execution_research(
        self,
        strategy_id: str = "trend_following",
        start_date: str = "2026-07-01",
        end_date: str = "2026-08-31",
        policy_ids: Optional[List[str]] = None,
        include_cost_stress: bool = True,
        persist: bool = True,
        export: bool = True,
    ) -> StrategyExecutionResearchReport:
        rep = self.strategy_research.compare_policies(
            strategy_id=strategy_id,
            start_date=start_date,
            end_date=end_date,
            policy_ids=policy_ids,
            include_cost_stress=include_cost_stress,
        )
        if persist:
            self.repository.save_strategy_experiment(rep)
        if export:
            self.reporter.export_strategy_and_policy_reports(rep)
        return rep

    def run_walk_forward(
        self,
        strategy_id: str = "trend_following",
        start_date: str = "2026-05-01",
        end_date: str = "2026-08-31",
        policy_ids: Optional[List[str]] = None,
        holdout_months: int = 1,
        persist: bool = True,
        export: bool = True,
    ) -> ExecutionWalkForwardResult:
        wf = self.strategy_research.run_walk_forward(
            strategy_id=strategy_id,
            start_date=start_date,
            end_date=end_date,
            policy_ids=policy_ids,
            holdout_months=holdout_months,
        )
        if persist:
            self.repository.save_walk_forward(wf)
        if export:
            self.reporter.export_walk_forward_report(wf)
        return wf

    def run_robustness(
        self,
        strategy_id: str = "trend_following",
        start_date: str = "2026-07-01",
        end_date: str = "2026-08-31",
        persist: bool = True,
        export: bool = True,
    ) -> ExecutionRobustnessResult:
        rob = self.strategy_research.run_robustness(strategy_id=strategy_id, start_date=start_date, end_date=end_date)
        if persist:
            self.repository.save_robustness(rob)
        if export:
            self.reporter.export_robustness_report(rob)
        return rob

    def run_portfolio_capacity_analysis(
        self,
        plan: Optional[CapitalAllocationPlan] = None,
        ps09_run_id: Optional[str] = None,
        persist: bool = True,
        export: bool = True,
    ) -> PortfolioCapacityReport:
        cap = self.capacity_analyzer.analyze_plan(plan=plan, ps09_run_id=ps09_run_id)
        if persist:
            self.repository.save_portfolio_capacity(cap)
        if export:
            self.reporter.export_portfolio_capacity_report(cap)
        return cap

