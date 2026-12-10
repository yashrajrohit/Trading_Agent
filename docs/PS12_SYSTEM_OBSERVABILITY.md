# PS-12 Data Quality, System Observability & Redacted Logs

**Route**: `Health & Logs` | **APIs**: `GET /api/dashboard/system/health`, `GET /api/dashboard/system/logs`

Implemented in [`SystemObservabilityService`](file:///C:/TRADING%20AGENT/backend/dashboard/observability/observability_service.py):
1. **Safe SQLite Probe**: Executes `SELECT 1`, `PRAGMA journal_mode`, `PRAGMA foreign_keys`, table count, DB/WAL byte sizes, and probe latency (in ms), surfacing a sanitized relative path (`data/market_data.db`).
2. **Freshness SLA Monitor**: Evaluates `NSE_EOD_OHLCV (^NSEI & NIFTY 50)` vs NSE trading calendar (`MarketSessionManager`), `PS04_FORWARD_MARKET_FEED`, and `PS08_NEWS_AND_NSE_DISCLOSURES` (`FRESH`, `NON_TRADING_PERIOD`, `DELAYED`, `STALE`, `UNAVAILABLE`).
3. **14-Subsystem Health Matrix**: Separates operational software status (`HEALTHY`, `DEGRADED`, `PARTIALLY_VERIFIED`, `RESEARCH_ONLY`) from `research_verdict`.
4. **Background Jobs Monitor**: Inspects latest `CollectionRun`, `FeedSessionRecord`, `NewsIngestionRecord`, `DisclosureBackfillJobRecord`, and `ForwardDisclosureCollectionRunRecord`.
5. **Bounded Tail Log Reader & Redaction**: Streams at most the trailing `4,000` lines of `logs/market_data_engine.log`, applies `redact_sensitive_text()` (scrubbing API keys/tokens/Bearer headers/passwords and `C:\Users\<user>` paths), and filters by `severity`, `subsystem`, or `search`.

