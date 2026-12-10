# PS-12 Execution Research, Liquidity & TCA View (PS-10)

**Route**: `Execution & TCA` | **API**: `GET /api/dashboard/execution-research`

Consumes PS-10 persisted tables (`ExecutionQualityAuditRecord`, `ExecutionCostAnalysisRecord`, `ExecutionLiquiditySnapshotRecord`, `ExecutionPolicyRecord`, `ExecutionResearchExperimentRecord`, `MarketImpactEstimateRecord`, `ExecutionCapacityAnalysisRecord`).
- **Explicit Microstructure Limitations Banner**: L1 Bid/Ask Spread = `UNAVAILABLE`, L2 Order Book = `UNAVAILABLE`, True VWAP/TWAP = `UNAVAILABLE_DISABLED`.
- Displays mean one-way TCA cost (`bps`), estimated cost in INR, 5% ADV portfolio capacity, and EOD policy experiments without fabricating intraday execution telemetry.

