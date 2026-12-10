# PS-10 Known Limitations & Non-Goals

## 1. Structural & Data Limitations
1. **Zero Observed Paper Fills at Baseline**: Because `paper_nifty50_default` runs in `SIGNAL_ONLY` mode (`0` paper orders/fills), empirical slippage calibration against live MockBroker fills cannot yet run (`calibration_eligible = False` until `>= 30` paper samples exist).
2. **EOD Bar Granularity**: Daily OHLCV cannot resolve opening-auction spikes, lunch-hour spread widening, or close-auction imbalances. All simulator fills operate at daily-bar resolution with `SIMULATED` provenance.
3. **Simulated Latency Only**: MockBroker's `simulated_latency_ms` reflects deterministic software config (`accepted_at` to `eligible_at`), not exchange-wire FIX/drop-copy round-trip latency (`real_exchange_latency_status = UNAVAILABLE`).
4. **No Shorting / Intraday Margin**: Aligned with PS-02/PS-03 NSE cash-delivery constraints, capacity and TCA models do not simulate intraday MIS leverage or short-selling borrow fees.
5. **Corporate Action Microstructure**: Extreme single-day volume anomalies on ex-dates or block deals can inflate simple 20-day mean ADV if unclipped (PS-10 mitigates partially via `min_20d_volume` and `INSUFFICIENT_DATA` guards).

## 2. Explicit Non-Goals
- PS-10 is strictly `operating_mode = "RESEARCH_ONLY"`.
- `allow_real_money = False`, `allow_broker_execution = False`, `allow_paper_execution = False`, `enable_production_suppression = False`.
- PS-10 **never** modifies PS-03 `PaperAccountRecord`, `PaperOrderRecord`, or `PaperFillRecord` rows, and never alters PS-06 `TradeJournalEntryRecord` rows.

