# PS-10 Execution Cost & Liquidity Robustness Report
- Experiment ID: `PS10ROB_TREND__EABCEDD9` | Strategy: `trend_following` | Period: `2026-07-01..2026-08-31`

| Scenario | Cost Mult | Slip bps | ADV Cap % | Gross P&L (₹) | Tx+Slip (₹) | Net P&L (₹) | Viability |
|---|---:|---:|---:|---:|---:|---:|---|
| `baseline_1x_5bps_5pct` | 1.0x | 5.0 | 5.0% | ₹-4,818.50 | ₹8,286.33 | ₹-10,533.54 | `UNPROFITABLE_EVEN_GROSS` |
| `stress_1.5x_7.5bps` | 1.5x | 7.5 | 5.0% | ₹2,569.40 | ₹12,433.79 | ₹-6,005.82 | `UNPROFITABLE_AFTER_COSTS` |
| `stress_2x_10bps` | 2.0x | 10.0 | 5.0% | ₹-7,149.52 | ₹16,461.12 | ₹-18,502.77 | `UNPROFITABLE_EVEN_GROSS` |
| `stress_3x_15bps` | 3.0x | 15.0 | 5.0% | ₹-9,440.23 | ₹24,472.84 | ₹-26,319.23 | `UNPROFITABLE_EVEN_GROSS` |
| `reduced_adv_1pct_cap` | 1.0x | 5.0 | 1.0% | ₹-4,818.50 | ₹8,286.33 | ₹-10,533.54 | `UNPROFITABLE_EVEN_GROSS` |
| `high_slip_30bps_delay` | 1.0x | 30.0 | 5.0% | ₹-17,353.40 | ₹20,909.09 | ₹-23,005.94 | `UNPROFITABLE_EVEN_GROSS` |