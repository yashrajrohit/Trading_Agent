"""
Regex-based Financial Figures & Reporting Period Extractor (zero hallucinated figures).
Extracts explicit amounts, percentages, EPS, dividends, buybacks, and order sizes with
exact source text spans and review flags for ambiguous units.
"""

import re
from typing import List, Optional

from backend.news_intelligence.schemas import ExtractedFinancialFigure


_AMOUNT_PATTERN = re.compile(
    r"(?P<curr>Rs\.?|INR|₹|USD|\$)\s*(?P<num>\d[\d,]*(?:\.\d+)?)\s*"
    r"(?P<unit>crores?|cr\.?|lakhs?|lac|million|mn|billion|bn|per\s+share|/\-)?",
    re.IGNORECASE,
)
_PCT_PATTERN = re.compile(
    r"(?P<ctx>(?:revenue|profit|pat|ebitda|sales|margin|growth|up|down|rose|fell|declined|jumped|dividend)?)"
    r"\s*(?P<num>[+-]?\d+(?:\.\d+)?)\s*%",
    re.IGNORECASE,
)
_PERIOD_PATTERN = re.compile(r"\b(Q[1-4]\s*FY\d{2,4}|FY\d{2,4}|H[12]\s*FY\d{2,4})\b", re.IGNORECASE)


class FinancialFigureExtractor:
    """Extracts explicitly stated financial magnitudes with span traceability."""

    @staticmethod
    def detect_reporting_period(text: str) -> Optional[str]:
        m = _PERIOD_PATTERN.search(text or "")
        return m.group(1).upper().replace(" ", "") if m else None

    def extract(self, text: str) -> List[ExtractedFinancialFigure]:
        if not text:
            return []
        period = self.detect_reporting_period(text)
        out: List[ExtractedFinancialFigure] = []

        for m in _AMOUNT_PATTERN.finditer(text):
            raw_num = m.group("num").replace(",", "")
            try:
                val = float(raw_num)
            except ValueError:
                continue
            curr_raw = (m.group("curr") or "").upper()
            curr = "USD" if curr_raw in {"USD", "$"} else "INR"
            unit_raw = (m.group("unit") or "").lower().strip()
            if "cr" in unit_raw:
                unit = "CRORE"
                conf = 0.90
            elif "lak" in unit_raw or "lac" in unit_raw:
                unit = "LAKH"
                conf = 0.90
            elif "bn" in unit_raw or "billion" in unit_raw:
                unit = "BILLION"
                conf = 0.88
            elif "mn" in unit_raw or "million" in unit_raw:
                unit = "MILLION"
                conf = 0.88
            elif "per share" in unit_raw or "/-" in unit_raw:
                unit = "PER_SHARE"
                conf = 0.92
            else:
                unit = "ABSOLUTE_OR_UNSPECIFIED"
                conf = 0.55

            # Infer rough metric name from preceding context window
            left_ctx = text[max(0, m.start() - 45) : m.start()].lower()
            if "dividend" in left_ctx:
                metric = "dividend"
            elif "buyback" in left_ctx:
                metric = "buyback_amount"
            elif "order" in left_ctx or "contract" in left_ctx:
                metric = "order_value"
            elif "penalty" in left_ctx or "fine" in left_ctx:
                metric = "regulatory_penalty"
            elif "pat" in left_ctx or "net profit" in left_ctx or "profit" in left_ctx:
                metric = "net_profit"
            elif "revenue" in left_ctx or "sales" in left_ctx:
                metric = "revenue"
            elif "ebitda" in left_ctx:
                metric = "ebitda"
            else:
                metric = "monetary_figure"

            out.append(
                ExtractedFinancialFigure(
                    metric_name=metric,
                    value=val,
                    unit=unit,
                    currency=curr,
                    reporting_period=period,
                    source_text_span=m.group(0).strip(),
                    extraction_confidence=conf,
                    review_required=(conf < 0.70),
                )
            )

        for m in _PCT_PATTERN.finditer(text):
            try:
                val = float(m.group("num"))
            except ValueError:
                continue
            ctx = (m.group("ctx") or "").strip().lower()
            metric = f"{ctx}_pct" if ctx else "percentage_change"
            conf = 0.85 if ctx else 0.60
            out.append(
                ExtractedFinancialFigure(
                    metric_name=metric,
                    value=val,
                    unit="PERCENT",
                    currency=None,
                    reporting_period=period,
                    source_text_span=m.group(0).strip(),
                    extraction_confidence=conf,
                    review_required=(conf < 0.70),
                )
            )
        return out

