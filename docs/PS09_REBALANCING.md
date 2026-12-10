# PS-09 Simulation-Only Portfolio Rebalancing (`backend/portfolio_construction/rebalancing/rebalance_engine.py`)

## 1. Rebalance Modes
Supports `INITIAL_CONSTRUCTION`, `SCHEDULED`, `THRESHOLD_BASED`, `MANUAL_RESEARCH`, and `CASH_AWARE`.

## 2. Drift Thresholds & Turnover Cap
- Default `THRESHOLD_BASED` triggers only when **both** absolute (`|w_target - w_current| >= 2.0%`) and relative (`>= 20.0%`) deviation thresholds breach (or on full exit `w_target == 0` for held positions), ignoring sub-`₹2,000` dust trades.
- Enforces `max_turnover_pct = 30.0%` one-way turnover (`0.5 * sum(|trades|) / equity`), trimming new-entry slots first if fractional turnover scaling would otherwise leave more than `max_holdings` active positions.
- **Strict Paper Isolation**: Always sets `paper_execution_performed = False` in research/simulation runs and never dispatches orders automatically to PS-03 `MockBroker`.

