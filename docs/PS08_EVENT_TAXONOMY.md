# PS-08 Event Taxonomy & Entity Resolution Rules

## 1. Financial Event Taxonomy (`EventType`)
Implemented in [`event_classifier.py`](file:///C:/TRADING%20AGENT/backend/news_intelligence/classification/event_classifier.py):
- **Corporate Earnings**: `RESULTS_ANNOUNCEMENT`, `EARNINGS_BEAT`, `EARNINGS_MISS`, `REVENUE_GROWTH`, `PROFIT_DECLINE`, `MARGIN_CHANGE`, `GUIDANCE_CHANGE`, `EARNINGS_CALL`.
- **Corporate Actions**: `DIVIDEND`, `BONUS_ISSUE`, `STOCK_SPLIT`, `BUYBACK`, `RIGHTS_ISSUE`, `MERGER`, `ACQUISITION`, `DEMERGER`, `SPINOFF`.
- **Business Operations**: `LARGE_ORDER`, `ORDER_CANCELLATION`, `CONTRACT_WIN`, `CONTRACT_LOSS`, `CAPACITY_EXPANSION`, `CAPACITY_SHUTDOWN`, `NEW_PRODUCT`, `BUSINESS_EXPANSION`, `BUSINESS_EXIT`.
- **Management & Governance**: `CEO_CHANGE`, `CFO_CHANGE`, `MANAGEMENT_CHANGE`, `BOARD_CHANGE`, `PROMOTER_CHANGE`.
- **Legal & Regulatory**: `REGULATORY_APPROVAL`, `REGULATORY_PENALTY`, `LEGAL_DISPUTE`, `INVESTIGATION`, `COMPLIANCE_EVENT`, `LICENSE_APPROVAL`, `LICENSE_REVOKED`.
- **Capital & Financial**: `DEBT_CHANGE`, `FUNDRAISING`, `CREDIT_RATING_CHANGE`, `DEFAULT`, `INSOLVENCY`, `ASSET_SALE`.
- **Market / Macro**: `RBI_POLICY`, `INFLATION_RELEASE`, `GDP_RELEASE`, `BUDGET_EVENT`, `GOVERNMENT_POLICY`, `GLOBAL_MARKET_EVENT`, `COMMODITY_PRICE_EVENT`, `CURRENCY_EVENT`.
- **Other / Unforced Fallback**: `ANALYST_UPGRADE`, `ANALYST_DOWNGRADE`, `BROKERAGE_REPORT`, `MARKET_COMMENTARY`, `RUMOR`, `UNKNOWN_EVENT` (`Pending Review`).

## 2. Entity Resolution Hierarchy (`EntityMatcher`)
1. Exact official ISIN lookup against PS-02 `stocks` + NIFTY 50 snapshot (`confidence = 0.99`).
2. Authoritative source symbol hint (verified against official NSE symbol or ticker metadata).
3. Company full legal name or curated unambiguous alias match (`confidence = 0.92`).
4. **Common-Word Ambiguity Guard** (`BEL`, `TITAN`, `TRENT`, `ITC`, `NTPC`, `LT`, `ONGC`, `BPCL`, `CIPLA`, `TCS`): Lowercase English occurrences (e.g., `"tech titan"`) resolve to **`EntityType.AMBIGUOUS_ENTITY`** (`review_required = True`) with candidate symbols preserved rather than falsely tagging `TITAN.NS`.
5. Macro / Regulator feeds (`SEBI`, `RBI`, `repo rate`, `CPI`, `GDP`) -> `MARKET_WIDE`.
6. Unmatched disclosures -> `UNKNOWN_ENTITY` (`review_required = True`).

