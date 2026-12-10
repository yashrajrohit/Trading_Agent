# PS-10 Execution Policy Comparison Report
- Experiment ID: `PS10STR_TREND__4DC97E78` | Strategy: `trend_following` | Period: `2026-07-01..2026-08-31`

| Policy | Trades | Skipped | Gross P&L (₹) | Tx+Slip Costs (₹) | Net P&L (₹) | Missed Win Opp. (₹) | Diff vs Base (₹) | Viability Status |
|---|---:|---:|---:|---:|---:|---:|---:|---|
| `POL_A_PS03_BASELINE` | 32 | 0 | ₹-4,818.50 | ₹8,286.33 | ₹-10,533.54 | ₹0.00 | ₹+0.00 | `UNPROFITABLE_EVEN_GROSS` |
| `POL_B_CONSERVATIVE_SLIPPAGE` | 32 | 0 | ₹-3,510.73 | ₹15,879.78 | ₹-9,182.61 | ₹0.00 | ₹+1,350.93 | `UNPROFITABLE_EVEN_GROSS` |
| `POL_C_PARTICIPATION_CAPPED` | 32 | 0 | ₹-4,818.50 | ₹8,286.33 | ₹-10,533.54 | ₹0.00 | ₹+0.00 | `UNPROFITABLE_EVEN_GROSS` |
| `POL_D_LIQUIDITY_AWARE` | 32 | 10 | ₹-10,295.09 | ₹8,278.19 | ₹-16,004.64 | ₹3,629.61 | ₹-5,471.10 | `UNPROFITABLE_EVEN_GROSS` |