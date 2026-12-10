# PS-08 Data Sources, Verification & Legal Policy

## 1. Empirically Verified Active Sources
Every default source below was verified live via polite `HTTP GET` (zero cookie/anti-bot bypass):

| Source ID | Provider / Endpoint | Tier | Verified Status & Depth | Licensing & Ingestion Scope |
|---|---|---|---|---|
| `nse_corporate_announcements` | `https://www.nseindia.com/api/corporate-announcements?index=equities` | `OFFICIAL` | **HTTP 200**, verified history back to **2021-11-08** (`from_date`/`to_date`) | Official exchange metadata, `an_dt`, `exchdisstime`, ISIN & PDF link metadata only; rate-limited `<= 15 req/min` |
| `nse_rss_online` | `nsearchives.nseindia.com/content/RSS/Online_announcements.xml` | `OFFICIAL` | **HTTP 200** (~1,182 rolling recent items) | Rolling official feed & PDF links |
| `nse_rss_corp_action` | `nsearchives.nseindia.com/content/RSS/Corporate_action.xml` | `OFFICIAL` | **HTTP 200** (58 items) | Corporate actions RSS |
| `nse_rss_board_meetings` | `nsearchives.nseindia.com/content/RSS/Board_Meetings.xml` | `OFFICIAL` | **HTTP 200** (116 items) | Board meetings RSS |
| `nse_rss_financial_results` | `nsearchives.nseindia.com/content/RSS/Financial_Results.xml` | `OFFICIAL` | **HTTP 200** | Financial results RSS |
| `sebi_rss` | `https://www.sebi.gov.in/sebirss.xml` | `OFFICIAL` | **HTTP 200** (30 items) | Official regulator enforcement/circulars RSS |
| `rbi_rss` | `https://www.rbi.org.in/pressreleases_rss.xml` | `OFFICIAL` | **HTTP 200** (10 items) | Macro/monetary press releases RSS |
| `et_markets_rss` | `economictimes.indiatimes.com/markets/stocks/rssfeeds/2146842.cms` | `SECONDARY` | **HTTP 200** (50 same-day items) | **Headline + RSS excerpt + canonical URL only** (no HTML scraping) |
| `livemint_markets_rss` | `livemint.com/rss/markets` | `SECONDARY` | **HTTP 200** (35 same-day items) | Headline + RSS excerpt + URL only |
| `bs_markets_rss` | `business-standard.com/rss/markets-106.rss` | `SECONDARY` | **HTTP 200** (35 recent items) | Headline + RSS excerpt + URL only |
| `yfinance_rolling_news` | `yf.Ticker("<SYM>.NS").news` | `SECONDARY` | Working (~10 items/ticker cap, ~2–7 weeks) | Supplemental rolling forward research feed only |

## 2. Explicitly Excluded Sources
- **Moneycontrol Business RSS** (`https://www.moneycontrol.com/rss/business.xml`): Verified **stale since `Tue, 23 Apr 2024`** (>2.5 years old) and intentionally excluded from active defaults.
- **Commercial Licensed APIs** (`LicensedNewsProviderStub`): Present purely as an unconfigured disabled interface (`licensed_news_enabled=False`) so no unauthorized subscriptions or scraping occur.

