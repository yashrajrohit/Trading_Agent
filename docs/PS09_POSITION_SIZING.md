# PS-09 Position Sizing, Cash & Liquidity Model (`backend/portfolio_construction/allocation/capital_allocator.py`)

## 1. Integer Whole-Share Allocation
Target weights $w_i$ are converted conservatively via integer floor rounding:
$$\text{target\_shares}_i = \left\lfloor \frac{\text{Total Equity} \times w_i}{\text{entry\_price}_i} \right\rfloor$$

## 2. Cost, Slippage & Cash Reserve Accounting
- Directly reuses PS-02 `TransactionCostModel` (`NSE_CASH_DELIVERY_2025_EST`: STT `0.10%` buy/sell, NSE `0.00297%`, SEBI `0.0001%`, stamp duty `0.015%` buy, GST `18%` on services) and `SlippageModel` (`FIXED_BPS = 5.0` default).
- Strictly preserves `remaining_cash >= Total Equity * min_cash_reserve_pct` after deducting estimated fees & slippage, conservatively resizing shares if needed.
- **ADV Liquidity Check**: Caps single-rebalance share delta at `5%` of 20-day average daily volume (`adv_shares_20d`) when volume exists and reports `estimated_days_to_complete`.

## 3. Capital Allocation Risk vs. Stop-Loss Risk
- **Capital Allocation Risk**: `allocated_capital_inr = target_shares * entry_price`.
- **Stop-Loss Risk**: `stop_loss_risk_inr = target_shares * (entry_price - stop_loss)`.
- Trade-level stop-loss compliance can additionally delegate to PS-02 `RiskService.evaluate_single_plan()` without bypass.

