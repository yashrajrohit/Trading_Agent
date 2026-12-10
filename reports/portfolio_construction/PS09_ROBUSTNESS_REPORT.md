# PS-09 Portfolio Robustness Sensitivity Report
- Experiment ID: `PS9ROB_54B91FCC42` | Period: `2026-04-01..2026-11-06`

| Scenario | Optimizer | Return % | Max DD % | Sharpe | Turnover % | Fallbacks | Notes |
|---|---|---:|---:|---:|---:|---:|---|
| `base_ledoit_wolf_60d_5bps` | `equal_weight` | -1.79% | 14.00% | -0.8197 | 44.84% | 0 | costs=₹1064, slip=₹448 |
| `base_ledoit_wolf_60d_5bps` | `volatility_adjusted` | -1.68% | 13.96% | -0.7968 | 44.81% | 0 | costs=₹1063, slip=₹448 |
| `base_ledoit_wolf_60d_5bps` | `risk_parity` | -1.59% | 13.96% | -0.7763 | 44.81% | 0 | costs=₹1063, slip=₹448 |
| `base_ledoit_wolf_60d_5bps` | `mean_variance` | -4.25% | 12.11% | -1.4807 | 21.96% | 0 | costs=₹1942, slip=₹862 |
| `sample_cov_30d` | `equal_weight` | -1.79% | 14.00% | -0.8197 | 44.84% | 0 | costs=₹1064, slip=₹448 |
| `sample_cov_30d` | `volatility_adjusted` | -1.77% | 14.01% | -0.8163 | 44.78% | 0 | costs=₹1062, slip=₹448 |
| `sample_cov_30d` | `risk_parity` | -0.93% | 13.27% | -0.6552 | 44.82% | 0 | costs=₹1063, slip=₹448 |
| `sample_cov_30d` | `mean_variance` | -4.71% | 13.21% | -1.5006 | 25.25% | 0 | costs=₹1678, slip=₹740 |
| `high_slippage_25bps` | `equal_weight` | -1.97% | 14.02% | -0.8494 | 44.84% | 0 | costs=₹1064, slip=₹2242 |
| `high_slippage_25bps` | `volatility_adjusted` | -1.86% | 13.98% | -0.8263 | 44.81% | 0 | costs=₹1063, slip=₹2241 |
| `high_slippage_25bps` | `risk_parity` | -1.77% | 13.99% | -0.8056 | 44.81% | 0 | costs=₹1063, slip=₹2241 |
| `high_slippage_25bps` | `mean_variance` | -4.59% | 12.24% | -1.5495 | 21.95% | 0 | costs=₹1940, slip=₹4305 |
| `tight_caps_cash20_ind15` | `equal_weight` | +1.27% | 6.25% | -0.5872 | 18.11% | 0 | costs=₹2467, slip=₹1101 |
| `tight_caps_cash20_ind15` | `volatility_adjusted` | +1.02% | 6.46% | -0.6467 | 18.39% | 0 | costs=₹2503, slip=₹1117 |
| `tight_caps_cash20_ind15` | `risk_parity` | -2.06% | 9.47% | -1.121 | 21.60% | 0 | costs=₹1922, slip=₹854 |
| `tight_caps_cash20_ind15` | `mean_variance` | -0.84% | 8.21% | -1.2034 | 16.96% | 0 | costs=₹3046, slip=₹1362 |