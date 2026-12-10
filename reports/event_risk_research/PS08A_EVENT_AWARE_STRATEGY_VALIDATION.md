# PS-08A Event-Aware Strategy Validation Report
- Experiment ID: `EAEXP_TREND__C06F8343` | Mode: `SINGLE_COMPARISON`
- Strategy: `trend_following` (`SVER_TREND_FO_76BACD05A9`) vs Policy: `POL_F_COMBINED_RISK` (`7bdcb151169fda55`)
- Period: `2026-06-15`..`2026-08-31` | Eligibility: `ELIGIBLE_WITH_LIMITATIONS`
- **Acceptance Classification**: **`REJECTED_NEGATIVE_IMPACT`**

## Baseline vs Event-Aware Comparison
| Metric | Baseline (Control) | Event-Aware | Difference |
|---|---:|---:|---:|
| Total Trades | 32 | 36 | +4 |
| Net P&L (INR) | ₹-10,533.54 | ₹-36,606.28 | ₹-26,072.74 |
| Return % | -1.05% | -3.66% | -2.61% |
| Max Drawdown % | 3.19% | 4.08% | +0.89% |
| Sharpe Ratio | -1.355 | -3.193 | -1.838 |
| Transaction + Slippage Costs | ₹8,286.33 | ₹8,708.74 | ₹+422.41 |

## Skipped Trade Opportunity Cost
- Entry Plans Blocked: `3` | Matched Baseline Counterparts: `2`
- Avoided Losing Trades: `1` (`₹5,562.12` saved)
- Missed Winning Trades: `1` (`₹6,354.20` missed)
- Net Counterfactual Benefit: `₹-792.08`

## Acceptance Rationale
- Event policy reduced Net P&L by ₹-26,072.74 without drawdown improvement.