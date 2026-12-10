# PS-08 Known Limitations & Honest Disclaimers

1. **Historical Financial Media News Unavailability**:
   - Verified empirically during Pre-Build Task 2: RSS feeds (`ET`, `Livemint`, `Business Standard`, `SEBI`, `RBI`, `NSE XML`) contain only recent rolling items (hours to ~5 days), and `yfinance.Ticker.news` caps at 10 recent items per ticker (~2–7 weeks). Multi-year historical research (2021–2026) relies strictly on **NSE Official Corporate Announcements** (`nse_corporate_announcements`); demanding unarchived historical media sentiment marks datasets `INELIGIBLE`.
2. **Stale Third-Party Feeds Excluded**:
   - Live probing showed `https://www.moneycontrol.com/rss/business.xml` stalled at `Tue, 23 Apr 2024`; it is excluded from active defaults.
3. **Copyright & Full-Text Boundary**:
   - Secondary media RSS items store headline, permitted summary excerpt, and canonical URL only; PDF/HTML scraping of full copyrighted articles is intentionally omitted. Attachment PDF bodies on NSE announcements are likewise not parsed inline yet.
4. **Rule-Based Deterministic NLP Boundaries**:
   - Generic NSE filing categories (e.g., `"Updates"`) without clear structural terms deliberately classify as `UNKNOWN_EVENT` (`PENDING_REVIEW`) rather than forcing false precision; human review (`submit_review`) or explicitly enabled external LLMs are required for complex qualitative disclosures.
5. **Daily OHLCV Event-Study Precision**:
   - Event impact metrics reuse local daily OHLCV bars and `^NSEI`; intraday minute-by-minute reaction ticks after announcement timestamps (`exchdisstime`) cannot be measured from daily bars, and post-event abnormal return reflects co-movement rather than proven causality.
6. **Historical NIFTY 50 Survivorship**:
   - Pre-2025 index memberships fall back to `CURRENT_UNIVERSE_FALLBACK` unless archived point-in-time additions/removals are loaded; dataset manifests surface `is_survivorship_bias_free = False` accurately.

