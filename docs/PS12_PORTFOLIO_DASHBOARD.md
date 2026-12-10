# PS-12 Portfolio Monitoring (PS-05) & Construction (PS-09) Views

**Route**: `Portfolio (PS-05/09)` | **API**: `GET /api/dashboard/portfolio`

Strictly separates two independent scopes side-by-side:
1. **PS-05 Paper Account Monitoring** (`PortfolioSnapshotRecord`, `PortfolioMetricRecord`): Read-only MockBroker valuation snapshots.
2. **PS-09 Offline Portfolio Construction Research** (`PortfolioConstructionRunRecord`, `PortfolioAllocationRecord`, `PortfolioRiskSnapshotRecord`, `PortfolioResearchExperimentRecord`): Target capital weights, invested capital, cash reserves, optimizer choice (`equal_weight` etc.), and `fallback_used`. Never merged with MockBroker paper cash or Backtest equity.

