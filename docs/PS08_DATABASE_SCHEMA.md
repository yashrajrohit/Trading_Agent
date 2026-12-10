# PS-08 Database Schema Reference

All PS-08 ORM tables live in [`backend/database/models.py`](file:///C:/TRADING%20AGENT/backend/database/models.py) and are accessed through [`NewsIntelligenceRepository`](file:///C:/TRADING%20AGENT/backend/news_intelligence/repositories/news_repository.py).

| Table Name | ORM Class | Purpose & Key Invariants |
|---|---|---|
| `news_sources` | `NewsSourceRecord` | Registered providers, official tier, reliability score, historical range, circuit & health telemetry |
| `news_ingestion_runs` | `NewsIngestionRecord` | Per-run fetch/persist/duplicate/revision/failure counts and latency ms |
| `news_story_clusters` | `NewsStoryClusterRecord` | Groups syndicated/follow-up articles (`first_seen_at_utc`, `latest_seen_at_utc`, `article_count`) without deleting raw items |
| `news_articles` | `NewsArticleRecord` | Canonical URL, content/headline hashes, raw `exchdisstime_raw`, `an_dt_raw`, `rss_pubdate_raw`, immutable `first_seen_at_utc` & `available_at_utc`, `timestamp_precedence_rule` |
| `news_article_revisions` | `NewsArticleRevisionRecord` | Append-only revision history when a source edits/corrects an announcement (`revision_number`, `previous_content_hash`, `new_content_hash`) |
| `financial_events` | `FinancialEventRecord` | Structured normalized event (`primary_symbol`, `event_type`, `available_at_utc`, separate sentiment/importance/novelty/confidence columns) |
| `event_entities` | `EventEntityRecord` | Company/sector/macro/ambiguous/unknown resolution output + `review_required` flag |
| `event_classifications` | `EventClassificationRecord` | Versioned event classification history preserving method & model version |
| `event_sentiments` | `SentimentAnalysisRecord` | Versioned sentiment label, normalized score `[-1.0, +1.0]`, confidence & evidence |
| `event_importance_scores` | `EventImportanceRecord` | Versioned importance score (`0–100`), level (`LOW`/`MODERATE`/`HIGH`/`CRITICAL`/`UNKNOWN`), and factor breakdown JSON |
| `event_novelty_scores` | `EventNoveltyRecord` | Versioned novelty score (`0–100`) & classification independent of importance |
| `event_impact_studies` | `EventImpactRecord` | Post-event daily abnormal returns vs `^NSEI`, volume ratio, and data quality status |
| `news_research_datasets` | `NewsResearchDatasetRecord` | Deterministic PS-07 dataset manifests (`dataset_hash`, `eligibility_status`, `is_survivorship_bias_free`) |
| `news_reviews` | `NewsReviewRecord` | Append-only human review/correction history preserving original machine output separately |

