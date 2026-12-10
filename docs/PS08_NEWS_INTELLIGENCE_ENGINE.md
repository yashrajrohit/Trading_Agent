# PS-08 — News, Events & Sentiment Intelligence Engine

## 1. Purpose
PS-08 transforms official NSE corporate disclosures, regulator RSS feeds, financial media summaries, and supplemental rolling market news into **structured, point-in-time timestamped, traceable, and research-ready financial intelligence**.

## 2. Core Design Guarantees
1. **Strict Separation of Dimensions**: Never conflates **Event Type**, **Sentiment** (`POSITIVE`/`NEGATIVE`/`NEUTRAL`/`MIXED`/`UNCERTAIN`), **Event Importance** (`0–100`), **Novelty** (`0–100`), **Expected Direction**, and **Actual Market Reaction**.
2. **Documented Timestamp Precedence & Revision Preservation**: Preserves raw `exchdisstime`, `an_dt`, `rss_pubdate`, `ingested_at`, and conservative `available_at` across UTC and Asia/Kolkata; revised announcements create append-only `NewsArticleRevisionRecord` entries without rewriting historical decision-time visibility.
3. **Deterministic-First 3-Layer NLP**: Always runs deterministic entity/taxonomy/lexicon/figure extraction locally with zero external API keys. Local neural models and external LLM adapters remain disabled unless explicitly enabled, treating both article content and LLM responses as untrusted.
4. **Honest Historical Coverage Boundaries**: Historical event studies (2021–2026) rely exclusively on verified NSE Corporate Announcements; requests for unarchived multi-year historical financial media sentiment return `DatasetEligibilityStatus.INELIGIBLE`.
5. **PS-02 / PS-03 Safety**: Strategy and paper-trading integrations default to disabled (`ps02_enabled=False`, `ps03_enabled=False`, `real_money_enabled=False`) and can never bypass `RiskService` or auto-execute real orders.

## 3. CLI Usage
```bash
python main.py --task news-source-registry
python main.py --task news-ingest
python main.py --task news-ingest-nse --historical --symbol RELIANCE --start-date 2026-07-01 --end-date 2026-08-31
python main.py --task news-ingest-rss
python main.py --task news-ingest-symbol --symbol RELIANCE
python main.py --task news-process-pending
python main.py --task news-company-intelligence --symbol RELIANCE.NS
python main.py --task news-market-intelligence
python main.py --task news-event-impact --event-id <EVENT_ID>
python main.py --task news-research-dataset --start-date 2026-07-01 --end-date 2026-08-31
python main.py --task news-source-health
python main.py --task news-report

# Standalone batch pipeline runner
python scripts/run_news_intelligence.py --symbol RELIANCE --historical --start-date 2026-07-01 --end-date 2026-08-31 --export
```

