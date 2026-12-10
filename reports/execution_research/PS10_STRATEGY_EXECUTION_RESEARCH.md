# PS-10 Strategy Execution Research & Cost Stress Report
- Experiment ID: `PS10STR_TREND__4DC97E78` | Strategy: `trend_following` | Period: `2026-07-01..2026-08-31`

| Policy | Trades | Skipped | Gross P&L (₹) | Tx+Slip Costs (₹) | Net P&L (₹) | Missed Win Opp. (₹) | Diff vs Base (₹) | Viability Status |
|---|---:|---:|---:|---:|---:|---:|---:|---|
| `POL_A_PS03_BASELINE` | 32 | 0 | ₹-4,818.50 | ₹8,286.33 | ₹-10,533.54 | ₹0.00 | ₹+0.00 | `UNPROFITABLE_EVEN_GROSS` |
| `POL_B_CONSERVATIVE_SLIPPAGE` | 32 | 0 | ₹-3,510.73 | ₹15,879.78 | ₹-9,182.61 | ₹0.00 | ₹+1,350.93 | `UNPROFITABLE_EVEN_GROSS` |
| `POL_C_PARTICIPATION_CAPPED` | 32 | 0 | ₹-4,818.50 | ₹8,286.33 | ₹-10,533.54 | ₹0.00 | ₹+0.00 | `UNPROFITABLE_EVEN_GROSS` |
| `POL_D_LIQUIDITY_AWARE` | 32 | 10 | ₹-10,295.09 | ₹8,278.19 | ₹-16,004.64 | ₹3,629.61 | ₹-5,471.10 | `UNPROFITABLE_EVEN_GROSS` |

## Cost & Slippage Multiplier Stress (`1x / 1.5x / 2x / 3x`)
| Multiplier | Slippage bps | Trades | Gross P&L (₹) | Costs+Slip (₹) | Net P&L (₹) | Sharpe | Viability |
|---:|---:|---:|---:|---:|---:|---:|---|
| 1.0x | 5.0 | 32 | ₹-4,818.50 | ₹8,286.33 | ₹-10,533.54 | -1.342 | `UNPROFITABLE_EVEN_GROSS` |
| 1.5x | 7.5 | 31 | ₹2,569.40 | ₹12,433.79 | ₹-6,005.82 | -1.075 | `UNPROFITABLE_AFTER_COSTS` |
| 2.0x | 10.0 | 32 | ₹-7,149.52 | ₹16,461.12 | ₹-18,502.77 | -1.865 | `UNPROFITABLE_EVEN_GROSS` |
| 3.0x | 15.0 | 33 | ₹-9,440.23 | ₹24,472.84 | ₹-26,319.23 | -2.361 | `UNPROFITABLE_EVEN_GROSS` |