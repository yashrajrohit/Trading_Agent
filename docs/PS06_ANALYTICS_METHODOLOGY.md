# PS-06 — Analytics, Execution, P&L & R-Multiple Methodology

## 1. Average Fill Price
$$\text{Average Fill Price} = \frac{\sum (\text{Fill Quantity}_i \times \text{Fill Price}_i)}{\sum \text{Fill Quantity}_i}$$
Computed strictly over executed fills in PS-03 `paper_fills` (never dividing by unfilled requested order quantity).

## 2. Execution Slippage (Non-Look-Ahead)
Reference price precedence (must satisfy $\text{event\_timestamp} \le \text{execution\_timestamp}$, age $\le \text{max\_reference\_age\_seconds}$, valid non-stale status, and positive price):
1. PS-04 `ForwardMarketObservationRecord` at or before execution
2. `PaperFill.reference_price` (when `market_source` is not stale/missing/invalid)
3. Order `execution_metadata["reference_price"]` or initial `planned_entry`

Convention (+ = adverse slippage, − = price improvement):
- **BUY**: $\text{Slippage} = \text{Avg Fill} - \text{Reference}$
- **SELL**: $\text{Slippage} = \text{Reference} - \text{Avg Fill}$
- **BPS**: $\frac{\text{Slippage}}{\text{Reference}} \times 10000$

## 3. Trade-Level P&L & PS-03 Reconciliation Conservation
`TradePnLService` sequentially replays PS-03 fills identically to `PaperPortfolioManager`:
- Entry BUY fills accumulate `cost_pool` and `entry_fee_pool`.
- Exit SELL fills compute weighted-average entry cost basis and allocate pro-rata entry costs plus actual exit fees without double-counting.
- Open positions' `unrealized_pnl` is tracked separately from `net_realized_pnl` and never included in completed-trade statistics.
- **Exact Ledger Conservation Law**:
  $$\text{PS-03 account.realized\_pnl} = \sum \text{Journal net\_realized\_pnl} - \sum \text{Unclosed open-position entry costs} + \sum \text{Dividend credits}$$

## 4. Immutable R-Multiple
$$\text{R-Multiple} = \frac{\text{Net Realized P\&L}}{\text{Initial Planned Monetary Risk}}$$
Computed only for `CLOSED` trades where initial planned risk $> 0$. Missing, zero, or invalid planned risk produces `None` (`r_multiple_unavailable_reason` recorded; never substitutes another denominator).

## 5. Completed-Trade Performance & Profit Factor
- Win rate, gross profit/loss, expectancy, Profit Factor ($\frac{\text{Gross Profit}}{|\text{Gross Loss}|}$), streaks, and holding periods operate exclusively on `CLOSED` trades ordered deterministically by `exit_timestamp`.
- Zero losses report `profit_factor = None` (`UNDEFINED_ZERO_LOSSES`).
- Any completed trade count below `min_meaningful_sample_size` (default `20`) emits an explicit sample-size caution.

