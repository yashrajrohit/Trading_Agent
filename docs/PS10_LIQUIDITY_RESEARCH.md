# PS-10 Liquidity Research & Capacity Methodology

## 1. Point-in-Time Liquidity Slicing
In [`LiquidityAnalyzer.evaluate_symbol`](file:///C:/TRADING AGENT/backend/execution_research/liquidity/liquidity_analyzer.py#L47-L100), daily OHLCV bars for each symbol are sliced strictly to `date <= as_of_date`, sorted chronologically, and trimmed to the most recent `adv_lookback_sessions` (default `20` sessions). Future trading sessions never enter historical execution assessments.

If the dataframe is missing, empty, lacks a `volume` column, has invalid close prices, or has zero reliable positive volume observations, the snapshot returns `LiquidityTier.INSUFFICIENT_DATA` with `EvidenceSourceType.UNAVAILABLE`.

---

## 2. Liquidity Tier Classification Thresholds
Configured in [`LiquiditySettings`](file:///C:/TRADING AGENT/backend/execution_research/config.py#L16-L23) using 20-day Average Daily Value (`ADV INR = ADV shares * last_close`):

| Tier | Condition (Daily ADV INR) |
| --- | --- |
| `HIGH_LIQUIDITY` | `>= ₹500,000,000` (`>= ₹50 Cr/day`) |
| `MODERATE_LIQUIDITY` | `>= ₹100,000,000` (`>= ₹10 Cr/day`) |
| `LOW_LIQUIDITY` | `>= ₹20,000,000` (`>= ₹2 Cr/day`) |
| `ILLIQUID` | `0 < ADV_INR < ₹20,000,000` |
| `INSUFFICIENT_DATA` | Missing/empty history or zero positive volume |

---

## 3. Participation Scenarios & Capacity Estimates
Default participation scenarios evaluated: `1.0%`, `2.0%`, `5.0%`, `10.0%`, `15.0%` of ADV, with `default_safe_participation_pct = 5.0%`.
For a target portfolio allocation weight or order notional:
- `1-Day Capacity (₹) = ADV_INR * safe_participation_rate`
- `5-Day Capacity (₹) = 5 * 1-Day Capacity`
- When an order notional exceeds `1-Day Capacity`, exit/entry horizon stretches across multiple sessions (`Days to Complete = Order Quantity / Max Daily Fill Cap`).

