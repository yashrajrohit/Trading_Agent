# PS-06 — Known Limitations

1. **Long-Only PS-03 Support**: `MockBroker` and `PaperPortfolioManager` currently support long-only NSE cash equities. Episode grouping and slippage formulas are structured around BUY entry -> SELL exit cycles (`REQUIRES_REVIEW` is raised if an orphan SELL appears).
2. **PS-03 Single Position Row Per Symbol**: PS-03 maintains one upserted `paper_positions` row per `(account_id, symbol)`. Historical closed trade episodes retain immutable journal projections and events inside PS-06 tables rather than pointing to dedicated historical PS-03 closed-position IDs.
3. **Stop-Loss / Target Modifications on Open Holdings**: Because PS-03 `PaperOrder` modification events record broker order modifications (`ORDER_MODIFIED`), standalone mental/strategy stop adjustments not submitted as bracket/stop order modifications are only captured if added via manual journal annotations (`TradeAnnotationRecord`).
4. **Sample-Size Caution**: Early paper sessions (such as `paper_nifty50_default` in `SIGNAL_ONLY` mode) have zero or small executed sample sizes; statistical inference metrics require larger multi-regime histories.
5. **No Web API Endpoints Yet**: Services and CLI tasks are complete; REST API routes await introduction of a web framework into `requirements.txt`.

