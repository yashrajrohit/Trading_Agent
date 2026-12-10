"""
Unified Orchestration Service for PS-11 Quantitative Strategy Intelligence & Adaptive Allocation.
Strictly operates in RESEARCH_ONLY mode; never mutates PS-02..PS-10 records or triggers execution.
"""

from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
import uuid

from backend.backtesting.backtest_service import BacktestService
from backend.data_engine.data_service import MarketDataService
from backend.strategy_intelligence.adapters.platform_adapters import (
    PlatformDataAdapter,
    StrategyBacktestBundle,
)
from backend.strategy_intelligence.allocation.allocation_engine import StrategyAllocationEngine
from backend.strategy_intelligence.allocation.capital_budgeting import StrategyCapitalBudgetingEngine
from backend.strategy_intelligence.config import StrategyIntelligenceConfig
from backend.strategy_intelligence.enums import (
    AllocationMethodType,
    ResearchConclusionType,
    SignalConflictPolicy,
)
from backend.strategy_intelligence.hashing import canonical_hash
from backend.strategy_intelligence.intelligence.ranking_correlation import (
    StrategyCorrelationEngine,
    StrategyRankingEngine,
    StrategyRegimeAnalyzer,
)
from backend.strategy_intelligence.intelligence.universe_eligibility import StrategyUniverseEligibilityEngine
from backend.strategy_intelligence.performance.performance_analyzer import StrategyPerformanceAnalyzer
from backend.strategy_intelligence.persistence.repository import StrategyIntelligenceRepository
from backend.strategy_intelligence.portfolio.multi_strategy_portfolio import MultiStrategyPortfolioEngine
from backend.strategy_intelligence.reporting.report_generator import StrategyIntelligenceReportGenerator
from backend.strategy_intelligence.research.validation_runner import StrategyIntelligenceValidationRunner
from backend.strategy_intelligence.schemas import (
    AdaptiveAllocationReport,
    AdaptiveRobustnessReport,
    AdaptiveWalkForwardReport,
    AllocationComparisonReport,
    ExecutionCostAwareAllocationReport,
    MultiStrategyPortfolioReport,
    RegimeIntelligenceReport,
    StrategyCapitalBudgetReport,
    StrategyCorrelationReport,
    StrategyEligibilityReport,
    StrategyIntelligenceMasterResult,
    StrategyPerformanceReport,
    StrategyRankingReport,
    StrategyUniverseReport,
)
from backend.strategy_intelligence.validators import assert_research_safety


class StrategyIntelligenceService:
    """Master research-only facade for PS-11."""

    def __init__(
        self,
        config: Optional[StrategyIntelligenceConfig] = None,
        market_data_service: Optional[MarketDataService] = None,
        backtest_service: Optional[BacktestService] = None,
        repository: Optional[StrategyIntelligenceRepository] = None,
        reporter: Optional[StrategyIntelligenceReportGenerator] = None,
    ):
        self.config = config or StrategyIntelligenceConfig()
        assert_research_safety(self.config)
        self.adapter = PlatformDataAdapter(
            config=self.config,
            market_data_service=market_data_service,
            backtest_service=backtest_service,
        )
        self.universe_engine = StrategyUniverseEligibilityEngine(config=self.config, adapter=self.adapter)
        self.perf_analyzer = StrategyPerformanceAnalyzer(config=self.config, adapter=self.adapter)
        self.corr_engine = StrategyCorrelationEngine(config=self.config)
        self.ranking_engine = StrategyRankingEngine(config=self.config)
        self.regime_analyzer = StrategyRegimeAnalyzer(config=self.config, adapter=self.adapter)
        self.alloc_engine = StrategyAllocationEngine(config=self.config, adapter=self.adapter)
        self.portfolio_engine = MultiStrategyPortfolioEngine(config=self.config, adapter=self.adapter)
        self.budget_engine = StrategyCapitalBudgetingEngine(config=self.config, adapter=self.adapter)
        self.validation_runner = StrategyIntelligenceValidationRunner(config=self.config, adapter=self.adapter)
        self.repository = repository or StrategyIntelligenceRepository()
        self.reporter = reporter or StrategyIntelligenceReportGenerator()

    def _default_dates(self, start_date: Optional[str], end_date: Optional[str], as_of_date: Optional[str]) -> tuple[str, str, str]:
        as_of = self.adapter.resolve_latest_date(as_of_date or end_date)
        end_d = str(end_date or "2026-10-30")[:10]
        if end_d > as_of:
            end_d = as_of
        start_d = str(start_date or "2026-01-01")[:10]
        return start_d, end_d, as_of

    def _load_strategy_bundles(
        self,
        start_date: str,
        end_date: str,
        strategy_ids: Optional[List[str]] = None,
    ) -> tuple[Dict[str, StrategyBacktestBundle], Dict[str, str], Dict[str, Dict[str, Any]]]:
        catalog = self.adapter.load_strategy_metadata_catalog()
        versions = {c["strategy_id"]: str(c.get("implementation_version") or c.get("version") or "1.0.0") for c in catalog}
        sids = strategy_ids or [c["strategy_id"] for c in catalog]
        ps07_map = self.adapter.load_ps07_evidence_by_strategy(end_date)
        bundles = {
            sid: self.adapter.load_strategy_backtest_bundle(sid, start_date, end_date, prefer_persisted_db=True)
            for sid in sorted(sids)
        }
        return bundles, versions, ps07_map

    def run_universe_and_eligibility(
        self,
        start_date: Optional[str] = None,
        end_date: Optional[str] = None,
        as_of_date: Optional[str] = None,
        strategy_overrides: Optional[Dict[str, Dict[str, Any]]] = None,
        persist: bool = True,
        export: bool = True,
    ) -> tuple[StrategyUniverseReport, StrategyEligibilityReport]:
        assert_research_safety(self.config)
        sd, ed, aod = self._default_dates(start_date, end_date, as_of_date)
        bundles, _, _ = self._load_strategy_bundles(sd, min(ed, aod))
        u_rep, e_rep = self.universe_engine.build_universe_and_eligibility(aod, sd, bundles, strategy_registry_overrides=strategy_overrides)
        if persist:
            self.repository.save_eligibility_report(e_rep)
        if export:
            self.reporter.export_universe(u_rep)
            self.reporter.export_eligibility(e_rep)
        return u_rep, e_rep

    def run_performance_intelligence(
        self,
        start_date: Optional[str] = None,
        end_date: Optional[str] = None,
        run_cost_stress: bool = False,
        persist: bool = True,
        export: bool = True,
    ) -> StrategyPerformanceReport:
        assert_research_safety(self.config)
        sd, ed, _ = self._default_dates(start_date, end_date, end_date)
        bundles, versions, ps07_map = self._load_strategy_bundles(sd, ed)
        rep = self.perf_analyzer.analyze_universe(bundles, versions=versions, ps07_map=ps07_map, run_cost_stress=run_cost_stress)
        if persist:
            self.repository.save_performance_report(rep)
        if export:
            self.reporter.export_performance(rep)
        return rep

    def run_correlation_analysis(
        self,
        start_date: Optional[str] = None,
        end_date: Optional[str] = None,
        as_of_date: Optional[str] = None,
        lookback_sessions: int = 120,
        persist: bool = True,
        export: bool = True,
    ) -> StrategyCorrelationReport:
        assert_research_safety(self.config)
        sd, ed, aod = self._default_dates(start_date, end_date, as_of_date)
        perf_rep = self.run_performance_intelligence(sd, ed, persist=False, export=False)
        corr_rep = self.corr_engine.analyze(perf_rep.snapshots, aod, lookback_sessions=lookback_sessions)
        if persist:
            self.repository.save_correlation_report(corr_rep)
        if export:
            self.reporter.export_correlation(corr_rep)
        return corr_rep

    def run_ranking(
        self,
        start_date: Optional[str] = None,
        end_date: Optional[str] = None,
        as_of_date: Optional[str] = None,
        persist: bool = True,
        export: bool = True,
    ) -> StrategyRankingReport:
        assert_research_safety(self.config)
        sd, ed, aod = self._default_dates(start_date, end_date, as_of_date)
        bundles, versions, ps07_map = self._load_strategy_bundles(sd, min(ed, aod))
        _, e_rep = self.universe_engine.build_universe_and_eligibility(aod, sd, bundles)
        perf_rep = self.perf_analyzer.analyze_universe(bundles, versions=versions, ps07_map=ps07_map)
        corr_rep = self.corr_engine.analyze(perf_rep.snapshots, aod, lookback_sessions=120)
        elig_map = {e.strategy_id: e for e in e_rep.evaluations}
        rnk_rep = self.ranking_engine.rank_strategies(aod, perf_rep.snapshots, elig_map, ps07_map, corr_rep)
        if persist:
            self.repository.save_ranking_report(rnk_rep)
        if export:
            self.reporter.export_ranking(rnk_rep)
        return rnk_rep

    def run_regime_analysis(
        self,
        start_date: Optional[str] = None,
        end_date: Optional[str] = None,
        as_of_date: Optional[str] = None,
        export: bool = True,
    ) -> RegimeIntelligenceReport:
        assert_research_safety(self.config)
        sd, ed, aod = self._default_dates(start_date, end_date, as_of_date)
        bundles, _, _ = self._load_strategy_bundles(sd, min(ed, aod))
        reg_rep = self.regime_analyzer.analyze(aod, bundles)
        if export:
            self.reporter.export_regime(reg_rep)
        return reg_rep

    def run_allocation_comparison(
        self,
        start_date: Optional[str] = None,
        end_date: Optional[str] = None,
        as_of_date: Optional[str] = None,
        persist: bool = True,
        export: bool = True,
    ) -> AllocationComparisonReport:
        assert_research_safety(self.config)
        sd, ed, aod = self._default_dates(start_date, end_date, as_of_date)
        bundles, versions, ps07_map = self._load_strategy_bundles(sd, ed)
        _, e_rep = self.universe_engine.build_universe_and_eligibility(aod, sd, bundles)
        perf_rep = self.perf_analyzer.analyze_universe(bundles, versions=versions, ps07_map=ps07_map)
        elig_map = {e.strategy_id: e for e in e_rep.evaluations}
        cmp_rep = self.alloc_engine.compare_all_methods(aod, sd, ed, perf_rep.snapshots, elig_map, bundles)
        if persist:
            self.repository.save_allocation_comparison(cmp_rep)
        if export:
            self.reporter.export_allocation_comparison(cmp_rep)
        return cmp_rep

    def run_adaptive_allocation(
        self,
        start_date: Optional[str] = None,
        end_date: Optional[str] = None,
        export: bool = True,
    ) -> AdaptiveAllocationReport:
        assert_research_safety(self.config)
        sd, ed, aod = self._default_dates(start_date, end_date, end_date)
        bundles, versions, ps07_map = self._load_strategy_bundles(sd, ed)
        _, e_rep = self.universe_engine.build_universe_and_eligibility(aod, sd, bundles)
        perf_rep = self.perf_analyzer.analyze_universe(bundles, versions=versions, ps07_map=ps07_map)
        elig_map = {e.strategy_id: e for e in e_rep.evaluations}
        adp = self.alloc_engine.run_adaptive_replay(sd, ed, perf_rep.snapshots, elig_map, bundles)
        if export:
            self.reporter.export_adaptive(adp)
        return adp

    def run_multi_strategy_portfolio(
        self,
        start_date: Optional[str] = None,
        end_date: Optional[str] = None,
        as_of_date: Optional[str] = None,
        method: AllocationMethodType = AllocationMethodType.ALLOC_A_EQUAL_WEIGHT,
        conflict_policy: SignalConflictPolicy = SignalConflictPolicy.NET_COMPATIBLE_EXPOSURE,
        persist: bool = True,
        export: bool = True,
    ) -> MultiStrategyPortfolioReport:
        assert_research_safety(self.config)
        sd, ed, aod = self._default_dates(start_date, end_date, as_of_date)
        bundles, versions, ps07_map = self._load_strategy_bundles(sd, min(ed, aod))
        _, e_rep = self.universe_engine.build_universe_and_eligibility(aod, sd, bundles)
        perf_rep = self.perf_analyzer.analyze_universe(bundles, versions=versions, ps07_map=ps07_map)
        ret_df, _, _ = self.corr_engine.build_synchronized_returns_df(perf_rep.snapshots, aod, lookback_sessions=500)
        active_sids = list(ret_df.columns) if not ret_df.empty else e_rep.eligible_strategy_ids
        dec = self.alloc_engine.compute_allocation(method, aod, aod, active_sids, ret_df)
        prt = self.portfolio_engine.build_portfolio_view(
            aod, method, dec.weights, perf_rep.snapshots, bundles, conflict_policy=conflict_policy
        )
        if persist:
            self.repository.save_allocation_decision(dec)
            self.repository.save_portfolio_run(prt)
        if export:
            self.reporter.export_multi_portfolio(prt)
        return prt

    def run_walk_forward(
        self,
        start_date: Optional[str] = None,
        end_date: Optional[str] = None,
        train_months: int = 3,
        validation_months: int = 1,
        test_months: int = 1,
        step_months: int = 1,
        holdout_months: int = 1,
        persist: bool = True,
        export: bool = True,
    ) -> AdaptiveWalkForwardReport:
        assert_research_safety(self.config)
        sd, ed, aod = self._default_dates(start_date, end_date, end_date)
        bundles, versions, ps07_map = self._load_strategy_bundles(sd, ed)
        _, e_rep = self.universe_engine.build_universe_and_eligibility(aod, sd, bundles)
        perf_rep = self.perf_analyzer.analyze_universe(bundles, versions=versions, ps07_map=ps07_map)
        elig_map = {e.strategy_id: e for e in e_rep.evaluations}
        wf = self.validation_runner.run_walk_forward_and_holdout(
            sd, ed, perf_rep.snapshots, elig_map, bundles,
            train_months=train_months, validation_months=validation_months,
            test_months=test_months, step_months=step_months, holdout_months=holdout_months,
        )
        if persist:
            self.repository.save_walk_forward_report(wf)
        if export:
            self.reporter.export_walk_forward(wf)
        return wf

    def run_robustness(
        self,
        start_date: Optional[str] = None,
        end_date: Optional[str] = None,
        include_event_comparison: bool = True,
        persist: bool = True,
        export: bool = True,
    ) -> AdaptiveRobustnessReport:
        assert_research_safety(self.config)
        sd, ed, aod = self._default_dates(start_date, end_date, end_date)
        bundles, versions, ps07_map = self._load_strategy_bundles(sd, ed)
        _, e_rep = self.universe_engine.build_universe_and_eligibility(aod, sd, bundles)
        perf_rep = self.perf_analyzer.analyze_universe(bundles, versions=versions, ps07_map=ps07_map)
        elig_map = {e.strategy_id: e for e in e_rep.evaluations}
        rob = self.validation_runner.run_robustness_and_event_validation(
            sd, ed, perf_rep.snapshots, elig_map, bundles, include_event_comparison=include_event_comparison
        )
        if persist:
            self.repository.save_robustness_report(rob)
        if export:
            self.reporter.export_robustness(rob)
        return rob

    def run_capital_budget(
        self,
        start_date: Optional[str] = None,
        end_date: Optional[str] = None,
        as_of_date: Optional[str] = None,
        method: AllocationMethodType = AllocationMethodType.ALLOC_A_EQUAL_WEIGHT,
        persist: bool = True,
        export: bool = True,
    ) -> StrategyCapitalBudgetReport:
        assert_research_safety(self.config)
        sd, ed, aod = self._default_dates(start_date, end_date, as_of_date)
        bundles, versions, ps07_map = self._load_strategy_bundles(sd, min(ed, aod))
        _, e_rep = self.universe_engine.build_universe_and_eligibility(aod, sd, bundles)
        perf_rep = self.perf_analyzer.analyze_universe(bundles, versions=versions, ps07_map=ps07_map)
        corr_rep = self.corr_engine.analyze(perf_rep.snapshots, aod, lookback_sessions=120)
        ret_df, _, _ = self.corr_engine.build_synchronized_returns_df(perf_rep.snapshots, aod, lookback_sessions=500)
        active_sids = list(ret_df.columns) if not ret_df.empty else e_rep.eligible_strategy_ids
        dec = self.alloc_engine.compute_allocation(method, aod, aod, active_sids, ret_df)
        elig_map = {e.strategy_id: e for e in e_rep.evaluations}
        bud = self.budget_engine.build_budget(aod, dec.weights, perf_rep.snapshots, bundles, elig_map, corr_rep)
        if persist:
            self.repository.save_capital_budget(bud)
        if export:
            self.reporter.export_capital_budget(bud)
        return bud

    def run_cost_aware_allocation(
        self,
        start_date: Optional[str] = None,
        end_date: Optional[str] = None,
        export: bool = True,
    ) -> ExecutionCostAwareAllocationReport:
        assert_research_safety(self.config)
        sd, ed, aod = self._default_dates(start_date, end_date, end_date)
        bundles, versions, ps07_map = self._load_strategy_bundles(sd, ed)
        _, e_rep = self.universe_engine.build_universe_and_eligibility(aod, sd, bundles)
        perf_rep = self.perf_analyzer.analyze_universe(bundles, versions=versions, ps07_map=ps07_map)
        elig_map = {e.strategy_id: e for e in e_rep.evaluations}
        rep = self.validation_runner.evaluate_cost_aware_allocation(sd, ed, perf_rep.snapshots, elig_map, bundles)
        if export:
            self.reporter.export_cost_aware(rep)
        return rep

    def run_full_intelligence_pipeline(
        self,
        start_date: Optional[str] = None,
        end_date: Optional[str] = None,
        as_of_date: Optional[str] = None,
        holdout_months: int = 1,
        include_event_comparison: bool = True,
        persist: bool = True,
        export: bool = True,
    ) -> StrategyIntelligenceMasterResult:
        """Execute full end-to-end PS-11 research suite reusing a single bundle cache."""
        assert_research_safety(self.config)
        sd, ed, aod = self._default_dates(start_date, end_date, as_of_date or end_date)
        bundles, versions, ps07_map = self._load_strategy_bundles(sd, ed)
        u_rep, e_rep = self.universe_engine.build_universe_and_eligibility(aod, sd, bundles)
        perf_rep = self.perf_analyzer.analyze_universe(bundles, versions=versions, ps07_map=ps07_map)
        elig_map = {e.strategy_id: e for e in e_rep.evaluations}
        corr_rep = self.corr_engine.analyze(perf_rep.snapshots, aod, lookback_sessions=120)
        rnk_rep = self.ranking_engine.rank_strategies(aod, perf_rep.snapshots, elig_map, ps07_map, corr_rep)
        reg_rep = self.regime_analyzer.analyze(aod, bundles)

        cmp_rep = self.alloc_engine.compare_all_methods(aod, sd, ed, perf_rep.snapshots, elig_map, bundles)
        adp_rep = self.alloc_engine.run_adaptive_replay(sd, ed, perf_rep.snapshots, elig_map, bundles)

        ret_df, _, _ = self.corr_engine.build_synchronized_returns_df(perf_rep.snapshots, aod, lookback_sessions=500)
        active_sids = list(ret_df.columns) if not ret_df.empty else e_rep.eligible_strategy_ids
        eq_dec = self.alloc_engine.compute_allocation(AllocationMethodType.ALLOC_A_EQUAL_WEIGHT, aod, aod, active_sids, ret_df)
        prt_rep = self.portfolio_engine.build_portfolio_view(
            aod, AllocationMethodType.ALLOC_A_EQUAL_WEIGHT, eq_dec.weights, perf_rep.snapshots, bundles
        )
        bud_rep = self.budget_engine.build_budget(aod, eq_dec.weights, perf_rep.snapshots, bundles, elig_map, corr_rep)
        cst_rep = self.validation_runner.evaluate_cost_aware_allocation(sd, ed, perf_rep.snapshots, elig_map, bundles)
        wf_rep = self.validation_runner.run_walk_forward_and_holdout(
            sd, ed, perf_rep.snapshots, elig_map, bundles, holdout_months=holdout_months
        )
        rob_rep = self.validation_runner.run_robustness_and_event_validation(
            sd, ed, perf_rep.snapshots, elig_map, bundles, include_event_comparison=include_event_comparison
        )

        # Conservative overarching research verdict strictly anchored to OOS walk-forward conclusion
        overall_conc = wf_rep.conclusion if wf_rep is not None else adp_rep.conclusion
        verdict = (
            f"All strategies remain RESEARCH_ONLY ({overall_conc.value}). "
            + ("No allocation change or strategy promotion is justified by current OOS evidence."
               if overall_conc != ResearchConclusionType.ADAPTIVE_SUPERIOR
               else "Nominal adaptive edge observed in OOS folds; keep in research review until forward paper evidence matures.")
        )

        if persist:
            self.repository.save_allocation_decision(eq_dec)

        master = StrategyIntelligenceMasterResult(
            experiment_id=f"PS11EXP_{uuid.uuid4().hex[:10].upper()}",
            as_of_date=aod,
            start_date=sd,
            end_date=ed,
            universe_report=u_rep,
            eligibility_report=e_rep,
            performance_report=perf_rep,
            ranking_report=rnk_rep,
            correlation_report=corr_rep,
            regime_report=reg_rep,
            allocation_comparison=cmp_rep,
            adaptive_report=adp_rep,
            portfolio_report=prt_rep,
            capital_budget_report=bud_rep,
            cost_aware_report=cst_rep,
            walk_forward_report=wf_rep,
            robustness_report=rob_rep,
            overall_conclusion=overall_conc,
            research_only_verdict=verdict,
            config_hash=self.config.compute_hash(),
            dataset_hash=canonical_hash({"start": sd, "end": ed, "strategies": sorted(bundles.keys())}),
            created_at_utc=datetime.now(timezone.utc).isoformat(),
        )
        if persist:
            self.repository.save_master_experiment(master)
        if export:
            self.reporter.export_all_from_master(master)
        return master

