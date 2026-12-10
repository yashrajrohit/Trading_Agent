# PS-08 Architecture Overview

## Package Structure (`backend/news_intelligence/`)
```text
backend/news_intelligence/
├── __init__.py                        # Public PS-08 exports
├── config.py                          # NewsIntelligenceConfig + verified FeedSourceConfig defaults
├── enums.py                           # EventType, SentimentLabel, ImportanceLevel, NoveltyLevel, EntityType, etc.
├── exceptions.py                      # ProviderUnavailableError, RateLimitExceededError, LLMValidationError
├── schemas.py                         # Pydantic v2 schemas for RawNewsItem, NormalizedArticle, StructuredFinancialEvent, etc.
├── utils/
│   ├── hashing.py                     # canonical_hash(), text_sha256()
│   └── rate_limit.py                  # Thread-safe ProviderRateLimiter
├── ingestion/
│   ├── base_provider.py               # BaseNewsProvider contract + circuit breaker + rate limit guard
│   ├── nse_provider.py                # NSEAnnouncementsProvider (JSON API + from_date/to_date historical)
│   ├── rss_provider.py                # ConfigurableRSSProvider (XML/Atom parser, zero full-HTML scraping)
│   ├── yfinance_news_provider.py      # YFinanceNewsProvider (rolling supplemental <=10/ticker feed)
│   ├── licensed_provider.py           # LicensedNewsProviderStub (disabled commercial contract)
│   ├── provider_registry.py           # NewsProviderRegistry
│   └── ingestion_service.py           # NewsIngestionService (partial-batch fault isolation, retries)
├── normalization/
│   ├── timestamp_normalizer.py        # Documented exchdisstime > an_dt > rss_pubdate > ingested_at precedence
│   ├── url_normalizer.py              # Tracking parameter stripping & URL sanitization
│   ├── text_normalizer.py             # HTML unescaping, Unicode NFKC, whitespace normalization
│   └── article_normalizer.py          # RawNewsItem -> NormalizedArticle + FinancialFigureExtractor
├── deduplication/
│   ├── exact_dedup.py                 # Exact URL/provider/content-hash dedup & revision detection
│   ├── near_duplicate.py              # Token-shingle Jaccard overlap detector
│   └── story_clustering.py            # Time/symbol/similarity clustering without deleting sources
├── entity_resolution/
│   ├── company_registry.py            # Reuses PS-02 Stock table + BUNDLED_NIFTY50_CONSTITUENTS + aliases
│   └── entity_matcher.py              # Multi-tier ISIN/symbol/name resolver + common-word ambiguity guard
├── classification/
│   ├── event_classifier.py            # FinancialEventClassifier (taxonomy rules + evidence spans)
│   └── sentiment_classifier.py        # DeterministicSentimentAnalyzer (lexicon + negation + caveat awareness)
├── scoring/
│   ├── event_importance.py            # Multi-factor EventImportanceService (0-100 + itemized factors)
│   └── novelty_scoring.py             # Cluster-overlap EventNoveltyService (0-100)
├── processing/
│   ├── extraction_service.py          # Regex + unit/currency/period FinancialFigureExtractor
│   ├── llm_processor.py               # UntrustedLLMProcessor (disabled by default; injection & schema guard)
│   └── processing_pipeline.py         # End-to-end deterministic-first processing orchestrator
├── impact_analysis/
│   └── event_impact_service.py        # Benchmark-relative daily event studies via MarketDataService
├── services/
│   ├── intelligence_service.py        # Master NewsIntelligenceService facade
│   ├── research_dataset_service.py    # PS-07 point-in-time dataset & manifest builder
│   └── integration_service.py         # Read-only PS-02/PS-03/PS-04/PS-06 safe adapters
├── repositories/
│   └── news_repository.py             # Atomic SQLAlchemy persistence across 14 PS-08 tables
└── reporting/
    └── news_report.py                 # JSON, Markdown, CSV report writer
```

