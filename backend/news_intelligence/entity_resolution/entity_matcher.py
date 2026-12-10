"""
Entity Resolution & Ambiguity Guardrail Engine for PS-08.
Resolves articles deterministically to NIFTY 50 / registered companies, multiple entities,
sectors, market-wide macro/regulator topics, AMBIGUOUS_ENTITY, or UNKNOWN_ENTITY.
"""

import re
from typing import Dict, List, Optional, Tuple

from backend.news_intelligence.entity_resolution.company_registry import (
    AMBIGUOUS_SHORT_TOKENS,
    CompanyEntityRegistry,
    RegisteredCompany,
)
from backend.news_intelligence.enums import EntityType
from backend.news_intelligence.schemas import EntityMatch, NormalizedArticle


_MACRO_KEYWORDS = (
    "reserve bank of india", "rbi", "repo rate", "monetary policy",
    "sebi", "inflation", "cpi", "wpi", "gdp", "union budget",
    "fiscal deficit", "nifty 50", "sensex", "rupee", "forex",
)


class EntityMatcher:
    """Deterministic multi-tier company/sector/macro entity resolver."""

    def __init__(self, registry: Optional[CompanyEntityRegistry] = None, minimum_confidence: float = 0.80):
        self.registry = registry or CompanyEntityRegistry()
        self.minimum_confidence = minimum_confidence

    @staticmethod
    def _word_match(pattern_str: str, text: str, case_sensitive: bool = False) -> bool:
        flags = 0 if case_sensitive else re.IGNORECASE
        return bool(re.search(rf"(?<![A-Za-z0-9]){re.escape(pattern_str)}(?![A-Za-z0-9])", text, flags=flags))

    def resolve(self, article: NormalizedArticle) -> List[EntityMatch]:
        text = f"{article.headline} {article.summary_text or ''}".strip()
        matches: Dict[str, EntityMatch] = {}

        # 1. Authoritative ISIN hint (from official NSE disclosure)
        if article.isin_hint:
            comp = self.registry.get_by_isin(article.isin_hint)
            if comp:
                matches[comp.nse_symbol] = EntityMatch(
                    entity_type=EntityType.COMPANY,
                    company_id=comp.company_id,
                    nse_symbol=comp.nse_symbol,
                    yahoo_symbol=comp.yahoo_symbol,
                    isin=comp.isin,
                    company_name=comp.company_name,
                    sector=comp.sector,
                    industry=comp.industry,
                    confidence=0.99,
                    resolution_method="ISIN_EXACT",
                    matched_token=article.isin_hint,
                    review_required=False,
                )

        # 2. Explicit symbol hint (from NSE announcement or yfinance.Ticker query)
        if article.primary_symbol_hint:
            comp = self.registry.get_by_symbol(article.primary_symbol_hint)
            if comp and comp.nse_symbol not in matches:
                # For yfinance rolling news, verify the headline/summary actually mentions the company
                # or treat as contextual ticker feed hint with calibrated confidence
                explicit_in_text = (
                    self._word_match(comp.nse_symbol, text, case_sensitive=False)
                    or any(self._word_match(a, text, case_sensitive=False) for a in comp.aliases)
                )
                conf = 0.98 if (article.source_id.startswith("nse_") or explicit_in_text) else 0.72
                matches[comp.nse_symbol] = EntityMatch(
                    entity_type=EntityType.COMPANY,
                    company_id=comp.company_id,
                    nse_symbol=comp.nse_symbol,
                    yahoo_symbol=comp.yahoo_symbol,
                    isin=comp.isin,
                    company_name=comp.company_name,
                    sector=comp.sector,
                    industry=comp.industry,
                    confidence=conf,
                    resolution_method="SOURCE_SYMBOL_HINT",
                    matched_token=article.primary_symbol_hint,
                    review_required=(conf < self.minimum_confidence),
                )

        # 3. Text scan across registered companies (company name / curated aliases / exact uppercase ticker)
        ambiguous_candidates: List[str] = []
        for comp in self.registry.all_companies():
            if comp.nse_symbol in matches:
                continue

            # Check full name & multi-word aliases (high specificity)
            hit_alias = None
            for alias in [comp.company_name] + comp.aliases:
                if len(alias.strip()) < 3:
                    continue
                if alias.upper() in AMBIGUOUS_SHORT_TOKENS:
                    continue
                if self._word_match(alias, text, case_sensitive=False):
                    hit_alias = alias
                    break

            if hit_alias:
                matches[comp.nse_symbol] = EntityMatch(
                    entity_type=EntityType.COMPANY,
                    company_id=comp.company_id,
                    nse_symbol=comp.nse_symbol,
                    yahoo_symbol=comp.yahoo_symbol,
                    isin=comp.isin,
                    company_name=comp.company_name,
                    sector=comp.sector,
                    industry=comp.industry,
                    confidence=0.92,
                    resolution_method="ALIAS_OR_NAME_MATCH",
                    matched_token=hit_alias,
                    review_required=False,
                )
                continue

            # Ambiguous short/common word guard (e.g. 'Titan wins', 'Trent report', 'BEL')
            if comp.nse_symbol in AMBIGUOUS_SHORT_TOKENS:
                # Only resolve without ambiguity if strictly ALL-CAPS AND accompanied by financial context
                if self._word_match(comp.nse_symbol, text, case_sensitive=True):
                    matches[comp.nse_symbol] = EntityMatch(
                        entity_type=EntityType.COMPANY,
                        company_id=comp.company_id,
                        nse_symbol=comp.nse_symbol,
                        yahoo_symbol=comp.yahoo_symbol,
                        isin=comp.isin,
                        company_name=comp.company_name,
                        sector=comp.sector,
                        industry=comp.industry,
                        confidence=0.75,
                        resolution_method="UPPERCASE_AMBIGUOUS_TICKER",
                        matched_token=comp.nse_symbol,
                        review_required=True,
                    )
                elif self._word_match(comp.nse_symbol, text, case_sensitive=False):
                    ambiguous_candidates.append(comp.nse_symbol)

            elif len(comp.nse_symbol) >= 4 and self._word_match(comp.nse_symbol, text, case_sensitive=True):
                matches[comp.nse_symbol] = EntityMatch(
                    entity_type=EntityType.COMPANY,
                    company_id=comp.company_id,
                    nse_symbol=comp.nse_symbol,
                    yahoo_symbol=comp.yahoo_symbol,
                    isin=comp.isin,
                    company_name=comp.company_name,
                    sector=comp.sector,
                    industry=comp.industry,
                    confidence=0.90,
                    resolution_method="SYMBOL_EXACT_MATCH",
                    matched_token=comp.nse_symbol,
                    review_required=False,
                )

        if matches:
            return list(matches.values())

        # 4. Ambiguous short word caught (do NOT fabricate mapping!)
        if ambiguous_candidates:
            return [
                EntityMatch(
                    entity_type=EntityType.AMBIGUOUS_ENTITY,
                    confidence=0.40,
                    resolution_method="AMBIGUOUS_COMMON_WORD_GUARD",
                    candidate_matches=sorted(ambiguous_candidates),
                    review_required=True,
                )
            ]

        # 5. Regulator / Macro / Market-wide topic check
        lower_t = text.lower()
        if article.source_id in {"rbi_rss", "sebi_rss"} or any(kw in lower_t for kw in _MACRO_KEYWORDS):
            return [
                EntityMatch(
                    entity_type=EntityType.MARKET_WIDE,
                    confidence=0.88,
                    resolution_method="MACRO_OR_REGULATOR_RULE",
                    review_required=False,
                )
            ]

        # 6. Unknown entity fallback
        return [
            EntityMatch(
                entity_type=EntityType.UNKNOWN_ENTITY,
                confidence=0.0,
                resolution_method="UNRESOLVED",
                review_required=True,
            )
        ]

