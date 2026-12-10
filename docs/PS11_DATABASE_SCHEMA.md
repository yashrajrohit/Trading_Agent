# PS-11 Database Schema

PS-11 defines **12 isolated ORM tables** in [`models.py`](file:///C:/TRADING AGENT/backend/database/models.py#L2325-L2505). All upstream tables (`backtest_*`, `paper_*`, `research_*`, `portfolio_construction_*`, `execution_research_*`, `portfolio_snapshots`) are strictly read-only.

| ORM Model | Table Name | Role |
| --- | --- | --- |
| `StrategyIntelligenceExperimentRecord` | `strategy_intelligence_experiments` | Master experiment envelope & conclusion |
| `StrategyEligibilityRecord` | `strategy_intelligence_eligibility` | Point-in-time strategy gate evaluations |
| `StrategyRankingRecord` | `strategy_intelligence_rankings` | Versioned multi-factor strategy rankings |
| `StrategyPerformanceSnapshotRecord` | `strategy_intelligence_performance_snapshots` | Gross/net/cost-adjusted strategy series stats |
| `StrategyCorrelationSnapshotRecord` | `strategy_intelligence_correlations` | Synchronized Pearson/Spearman & cluster snapshots |
| `StrategyAllocationExperimentRecord` | `strategy_intelligence_allocation_experiments` | Static & adaptive baseline comparisons |
| `StrategyAllocationDecisionRecord` | `strategy_intelligence_allocation_decisions` | Chronological frozen weights (`cutoff < decision`) |
| `MultiStrategyPortfolioRunRecord` | `strategy_intelligence_portfolio_runs` | Shared capital & conflict-resolution runs |
| `AdaptiveAllocationFoldRecord` | `strategy_intelligence_walk_forward_folds` | Out-of-sample walk-forward & holdout folds |
| `AdaptiveAllocationRobustnessRecord` | `strategy_intelligence_robustness_results` | Stress & perturbation test outcomes |
| `StrategyCapitalBudgetRecord` | `strategy_intelligence_capital_budgets` | Per-strategy capital, risk, cost & capacity budgets |
| `StrategyIntelligenceAuditRecord` | `strategy_intelligence_audits` | Research-only execution & pipeline audit trail |

