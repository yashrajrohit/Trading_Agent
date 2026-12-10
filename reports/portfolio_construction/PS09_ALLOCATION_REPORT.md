# PS-09 Portfolio Capital Allocation Report
- Allocation Run ID: `PCALLOC_82B9DA82AB` | Mode: `RESEARCH_ONLY` | Date: `2026-11-06`
- Optimizer: `equal_weight` | Status: **`CONVERGED`** | Fallback Used: `False`
- Total Capital: ₹1,000,000.00 | Invested: ₹941,897.10 | Cash Reserve: ₹56,514.66 (5.65%)
- Est. Transaction Costs: ₹1,117.30 | Est. Slippage: ₹470.94 | Aggregate Stop-Loss Risk: ₹47,094.44
- Config Hash: `6432c783e3fc7e2a` | Dataset Hash: `ebaa6b48d4589fff`

## Position Allocations
| Symbol | Strategy | Industry | Target % | Actual % | Price (₹) | Shares | Value (₹) | SL Risk (₹) | Risk Share % |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|
| `ADANIPORTS.NS` | `ps09_pit_universe_screen` | `Services` | 9.50% | 9.49% | 1936.60 | 49 | 94,893.40 | 4,744.67 | 10.56% |
| `BHARTIARTL.NS` | `ps09_pit_universe_screen` | `Telecommunication` | 9.50% | 9.48% | 2107.20 | 45 | 94,824.00 | 4,741.20 | 11.74% |
| `DRREDDY.NS` | `ps09_pit_universe_screen` | `Healthcare` | 9.50% | 9.47% | 1373.00 | 69 | 94,737.00 | 4,736.85 | 7.06% |
| `HCLTECH.NS` | `ps09_pit_universe_screen` | `Information Technology` | 9.50% | 9.36% | 1440.00 | 65 | 93,600.00 | 4,680.00 | 11.23% |
| `HDFCBANK.NS` | `ps09_pit_universe_screen` | `Financial Services` | 9.50% | 9.46% | 788.25 | 120 | 94,590.00 | 4,729.20 | 10.59% |
| `ICICIBANK.NS` | `ps09_pit_universe_screen` | `Financial Services` | 9.50% | 9.43% | 1571.20 | 60 | 94,272.00 | 4,713.60 | 8.04% |
| `INFY.NS` | `ps09_pit_universe_screen` | `Information Technology` | 9.50% | 9.45% | 1181.40 | 80 | 94,512.00 | 4,725.60 | 11.20% |
| `LT.NS` | `ps09_pit_universe_screen` | `Construction` | 9.50% | 9.47% | 4117.70 | 23 | 94,707.10 | 4,735.24 | 7.48% |
| `M&M.NS` | `ps09_pit_universe_screen` | `Automobile and Auto Components` | 9.50% | 9.20% | 3287.20 | 28 | 92,041.60 | 4,602.08 | 11.91% |
| `RELIANCE.NS` | `ps09_pit_universe_screen` | `Oil, Gas & Consumable Fuels` | 9.50% | 9.37% | 1320.00 | 71 | 93,720.00 | 4,686.00 | 10.21% |

## Constraint Checks
- [PASS] `long_only` (HARD): All weights >= 0
- [PASS] `max_invested_capital_pct` (HARD): Invested=94.19% vs max 95.00%
- [PASS] `min_cash_reserve_pct` (HARD): Cash=5.81% vs min 5.00%
- [PASS] `max_single_stock_weight_pct` (HARD): Max stock=9.49% vs cap 10.00%
- [PASS] `max_holdings` (HARD): Holdings=10 vs max 10
- [PASS] `restricted_and_invalid_data` (HARD): Clean
- [PASS] `max_industry_weight_pct` (HARD): Max industry=18.89% vs cap 20.00%
- [PASS] `max_sector_weight_pct` (HARD): Max sector=18.89% (missing_sector_positions=6)
- [PASS] `max_strategy_weight_pct` (HARD): Max strategy=94.19% vs cap 100.00%