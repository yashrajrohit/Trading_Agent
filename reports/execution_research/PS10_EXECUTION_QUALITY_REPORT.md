# PS-10 Execution Data Quality Report
- Audit ID: `PS10DQ_CB1C9751AD` | Scope: `ps03=paper_nifty50_default+ps02_sim=True`
- Total Orders Inspected: `500` (Observed PS-03: `0`, Simulated PS-02: `500`)
- Total Fills: `500` | Missing L1/L2 Microstructure: `True`
- Valid: `0` | Valid w/ Limitations: `500` | Incomplete: `0` | Invalid: `0`

## Limitations & Provenance Notes
- L1 bid/ask spreads, L2 order-book depth, tick-by-tick prints & true intraday VWAP/TWAP are UNAVAILABLE.
- PS-03 paper account 'paper_nifty50_default' has 0 orders (SIGNAL_ONLY mode); simulated PS-02 records analyzed separately under SIMULATED provenance.