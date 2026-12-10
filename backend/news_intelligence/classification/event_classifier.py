"""
Deterministic Financial Event Taxonomy Classifier for PS-08.
Prioritizes structured official NSE disclosure descriptors (`desc` / `SUBJECT`)
and rule-based phrase patterns with evidence span tracking and uncertain fallback.
"""

from typing import Dict, List, Optional, Tuple

from backend.news_intelligence.enums import EventType, ReviewStatus
from backend.news_intelligence.schemas import EventClassificationOutput, NormalizedArticle


# Ordered priority rules: (EventType, subtype, keyword_tuple, base_confidence)
_EVENT_RULES: List[Tuple[EventType, Optional[str], Tuple[str, ...], float]] = [
    # Earnings & Guidance
    (EventType.EARNINGS_BEAT, "earnings_beat", ("beats estimate", "beat estimate", "profit beat", "topped estimates", "exceeded expectations", "better-than-expected"), 0.88),
    (EventType.EARNINGS_MISS, "earnings_miss", ("misses estimate", "missed estimates", "below expectations", "disappoints street"), 0.88),
    (EventType.EARNINGS_CALL, "analyst_call", ("analysts/institutional investor", "earnings call", "investor meet", "con. call", "conference call"), 0.90),
    (EventType.RESULTS_ANNOUNCEMENT, "quarterly_or_annual_results", ("financial results", "unaudited financial results", "audited financial results", "quarterly results", "q1 results", "q2 results", "q3 results", "q4 results", "board meeting", "outcome of board meeting"), 0.86),
    (EventType.REVENUE_GROWTH, "revenue_growth", ("revenue rose", "revenue jumped", "revenue grew", "sales growth", "top line grows"), 0.84),
    (EventType.PROFIT_DECLINE, "profit_decline", ("profit falls", "profit fell", "net profit declines", "pat drops", "loss widens", "quarterly loss"), 0.85),
    (EventType.MARGIN_CHANGE, "margin_shift", ("ebitda margin", "operating margin", "margin expansion", "margin contraction"), 0.82),
    (EventType.GUIDANCE_CHANGE, "guidance", ("guidance", "raises outlook", "cuts outlook", "trims outlook", "revenue outlook"), 0.84),
    # Corporate Actions
    (EventType.BUYBACK, "share_buyback", ("buyback", "buy-back", "repurchase of shares"), 0.92),
    (EventType.BONUS_ISSUE, "bonus", ("bonus issue", "bonus shares"), 0.92),
    (EventType.STOCK_SPLIT, "split", ("stock split", "sub-division of equity shares", "subdivision of shares"), 0.92),
    (EventType.RIGHTS_ISSUE, "rights", ("rights issue",), 0.90),
    (EventType.DIVIDEND, "cash_dividend", ("dividend", "interim dividend", "final dividend", "special dividend"), 0.92),
    (EventType.ACQUISITION, "acquisition", ("acquisition", "acquires", "acquire stake", "acquired stake", "takeover", "buyout"), 0.89),
    (EventType.MERGER, "merger", ("merger", "amalgamation", "scheme of arrangement"), 0.90),
    (EventType.DEMERGER, "demerger", ("demerger", "demerge"), 0.90),
    (EventType.SPINOFF, "spinoff", ("spinoff", "spin-off", "spin off"), 0.88),
    # Business Operations
    (EventType.LARGE_ORDER, "order_win", ("bagged order", "order worth", "orders received", "wins order", "letter of award", "loa", "mega order"), 0.89),
    (EventType.ORDER_CANCELLATION, "order_cancelled", ("order cancelled", "order termination", "contract terminated"), 0.89),
    (EventType.CONTRACT_WIN, "contract_win", ("contract win", "wins contract", "awarded contract", "bagged contract"), 0.88),
    (EventType.CONTRACT_LOSS, "contract_loss", ("loses contract", "lost contract"), 0.86),
    (EventType.CAPACITY_EXPANSION, "capex_expansion", ("capacity expansion", "capex", "new plant", "commissioning", "greenfield"), 0.84),
    (EventType.CAPACITY_SHUTDOWN, "shutdown", ("plant shutdown", "temporary closure", "halted operations", "suspension of operations"), 0.86),
    (EventType.NEW_PRODUCT, "launch", ("launches new", "product launch", "unveils new"), 0.80),
    (EventType.BUSINESS_EXPANSION, "expansion", ("expansion", "joint venture", "mou signed", "strategic partnership"), 0.82),
    # Management
    (EventType.CEO_CHANGE, "ceo_change", ("chief executive officer", "ceo resigns", "new ceo", "managing director", "md & ceo"), 0.89),
    (EventType.CFO_CHANGE, "cfo_change", ("chief financial officer", "cfo resigns", "new cfo"), 0.89),
    (EventType.BOARD_CHANGE, "board_change", ("appointment of director", "resignation of director", "change in directorate", "independent director"), 0.88),
    (EventType.MANAGEMENT_CHANGE, "kmp_change", ("key managerial personnel", "company secretary", "change in management", "executive exit"), 0.85),
    (EventType.PROMOTER_CHANGE, "promoter_change", ("promoter stake", "promoter group", "inter-se transfer", "pledge of shares", "pledge release"), 0.85),
    # Legal / Regulatory
    (EventType.REGULATORY_PENALTY, "penalty_fine", ("penalty imposed", "sebi order", "fine imposed", "show cause notice", "tax demand", "gst demand", "recovery certificate", "notice of demand"), 0.90),
    (EventType.REGULATORY_APPROVAL, "approval", ("usfda approval", "regulatory approval", "receives approval", "nod from", "cci approval", "sebi approval"), 0.89),
    (EventType.INVESTIGATION, "investigation", ("probe", "investigation", "raid", "ed summons", "sfio"), 0.88),
    (EventType.LEGAL_DISPUTE, "litigation", ("litigation", "arbitration", "lawsuit", "court order", "tribunal"), 0.85),
    (EventType.COMPLIANCE_EVENT, "exchange_compliance", ("loss of share certificates", "general updates", "press release", "monitoring agency", "regulation 30", "trading window", "shareholders meeting", "amendment to aoa/moa", "annual general meeting", "postal ballot"), 0.86),
    # Capital / Financial
    (EventType.INSOLVENCY, "ibc_insolvency", ("insolvency", "nclt", "cirp", "bankruptcy"), 0.93),
    (EventType.DEFAULT, "credit_default", ("loan default", "payment default", "defaulted on"), 0.93),
    (EventType.CREDIT_RATING_CHANGE, "credit_rating", ("credit rating", "crisil", "icra", "care ratings", "fitch", "moody's", "rating upgrade", "rating downgrade"), 0.88),
    (EventType.FUNDRAISING, "capital_raise", ("qip", "qualified institutional placement", "fundraise", "fund raising", "ncd", "debentures", "preferential issue"), 0.87),
    (EventType.DEBT_CHANGE, "debt", ("debt reduction", "prepayment of debt", "borrowing limit", "refinancing"), 0.84),
    (EventType.ASSET_SALE, "divestment", ("divestment", "stake sale", "monetization", "asset sale", "divest"), 0.85),
    # Macro / Policy
    (EventType.RBI_POLICY, "rbi", ("repo rate", "rbi policy", "monetary policy committee", "mpc", "reserve bank", "government of india securities", "money supply"), 0.90),
    (EventType.INFLATION_RELEASE, "inflation", ("cpi inflation", "retail inflation", "wpi inflation"), 0.88),
    (EventType.GDP_RELEASE, "gdp", ("gdp growth", "gdp data"), 0.88),
    (EventType.BUDGET_EVENT, "budget", ("union budget", "finance bill"), 0.88),
    (EventType.GOVERNMENT_POLICY, "policy", ("pli scheme", "export duty", "import duty", "cabinet approves", "ministry notification"), 0.82),
    # Analyst / Commentary / Rumor
    (EventType.ANALYST_UPGRADE, "upgrade", ("upgrades rating", "upgrade to buy", "raises target", "raise targets", "outperform rating"), 0.82),
    (EventType.ANALYST_DOWNGRADE, "downgrade", ("downgrades rating", "downgrade to sell", "cuts target", "underperform"), 0.82),
    (EventType.BROKERAGE_REPORT, "brokerage_note", ("brokerage", "target price", "citi ", "jefferies", "goldman", "morgan stanley", "motilal", "kotak institutional"), 0.78),
    (EventType.RUMOR, "unverified_rumor", ("sources say", "buzz", "likely to", "in talks to", "may consider", "reportedly"), 0.76),
    (EventType.MARKET_COMMENTARY, "market_wrap", ("sensex", "nifty", "market wrap", "stocks to watch", "share price highlights", "liveblog"), 0.75),
]


class FinancialEventClassifier:
    """Deterministic structured event taxonomy classifier with evidence preservation."""

    def __init__(self, model_version: str = "ps08_cls_v1.0"):
        self.model_version = model_version

    def classify(self, article: NormalizedArticle) -> EventClassificationOutput:
        text_parts = [article.headline or "", article.summary_text or "", article.category_hint or ""]
        combined = " ".join(p for p in text_parts if p).lower()

        matched: List[Tuple[EventType, Optional[str], str, float]] = []
        for ev_type, subtype, keywords, conf in _EVENT_RULES:
            for kw in keywords:
                if kw in combined:
                    matched.append((ev_type, subtype, kw, conf))
                    break

        if not matched:
            return EventClassificationOutput(
                primary_event_type=EventType.UNKNOWN_EVENT,
                event_subtype=None,
                secondary_event_types=[],
                event_description=article.headline[:240],
                confidence=0.35,
                classification_method="DETERMINISTIC_FALLBACK",
                model_version=self.model_version,
                supporting_evidence=["No taxonomy rule keyword matched article text."],
                review_status=ReviewStatus.PENDING_REVIEW,
            )

        primary_type, primary_sub, primary_kw, primary_conf = matched[0]
        # Slight boost when official NSE category descriptor directly aligns
        if article.category_hint and primary_kw in article.category_hint.lower():
            primary_conf = min(0.97, primary_conf + 0.05)

        secondary: List[EventType] = []
        evidence: List[str] = [f"Matched '{primary_kw}' -> {primary_type.value}"]
        for m_type, _, m_kw, _ in matched[1:4]:
            if m_type != primary_type and m_type not in secondary:
                secondary.append(m_type)
                evidence.append(f"Secondary match '{m_kw}' -> {m_type.value}")

        rev_status = ReviewStatus.AUTO_ACCEPTED if primary_conf >= 0.75 else ReviewStatus.PENDING_REVIEW
        return EventClassificationOutput(
            primary_event_type=primary_type,
            event_subtype=primary_sub,
            secondary_event_types=secondary,
            event_description=article.headline[:240],
            confidence=round(primary_conf, 4),
            classification_method="DETERMINISTIC_TAXONOMY_RULES",
            model_version=self.model_version,
            supporting_evidence=evidence,
            review_status=rev_status,
        )
