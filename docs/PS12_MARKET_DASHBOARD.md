# PS-12 Market, Universe, Watchlist & Scanner Views

**Routes**: `Market & Universe`, `Watchlist & Scanner` | **APIs**: `GET /api/dashboard/market`, `/api/dashboard/watchlist`, `/api/dashboard/scanner`

- **Market Overview**: Reads `^NSEI` local EOD history via [`MarketDataService.get_benchmark_data()`](file:///C:/TRADING%20AGENT/backend/data_engine/data_service.py), computes live regime with [`MarketRegimeDetector`](file:///C:/TRADING%20AGENT/backend/watchlist/market_regime.py), overlays SMA 20 & SMA 50 on EOD close, reports constituent availability (`available_constituents / 50`), and audits `Stock.sector` coverage (highlighting missing sector metadata cleanly rather than fabricating classifications).
- **Watchlist & Scanner**: Reads persisted artifacts (`data/watchlists/latest_NIFTY_50.json` and `data/scans/latest_NIFTY_50.json`) without running heavy recomputation on page load, showing selected candidates, rejection counts, and composite scanner rankings.

