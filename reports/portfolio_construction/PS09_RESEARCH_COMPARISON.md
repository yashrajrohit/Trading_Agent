# PS-09 Portfolio Allocator Comparison Report
- Experiment ID: `PS9RES_5545725600` | Period: `2025-11-01..2026-11-06` | Capital: ₹1,000,000.00 | Survivorship-Clean: `True`

| Optimizer | Return % | CAGR % | Ann Vol % | Sharpe | Max DD % | Avg Turnover % | Avg Cash % | Costs (₹) | Excess vs EW % | Fallbacks |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `equal_weight` | -3.59% | -3.6295 | 6.8098 | -1.3922 | 9.90% | 15.38% | 54.25% | ₹4,042.58 | +0.00% | 0 |
| `volatility_adjusted` | -4.83% | -4.8875 | 8.5682 | -1.2446 | 11.47% | 16.16% | 46.59% | ₹3,494.30 | -1.24% | 0 |
| `risk_parity` | -4.84% | -4.8945 | 7.7945 | -1.3773 | 11.32% | 15.81% | 48.77% | ₹3,769.88 | -1.25% | 0 |
| `mean_variance` | -3.61% | -3.6526 | 13.0181 | -0.6829 | 13.42% | 20.35% | 19.79% | ₹2,231.74 | -0.02% | 0 |
| `maximum_diversification` | -5.82% | -5.8848 | 13.0543 | -0.8609 | 14.50% | 20.51% | 19.67% | ₹2,225.64 | -2.23% | 0 |
| `constrained_risk_budgeting` | -4.77% | -4.83 | 7.8004 | -1.3674 | 11.27% | 15.83% | 48.85% | ₹3,775.14 | -1.19% | 0 |

## Limitations
- Research simulation uses daily OHLCV bars; intraday fill dynamics are approximated by configured slippage.