"""
Company Entity Master Registry for PS-08.
Reuses existing `stocks` SQLAlchemy records & `BUNDLED_NIFTY50_CONSTITUENTS`
without duplicating company master tables.
"""

from dataclasses import dataclass, field
from typing import Dict, List, Optional, Set

from backend.config.stock_universe import BUNDLED_NIFTY50_CONSTITUENTS, nse_to_yahoo_symbol
from backend.database.connection import get_db_session
from backend.database.repositories import StockRepository


# Short/common English tokens whose case-insensitive presence alone must NOT trigger automatic single-company mapping
AMBIGUOUS_SHORT_TOKENS: Set[str] = {
    "BEL", "LT", "ITC", "TRENT", "TITAN", "ONGC", "NTPC", "BPCL", "CIPLA", "TCS",
}

# Explicit safe domain aliases mapped cleanly to canonical NSE symbols
CURATED_COMPANY_ALIASES: Dict[str, List[str]] = {
    "RELIANCE": ["Reliance Industries", "RIL", "Reliance Jio", "Jio Platforms"],
    "TCS": ["Tata Consultancy Services", "Tata Consultancy"],
    "HDFCBANK": ["HDFC Bank", "Housing Development Finance Corporation Bank"],
    "ICICIBANK": ["ICICI Bank"],
    "SBIN": ["State Bank of India", "SBI"],
    "INFY": ["Infosys"],
    "BHARTIARTL": ["Bharti Airtel", "Airtel"],
    "HINDUNILVR": ["Hindustan Unilever", "HUL"],
    "KOTAKBANK": ["Kotak Mahindra Bank", "Kotak Bank"],
    "AXISBANK": ["Axis Bank"],
    "LT": ["Larsen & Toubro", "Larsen and Toubro", "L&T"],
    "M&M": ["Mahindra & Mahindra", "Mahindra and Mahindra", "M&M"],
    "BAJFINANCE": ["Bajaj Finance"],
    "BAJAJFINSV": ["Bajaj Finserv"],
    "BAJAJ-AUTO": ["Bajaj Auto"],
    "MARUTI": ["Maruti Suzuki"],
    "SUNPHARMA": ["Sun Pharmaceutical", "Sun Pharma"],
    "TATAMOTORS": ["Tata Motors"],
    "TATASTEEL": ["Tata Steel"],
    "TATACONSUM": ["Tata Consumer", "Tata Consumer Products"],
    "BEL": ["Bharat Electronics"],
    "TITAN": ["Titan Company"],
    "TRENT": ["Trent Ltd", "Trent Limited"],
    "HCLTECH": ["HCL Technologies", "HCL Tech"],
    "TECHM": ["Tech Mahindra"],
    "WIPRO": ["Wipro"],
    "ASIANPAINT": ["Asian Paints"],
    "ULTRACEMCO": ["UltraTech Cement"],
    "NESTLEIND": ["Nestle India"],
    "ADANIENT": ["Adani Enterprises"],
    "ADANIPORTS": ["Adani Ports", "APSEZ"],
    "DRREDDY": ["Dr Reddy's", "Dr. Reddy's", "Dr Reddys"],
    "INDUSINDBK": ["IndusInd Bank"],
    "POWERGRID": ["Power Grid Corp", "Power Grid Corporation"],
    "NTPC": ["NTPC Limited", "NTPC Ltd"],
    "COALINDIA": ["Coal India"],
    "ONGC": ["Oil & Natural Gas", "Oil and Natural Gas Corporation"],
    "BPCL": ["Bharat Petroleum"],
    "CIPLA": ["Cipla"],
    "BRITANNIA": ["Britannia Industries"],
    "JSWSTEEL": ["JSW Steel"],
    "HINDALCO": ["Hindalco"],
    "GRASIM": ["Grasim Industries"],
    "EICHERMOT": ["Eicher Motors", "Royal Enfield"],
    "HEROMOTOCO": ["Hero MotoCorp"],
    "APOLLOHOSP": ["Apollo Hospitals"],
    "HDFCLIFE": ["HDFC Life"],
    "SBILIFE": ["SBI Life"],
    "SHRIRAMFIN": ["Shriram Finance"],
}


@dataclass
class RegisteredCompany:
    company_id: str
    nse_symbol: str
    yahoo_symbol: str
    company_name: str
    isin: Optional[str] = None
    sector: Optional[str] = None
    industry: Optional[str] = None
    aliases: List[str] = field(default_factory=list)


class CompanyEntityRegistry:
    """Loads company master profiles directly from PS-02 Stock table + bundled NIFTY 50 fallback."""

    def __init__(self, use_db: bool = True):
        self.companies_by_nse: Dict[str, RegisteredCompany] = {}
        self.by_isin: Dict[str, RegisteredCompany] = {}
        self._load(use_db=use_db)

    def _load(self, use_db: bool) -> None:
        rows: List[Dict[str, Optional[str]]] = []
        if use_db:
            try:
                with get_db_session() as db:
                    stocks = StockRepository.get_active_constituents(db, "NIFTY 50")
                    for s in stocks:
                        rows.append(
                            {
                                "nse_symbol": s.nse_symbol,
                                "yahoo_symbol": s.symbol,
                                "company_name": s.company_name,
                                "isin": s.isin,
                                "sector": s.sector,
                                "industry": s.industry,
                            }
                        )
            except Exception:
                rows = []

        # Always merge bundled NIFTY 50 snapshot so core constituents & ISINs are guaranteed
        seen_nse = {str(r["nse_symbol"]).upper() for r in rows if r.get("nse_symbol")}
        for b in BUNDLED_NIFTY50_CONSTITUENTS:
            nse_sym = b["symbol"].upper()
            if nse_sym not in seen_nse:
                rows.append(
                    {
                        "nse_symbol": nse_sym,
                        "yahoo_symbol": nse_to_yahoo_symbol(nse_sym),
                        "company_name": b["company_name"],
                        "isin": b.get("isin"),
                        "sector": b.get("industry"),
                        "industry": b.get("industry"),
                    }
                )

        for r in rows:
            nse = str(r["nse_symbol"]).strip().upper()
            y_sym = str(r.get("yahoo_symbol") or nse_to_yahoo_symbol(nse)).strip().upper()
            cname = str(r.get("company_name") or nse).strip()
            aliases = list(CURATED_COMPANY_ALIASES.get(nse, []))
            clean_legal = cname.replace(" Ltd.", "").replace(" Limited", "").strip()
            if clean_legal and clean_legal not in aliases:
                aliases.insert(0, clean_legal)

            comp = RegisteredCompany(
                company_id=f"CMP_{nse}",
                nse_symbol=nse,
                yahoo_symbol=y_sym,
                company_name=cname,
                isin=(str(r["isin"]).strip().upper() if r.get("isin") else None),
                sector=(r.get("sector") or r.get("industry")),
                industry=r.get("industry"),
                aliases=aliases,
            )
            self.companies_by_nse[nse] = comp
            if comp.isin:
                self.by_isin[comp.isin] = comp

    def get_by_symbol(self, symbol: str) -> Optional[RegisteredCompany]:
        s = symbol.strip().upper()
        if s.endswith(".NS"):
            s = s[:-3]
        return self.companies_by_nse.get(s)

    def get_by_isin(self, isin: str) -> Optional[RegisteredCompany]:
        return self.by_isin.get(isin.strip().upper())

    def all_companies(self) -> List[RegisteredCompany]:
        return list(self.companies_by_nse.values())
