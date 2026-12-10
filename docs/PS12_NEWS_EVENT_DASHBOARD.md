# PS-12 News Intelligence & Event-Risk Research View (PS-08 / PS-08A)

**Route**: `News & Event Risk` | **API**: `GET /api/dashboard/news-events`

Reads `NewsSourceRecord`, `NewsArticleRecord`, `FinancialEventRecord`, `EventClassificationRecord`, `SentimentAnalysisRecord`, `DisclosureBackfillJobRecord`, `EventImpactRecord`, `EventStudyExperimentRecord`, and `EventAwareStrategyExperimentRecord`. Supports symbol filtering (`?symbol=TCS`) and displays source health, reliability scores, timestamp quality, and point-in-time `available_at_utc`.

