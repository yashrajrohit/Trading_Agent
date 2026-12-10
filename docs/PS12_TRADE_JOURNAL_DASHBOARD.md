# PS-12 Trade Journal & Attribution View (PS-06)

**Route**: `Trade Journal` | **API**: `GET /api/dashboard/trade-journal`

Reads `TradeJournalRecord` and `TradeAnalyticsRecord` with optional `strategy` and `symbol` filters. When `paper_nifty50_default` runs in `SIGNAL_ONLY` mode (`0` fills), PS-12 honestly displays `0` journal episodes alongside available analytics snapshots without synthesizing backtest fills as paper trades.

