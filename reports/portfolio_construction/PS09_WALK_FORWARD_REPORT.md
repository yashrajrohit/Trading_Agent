# PS-09 Walk-Forward & Untouched Holdout Report
- Experiment ID: `PS9WF_45EDAC5C06` | Span: `2025-11-01..2026-11-06` | Untouched Holdout: `2026-10-08..2026-11-06`

## Aggregate Out-of-Sample Fold Summary
| Optimizer | Mean Fold Return % | Worst Fold Max DD % | Mean Sharpe | Avg Turnover % | Total Costs (₹) |
|---|---:|---:|---:|---:|---:|
| `equal_weight` | -0.57% | 8.25% | -0.6491 | 43.37% | ₹7,201.83 |
| `volatility_adjusted` | -0.61% | 8.15% | -0.712 | 43.27% | ₹7,186.11 |
| `risk_parity` | -0.63% | 8.11% | -0.7504 | 43.32% | ₹7,194.16 |
| `mean_variance` | -0.42% | 7.94% | -0.4639 | 43.32% | ₹7,194.32 |
| `maximum_diversification` | -0.59% | 8.09% | -0.7448 | 43.30% | ₹7,191.08 |
| `constrained_risk_budgeting` | -0.63% | 8.11% | -0.7467 | 43.31% | ₹7,192.71 |

## Untouched Holdout Evaluation (`2026-10-08..2026-11-06`)
| Optimizer | Return % | Max DD % | Sharpe | Costs (₹) |
|---|---:|---:|---:|---:|
| `equal_weight` | +7.43% | 1.59% | 8.1259 | ₹823.32 |
| `volatility_adjusted` | +7.48% | 1.57% | 8.1678 | ₹823.54 |
| `risk_parity` | +6.77% | 1.78% | 7.375 | ₹823.67 |
| `mean_variance` | +6.80% | 1.70% | 7.3206 | ₹824.96 |
| `maximum_diversification` | +7.50% | 1.55% | 8.2192 | ₹822.11 |
| `constrained_risk_budgeting` | +6.76% | 1.78% | 7.3682 | ₹823.55 |