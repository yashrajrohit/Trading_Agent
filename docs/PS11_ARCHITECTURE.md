# PS-11 System Architecture

`backend/strategy_intelligence/` orchestrates multi-strategy evaluation, correlation, regime awareness, static and adaptive capital allocation, shared-capital conflict resolution, and chronological walk-forward/holdout validation strictly in `RESEARCH_ONLY` mode (`allow_real_money = False`, `allow_broker_execution = False`, `allow_paper_execution = False`, `enable_production_suppression = False`).

```mermaid
flowchart TD
    PS02["PS-02 StrategyRegistry / BacktestService (save=False) / MarketRegimeDetector"] --> ADP["PlatformDataAdapter (Read-Only)"]
    PS07["PS-07 StrategyResearchVersions / Experiments / WalkForwardResearchService"] --> ADP
    PS09["PS-09 PortfolioRiskEstimator / CorrelationAnalyzer / OptimizerRegistry"] --> ADP
    PS10["PS-10 ExecutionResearchService / LiquidityAnalyzer / TransactionCostModel"] --> ADP
    PS08A["PS-08A PointInTimeEventFilter (available_at_utc <= decision_utc)"] --> ADP
    PS05["PS-05 PortfolioMonitoringService (Read-Only)"] --> ADP

    ADP --> UNI["StrategyUniverseEligibilityEngine"]
    ADP --> PERF["StrategyPerformanceAnalyzer (20/60/120/252 Sessions)"]
    PERF --> CORR["StrategyCorrelationEngine (Pearson/Spearman/Stress/Clusters)"]
    UNI & PERF & CORR --> RNK["StrategyRankingEngine"]
    ADP --> REG["StrategyRegimeAnalyzer"]
    PERF & CORR & REG --> ALLOC["StrategyAllocationEngine (ALLOC_A..ALLOC_I)"]
    ALLOC --> PRT["MultiStrategyPortfolioEngine (Shared Capital & Conflicts)"]
    ALLOC & CORR --> BUD["StrategyCapitalBudgetingEngine"]
    ALLOC --> VAL["StrategyIntelligenceValidationRunner (WF, Holdout, Bootstrap, Robustness)"]
    UNI & RNK & ALLOC & PRT & BUD & VAL --> SVC["StrategyIntelligenceService"]
    SVC --> REPO["StrategyIntelligenceRepository (12 strategy_intelligence_* Tables)"]
    SVC --> RPT["StrategyIntelligenceReportGenerator (MD / JSON / CSV)"]
```

