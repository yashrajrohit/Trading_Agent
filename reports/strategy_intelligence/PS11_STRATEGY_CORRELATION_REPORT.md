# PS-11 Strategy Correlation & Diversification Report
- Correlation ID: `PS11COR_11BA0F7B62` | As-Of: `2026-10-30` | Lookback: `120` sessions
- Active Strategies: `['breakout', 'momentum', 'pullback', 'trend_following']` | Excluded Inactive: `['mean_reversion']`
- Effective N: `4.0` | Diversification Ratio: `1.2332` | Stress Breakdown: `False`

| Strategy A | Strategy B | Pearson | Spearman | Roll Std | Stress Corr | Overlap |
|---|---|---:|---:|---:|---:|---:|
| `breakout` | `momentum` | 0.5207 | 0.4586 | 0.2501 | 0.3657 | 120 |
| `breakout` | `pullback` | 0.5724 | 0.4388 | 0.3305 | 0.2299 | 120 |
| `breakout` | `trend_following` | 0.5091 | 0.4953 | 0.2347 | 0.3012 | 120 |
| `momentum` | `pullback` | 0.4687 | 0.4567 | 0.1774 | 0.2899 | 120 |
| `momentum` | `trend_following` | 0.6149 | 0.5401 | 0.24 | 0.5569 | 120 |
| `pullback` | `trend_following` | 0.5808 | 0.4414 | 0.2526 | 0.3647 | 120 |
