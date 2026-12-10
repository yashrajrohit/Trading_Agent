# PS-12 REST API Reference (`/api/dashboard/*`)

All endpoints return a standard [`DashboardEnvelope`](file:///C:/TRADING%20AGENT/backend/dashboard/schemas.py) (`request_id`, `operating_mode="RESEARCH_ONLY"`, `platform_name`, `safety_flags`, `generated_at_utc`, `cache_meta`, `data`) and HTTP headers `X-Request-ID` & `X-Operating-Mode: RESEARCH_ONLY`. Only `GET` (and CORS `OPTIONS`) are enabled.

| Method | Endpoint | Query Params | Purpose |
| :--- | :--- | :--- | :--- |
| `GET` | `/api/dashboard/overview` | `refresh` | Executive summary, 8 KPIs, equity curve, PS-11 table, 14-subsystem health |
| `GET` | `/api/dashboard/market` | `limit_bars`, `refresh` | `^NSEI` EOD bars, regime, SMA20/SMA50, NIFTY 50 constituents & sectors |
| `GET` | `/api/dashboard/watchlist` | `refresh` | Latest Watchlist & Scanner rankings |
| `GET` | `/api/dashboard/scanner` | `refresh` | Alias for latest Watchlist & Scanner rankings |
| `GET` | `/api/dashboard/backtests` | `strategy`, `limit`, `offset` | Persisted historical backtest runs |
| `GET` | `/api/dashboard/backtests/{backtest_id}` | - | Single backtest equity curve, drawdown curve, bias warnings & fills |
| `GET` | `/api/dashboard/strategy-research` | `refresh` | PS-07 strategy versions, experiments, statistical/robustness/walk-forward results |
| `GET` | `/api/dashboard/paper-trading` | `refresh` | PS-03 read-only account, orders, fills, positions & reconciliations |
| `GET` | `/api/dashboard/portfolio` | `refresh` | Separated PS-05 paper snapshots & PS-09 construction runs |
| `GET` | `/api/dashboard/trade-journal` | `strategy`, `symbol`, `limit` | PS-06 trade journal episodes & analytics snapshots |
| `GET` | `/api/dashboard/execution-research` | `refresh` | PS-10 TCA, liquidity, impact & policy experiments (EOD-only flags) |
| `GET` | `/api/dashboard/news-events` | `symbol`, `limit` | PS-08 sources, timestamped articles, classified financial events & PS-08A studies |
| `GET` | `/api/dashboard/strategy-intelligence` | `refresh` | PS-11 rankings, correlation, regime analysis & A–I allocation comparison |
| `GET` | `/api/dashboard/experiments` | `subsystem`, `limit` | Cross-PS unified experiment index |
| `GET` | `/api/dashboard/experiments/compare` | `exp_a`, `exp_b` | Side-by-side comparison with compatibility warnings |
| `GET` | `/api/dashboard/search` | `q`, `limit` | Global search across experiments, NIFTY 50 stocks & reports |
| `GET` | `/api/dashboard/system/health` | `severity`, `subsystem`, `search`, `log_limit`, `persist` | SQLite WAL probe, freshness SLAs, background jobs & sanitized logs |
| `GET` | `/api/dashboard/system/logs` | `severity`, `subsystem`, `search`, `limit` | Redacted trailing log lines from `logs/market_data_engine.log` |
| `GET` | `/api/dashboard/reports` | `subsystem`, `fmt` | Index of authorized `.md`, `.json`, `.csv` report artifacts |
| `GET` | `/api/dashboard/reports/{report_id}` | `csv_page`, `csv_page_size` | Path-jailed safe preview (`403` on traversal/hidden files) |

