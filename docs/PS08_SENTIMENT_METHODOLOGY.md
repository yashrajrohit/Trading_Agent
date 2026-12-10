# PS-08 Sentiment, Importance & Novelty Methodology

## 1. Strict Dimension Decoupling
PS-08 maintains four independent axes for every structured event:
- **Sentiment (`[-1.0, +1.0]`, `SentimentLabel`)**: Tone/favorability (`POSITIVE`, `NEGATIVE`, `NEUTRAL`, `MIXED`, `UNCERTAIN`) + expectation/negation caveats. Never directly triggers trades.
- **Importance (`0–100`, `ImportanceLevel`)**: Multi-factor score weighting event materiality, extracted monetary/percentage magnitudes, source reliability, entity specificity, and redundancy adjustment.
- **Novelty (`0–100`, `NoveltyLevel`)**: Cluster overlap (`NEW_EVENT`, `MATERIAL_UPDATE`, `MINOR_UPDATE`, `REPEATED_INFORMATION`) preventing repeated media syndication from inflating event counts.
- **Separate Confidence Fields**: Independent `entity_confidence`, `classification_confidence`, `sentiment.confidence`, `importance.confidence`, and `source_reliability`.

## 2. Three-Layer NLP Execution Order
1. **Layer 1 — Deterministic Pipeline (Always Default)**: Rule-based event taxonomy, financial-lexicon + negation window (`22 chars`), routine compliance neutrality (`NEUTRAL`), and ambiguous/empty-cue preservation (`UNCERTAIN`).
2. **Layer 2 — Optional Local Models (`local_nlp_enabled = False`)**: Disabled by default so zero large weights are downloaded automatically.
3. **Layer 3 — Untrusted LLM Interface (`llm_enabled = False`)**: [`UntrustedLLMProcessor`](file:///C:/TRADING%20AGENT/backend/news_intelligence/processing/llm_processor.py) quarantines article headlines/excerpts inside JSON `DATA ONLY` boundaries, validates strict JSON schema/taxonomy/bounds (`[-1, +1]`, `[0, 1]`), and rejects instruction-injection patterns via `LLMValidationError`.

