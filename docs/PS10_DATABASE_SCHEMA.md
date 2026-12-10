# PS-10 Database Schema

PS-10 adds 10 dedicated SQLAlchemy ORM tables in [`models.py`](file:///C:/TRADING AGENT/backend/database/models.py#L2175-L2318). All upstream tables (`BacktestRunRecord`, `BacktestOrderRecord`, `BacktestFillRecord`, `PaperAccountRecord`, `PaperOrderRecord`, `PaperFillRecord`, `PortfolioSnapshotRecord`, `TradeJournalEntryRecord`, `PortfolioAllocationRunRecord`, etc.) are accessed **read-only**.

| ORM Model | Table Name | Purpose |
| --- | --- | --- |
| [`ExecutionResearchExperimentRecord`](file:///C:/TRADING AGENT/backend/database/models.py#L2175-L2189) | `execution_research_experiments` | Master experiment envelope with `config_hash` & `dataset_hash` |
| [`ExecutionQualityAuditRecord`](file:///C:/TRADING AGENT/backend/database/models.py#L2191-L2202) | `execution_quality_audits` | Normalized order & fill quality audits |
| [`ExecutionCostAnalysisRecord`](file:///C:/TRADING AGENT/backend/database/models.py#L2205-L2216) | `execution_cost_analyses` | TCA cost decompositions & shortfall reports |
| [`ExecutionLiquiditySnapshotRecord`](file:///C:/TRADING AGENT/backend/database/models.py#L2219-L2229) | `execution_liquidity_snapshots` | Point-in-time NIFTY 50 ADV & liquidity tiers |
| [`ExecutionPolicyRecord`](file:///C:/TRADING AGENT/backend/database/models.py#L2232-L2243) | `execution_policies` | Immutable policy configurations (`POL_A`..`POL_G`) |
| [`ExecutionPolicyResultRecord`](file:///C:/TRADING AGENT/backend/database/models.py#L2246-L2259) | `execution_policy_results` | Per-policy backtest & opportunity-cost results |
| [`ExecutionSimulationRecord`](file:///C:/TRADING AGENT/backend/database/models.py#L2262-L2274) | `execution_simulations` | Single-order deterministic simulator traces |
| [`MarketImpactEstimateRecord`](file:///C:/TRADING AGENT/backend/database/models.py#L2277-L2287) | `market_impact_estimates` | Counterfactual impact estimates & calibration eligibility |
| [`ExecutionResearchFoldRecord`](file:///C:/TRADING AGENT/backend/database/models.py#L2290-L2303) | `execution_research_folds` | Chronological walk-forward & holdout fold outcomes |
| [`ExecutionCapacityAnalysisRecord`](file:///C:/TRADING AGENT/backend/database/models.py#L2306-L2318) | `execution_capacity_analyses` | PS-09 portfolio turnover cost & 1D/5D capacity bottlenecks |

