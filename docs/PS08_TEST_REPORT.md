# PS-08 Test & Live Verification Report

## 1. Automated Unit & Offline Regression Suite
Command executed after final code edit (`event_classifier.py` statutory/earnings precision rules):
```bash
python -m pytest tests/ -v -m "not integration"
```
Result: **`140 passed, 4 deselected`** (marker filter excluding live network integration tests) in **`13.72s`** — **`0 failed`**, **`0 skipped`**.

### Dedicated PS-08 Test Modules (4/4 Passed)
- [`tests/test_news_intelligence_core_and_nlp.py`](file:///C:/TRADING%20AGENT/tests/test_news_intelligence_core_and_nlp.py):
  - `test_source_registry_defaults_and_circuit_breaker` — **PASSED** (verifies exclusion of stale Moneycontrol RSS, disabled LLM/auto-execution defaults, circuit breaker trip, RSS XML normalization, HTML stripping, and URL tracking param stripping).
  - `test_timestamp_precedence_future_guard_and_revision_preservation` — **PASSED** (verifies `EXCHDISSTIME` -> UTC/IST accuracy, append-only `news_article_revisions` without modifying original `first_seen_at_utc`/`available_at_utc`, future-dated `FUTURE_TIMESTAMP_ANOMALY` guard, and `INVALID` empty-headline flagging).
  - `test_entity_resolution_dedup_clustering_classification_sentiment_and_llm_guard` — **PASSED** (verifies ambiguous lowercase `"titan"` -> `AMBIGUOUS_ENTITY`, RBI macro -> `MARKET_WIDE`, `REPEATED_INFORMATION` clustering novelty reduction, and strict rejection of out-of-bounds/invalid/prompt-injected LLM payloads).
- [`tests/test_news_intelligence_impact_and_integration.py`](file:///C:/TRADING%20AGENT/tests/test_news_intelligence_impact_and_integration.py):
  - `test_event_impact_no_lookahead_dataset_review_and_account_isolation` — **PASSED** (verifies post-`15:30 IST` close event-study anchor alignment on `RELIANCE.NS` vs `^NSEI`, strict `available_at_utc <= decision_timestamp_utc` isolation, deterministic `dataset_hash`, explicit `INELIGIBLE` rejection for unarchived historical media queries, append-only human reviews, and zero mutation of PS-02 `BacktestRunRecord` / PS-03 `MockBroker` accounts).

---

## 2. Live Real-Source Ingestion & End-to-End Smoke Results
Executed against authorized live exchange/RSS/Yahoo endpoints and stored `data/market_data.db` (`PS08_SMOKE_COMPLETE in 5.0s`):

| Verification Area | Target / Command | Observed Result |
|---|---|---|
| **Protected State Before/After** | `BacktestRunRecord` & `paper_nifty50_default` | `10` backtests -> `10`; `1` paper account (`PACC_papernif_6575AC`, `₹1,000,000.0`, `0` orders) -> unchanged |
| **Registered Sources** | `python main.py --task news-source-registry` | `11` verified active providers synced cleanly (`nse_corporate_announcements`, 4 NSE XML feeds, `sebi_rss`, `rbi_rss`, `et_markets_rss`, `livemint_markets_rss`, `bs_markets_rss`, `yfinance_rolling_news`) |
| **Historical Official NSE** | `RELIANCE` (`2026-07-01..2026-08-31`) | `26` fetched, `26` persisted, `0` failed, latency `547.77ms`, `TimestampQuality.HIGH` |
| **Live Latest Feeds** | NSE Latest + 5 RSS Feeds + `yfinance.news` (`RELIANCE.NS`) | NSE `15` fetched/`15` persisted (`104.31ms`); SEBI `15`, RBI `10`, ET `15`, Livemint `15`, Business Standard `15` (`0` errors); yfinance `10` fetched (`9` persisted, `1` duplicate, `610.88ms`) |
| **Event & Impact Study** | `RELIANCE.NS` `EVT_61F5AC80B8E1D0` vs `^NSEI` | Valid daily windows (`2026-08-28` anchor): `1D` abnormal `-0.383%`, `3D` `+3.1084%`, `5D` `+3.8692%`, `10D` `+0.9241%`, `volume_change_ratio = 3.962` |
| **PS-07 Dataset Manifest** | `NDS_20260701_20260831_D2A8CF46` (`news-research-dataset`) | `ELIGIBLE`, `26` official NSE events, `missing_ohlcv_events=0`, deterministic `dataset_hash = d2a8cf46a28ee712` (`2023` media-history query rejected cleanly as `INELIGIBLE`) |
| **CLI End-to-End** | `news-research-dataset`, `news-source-health`, `news-market-intelligence`, `scripts/run_news_intelligence.py --export` | All exited `0`; exported JSON, Markdown & CSV bundles into `reports/news_intelligence/` |

