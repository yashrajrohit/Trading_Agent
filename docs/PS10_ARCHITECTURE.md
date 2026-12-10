# PS-10 System Architecture

`backend/execution_research/` integrates cleanly atop PS-02 through PS-09 without duplicating MockBroker accounting, market-data ingestion, or trade-journal infrastructure.

```mermaid
flowchart TD
    PS03["PS-03 MockBroker & PaperTradingStorage (Read-Only)"] --> NORM["ExecutionDataNormalizer"]
    PS06["PS-06 TradeJournal & ExecutionAnalytics (Read-Only)"] --> NORM
    PS02["PS-02 BacktestOrderRecord / BacktestFillRecord (Read-Only)"] --> NORM
    MDS["MarketDataService (NSE OHLCV)"] --> LIQ["LiquidityAnalyzer (date <= as_of_date)"]
    PS09["PS-09 PortfolioAllocationRunRecord (Read-Only)"] --> CAP["PortfolioCapacityAnalyzer"]
    LIQ --> CAP
    NORM --> TCA["TransactionCostAnalyzer"]
    NORM --> SLIP["SlippageAnalyzer"]
    NORM --> FQ["FillQualityAnalyzer"]
    LIQ --> IMP["MarketImpactEstimator"]
    IMP --> SIM["ResearchExecutionSimulator"]
    POL["ExecutionPolicyRegistry (POL_A..POL_G)"] --> STRAT["StrategyExecutionResearchService"]
    LIQ --> STRAT
    BT["PS-02 BacktestService (save=False)"] --> STRAT
    WF["PS-07 WalkForwardResearchService"] --> STRAT
    NORM & TCA & SLIP & FQ & LIQ & IMP & SIM & STRAT & CAP --> SVC["ExecutionResearchService"]
    SVC --> REPO["ExecutionResearchRepository (10 PS-10 ORM Tables)"]
    SVC --> RPT["ExecutionReportGenerator (MD / JSON / CSV)"]
```

