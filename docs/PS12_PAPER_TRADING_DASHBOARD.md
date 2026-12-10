# PS-12 Paper Trading Monitor View (PS-03 Read-Only)

**Route**: `Paper Monitor (RO)` | **API**: `GET /api/dashboard/paper-trading`

Observes PS-03 MockBroker state via [`PaperTradingStorage`](file:///C:/TRADING%20AGENT/backend/paper_trading/storage/paper_trading_storage.py) plus `PaperReconciliationRecord`, `PaperSignalRecord`, and `PaperRiskDecisionRecord`.
- PS-03 remains sole accounting authority.
- Displays `SIGNAL_ONLY` posture (`paper_nifty50_default`: `₹1,000,000.00` initial capital, `0` orders, `0` fills, kill-switch status).
- Zero order placement, cancellation, or cash adjustment endpoints exist.

