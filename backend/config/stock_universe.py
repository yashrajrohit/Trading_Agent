"""
Stock Universe Configuration Module.
Defines active universe settings, official URLs, constituent fallbacks, and symbol mappings.
"""

from typing import Dict, Any, List

# Snapshot metadata
FALLBACK_SNAPSHOT_DATE = "2026-11-01"
FALLBACK_SNAPSHOT_SOURCE = "NSE Indices Official Constituent Archive (archives.nseindia.com)"

# Official universe configurations
UNIVERSE_CONFIGS: Dict[str, Dict[str, Any]] = {
    "NIFTY_50": {
        "index_name": "NIFTY 50",
        "benchmark": "^NSEI",
        "expected_count": 50,
        "official_url": "https://archives.nseindia.com/content/indices/ind_nifty50list.csv",
        "alternative_url": "https://www.niftyindices.com/IndexConstituent/ind_nifty50list.csv",
        "snapshot_filename": "nifty50_snapshot.json",
    },
    "NIFTY_100": {
        "index_name": "NIFTY 100",
        "benchmark": "^NSEI",
        "expected_count": 100,
        "official_url": "https://archives.nseindia.com/content/indices/ind_nifty100list.csv",
        "alternative_url": "https://www.niftyindices.com/IndexConstituent/ind_nifty100list.csv",
        "snapshot_filename": "nifty100_snapshot.json",
    },
}

# Special mappings if any NSE symbols deviate from standard '<SYMBOL>.NS' in Yahoo Finance
SYMBOL_SPECIAL_MAPPINGS: Dict[str, str] = {
    "M&M": "M&M.NS",
    "BAJAJ-AUTO": "BAJAJ-AUTO.NS",
    "MCDOWELL-N": "UNITDSPR.NS",  # United Spirits historical/NSE mapping if applicable
}


def nse_to_yahoo_symbol(nse_symbol: str) -> str:
    """
    Convert an NSE stock symbol to its Yahoo Finance equivalent with '.NS' suffix.
    Handles known special characters and existing suffixes.
    """
    clean_sym = nse_symbol.strip().upper()
    if clean_sym.endswith(".NS") or clean_sym.endswith(".BO") or clean_sym.startswith("^"):
        return clean_sym
    
    if clean_sym in SYMBOL_SPECIAL_MAPPINGS:
        return SYMBOL_SPECIAL_MAPPINGS[clean_sym]
        
    return f"{clean_sym}.NS"


def yahoo_to_nse_symbol(yahoo_symbol: str) -> str:
    """
    Extract pure NSE symbol from Yahoo ticker.
    """
    sym = yahoo_symbol.strip().upper()
    if sym.endswith(".NS"):
        sym = sym[:-3]
    # Reverse lookup special mapping
    for nse_sym, yf_sym in SYMBOL_SPECIAL_MAPPINGS.items():
        if yf_sym == yahoo_symbol:
            return nse_sym
    return sym


# Bundled in-memory snapshot of Nifty 50 constituents as an authoritative offline fallback
BUNDLED_NIFTY50_CONSTITUENTS: List[Dict[str, str]] = [
    {"symbol": "ADANIENT", "company_name": "Adani Enterprises Ltd.", "industry": "Metals & Mining", "isin": "INE423A01024"},
    {"symbol": "ADANIPORTS", "company_name": "Adani Ports and Special Economic Zone Ltd.", "industry": "Services", "isin": "INE742F01042"},
    {"symbol": "APOLLOHOSP", "company_name": "Apollo Hospitals Enterprise Ltd.", "industry": "Healthcare", "isin": "INE437A01024"},
    {"symbol": "ASIANPAINT", "company_name": "Asian Paints Ltd.", "industry": "Consumer Durables", "isin": "INE021A01026"},
    {"symbol": "AXISBANK", "company_name": "Axis Bank Ltd.", "industry": "Financial Services", "isin": "INE238A01034"},
    {"symbol": "BAJAJ-AUTO", "company_name": "Bajaj Auto Ltd.", "industry": "Automobile and Auto Components", "isin": "INE917I01010"},
    {"symbol": "BAJFINANCE", "company_name": "Bajaj Finance Ltd.", "industry": "Financial Services", "isin": "INE296A01024"},
    {"symbol": "BAJAJFINSV", "company_name": "Bajaj Finserv Ltd.", "industry": "Financial Services", "isin": "INE918I01026"},
    {"symbol": "BEL", "company_name": "Bharat Electronics Ltd.", "industry": "Capital Goods", "isin": "INE263A01024"},
    {"symbol": "BPCL", "company_name": "Bharat Petroleum Corporation Ltd.", "industry": "Oil, Gas & Consumable Fuels", "isin": "INE029A01011"},
    {"symbol": "BHARTIARTL", "company_name": "Bharti Airtel Ltd.", "industry": "Telecommunication", "isin": "INE397D01024"},
    {"symbol": "BRITANNIA", "company_name": "Britannia Industries Ltd.", "industry": "Fast Moving Consumer Goods", "isin": "INE216A01030"},
    {"symbol": "CIPLA", "company_name": "Cipla Ltd.", "industry": "Healthcare", "isin": "INE059A01026"},
    {"symbol": "COALINDIA", "company_name": "Coal India Ltd.", "industry": "Oil, Gas & Consumable Fuels", "isin": "INE522F01014"},
    {"symbol": "DRREDDY", "company_name": "Dr. Reddy's Laboratories Ltd.", "industry": "Healthcare", "isin": "INE089A01023"},
    {"symbol": "EICHERMOT", "company_name": "Eicher Motors Ltd.", "industry": "Automobile and Auto Components", "isin": "INE066A01021"},
    {"symbol": "GRASIM", "company_name": "Grasim Industries Ltd.", "industry": "Construction Materials", "isin": "INE047A01021"},
    {"symbol": "HCLTECH", "company_name": "HCL Technologies Ltd.", "industry": "Information Technology", "isin": "INE860A01027"},
    {"symbol": "HDFCBANK", "company_name": "HDFC Bank Ltd.", "industry": "Financial Services", "isin": "INE040A01034"},
    {"symbol": "HDFCLIFE", "company_name": "HDFC Life Insurance Company Ltd.", "industry": "Financial Services", "isin": "INE795G01014"},
    {"symbol": "HEROMOTOCO", "company_name": "Hero MotoCorp Ltd.", "industry": "Automobile and Auto Components", "isin": "INE158A01026"},
    {"symbol": "HINDALCO", "company_name": "Hindalco Industries Ltd.", "industry": "Metals & Mining", "isin": "INE038A01020"},
    {"symbol": "HINDUNILVR", "company_name": "Hindustan Unilever Ltd.", "industry": "Fast Moving Consumer Goods", "isin": "INE030A01027"},
    {"symbol": "ICICIBANK", "company_name": "ICICI Bank Ltd.", "industry": "Financial Services", "isin": "INE090A01021"},
    {"symbol": "ITC", "company_name": "ITC Ltd.", "industry": "Fast Moving Consumer Goods", "isin": "INE154A01025"},
    {"symbol": "INDUSINDBK", "company_name": "IndusInd Bank Ltd.", "industry": "Financial Services", "isin": "INE095A01012"},
    {"symbol": "INFY", "company_name": "Infosys Ltd.", "industry": "Information Technology", "isin": "INE009A01021"},
    {"symbol": "JSWSTEEL", "company_name": "JSW Steel Ltd.", "industry": "Metals & Mining", "isin": "INE019A01038"},
    {"symbol": "KOTAKBANK", "company_name": "Kotak Mahindra Bank Ltd.", "industry": "Financial Services", "isin": "INE237A01028"},
    {"symbol": "LT", "company_name": "Larsen & Toubro Ltd.", "industry": "Construction", "isin": "INE018A01030"},
    {"symbol": "M&M", "company_name": "Mahindra & Mahindra Ltd.", "industry": "Automobile and Auto Components", "isin": "INE101A01026"},
    {"symbol": "MARUTI", "company_name": "Maruti Suzuki India Ltd.", "industry": "Automobile and Auto Components", "isin": "INE585B01010"},
    {"symbol": "NESTLEIND", "company_name": "Nestle India Ltd.", "industry": "Fast Moving Consumer Goods", "isin": "INE239A01024"},
    {"symbol": "NTPC", "company_name": "NTPC Ltd.", "industry": "Power", "isin": "INE733E01010"},
    {"symbol": "ONGC", "company_name": "Oil & Natural Gas Corporation Ltd.", "industry": "Oil, Gas & Consumable Fuels", "isin": "INE213A01029"},
    {"symbol": "POWERGRID", "company_name": "Power Grid Corporation of India Ltd.", "industry": "Power", "isin": "INE752E01010"},
    {"symbol": "RELIANCE", "company_name": "Reliance Industries Ltd.", "industry": "Oil, Gas & Consumable Fuels", "isin": "INE002A01018"},
    {"symbol": "SBILIFE", "company_name": "SBI Life Insurance Company Ltd.", "industry": "Financial Services", "isin": "INE123W01016"},
    {"symbol": "SHRIRAMFIN", "company_name": "Shriram Finance Ltd.", "industry": "Financial Services", "isin": "INE721A01013"},
    {"symbol": "SBIN", "company_name": "State Bank of India", "industry": "Financial Services", "isin": "INE062A01020"},
    {"symbol": "SUNPHARMA", "company_name": "Sun Pharmaceutical Industries Ltd.", "industry": "Healthcare", "isin": "INE044A01036"},
    {"symbol": "TCS", "company_name": "Tata Consultancy Services Ltd.", "industry": "Information Technology", "isin": "INE467B01029"},
    {"symbol": "TATACONSUM", "company_name": "Tata Consumer Products Ltd.", "industry": "Fast Moving Consumer Goods", "isin": "INE192A01025"},
    {"symbol": "TATAMOTORS", "company_name": "Tata Motors Ltd.", "industry": "Automobile and Auto Components", "isin": "INE155A01022"},
    {"symbol": "TATASTEEL", "company_name": "Tata Steel Ltd.", "industry": "Metals & Mining", "isin": "INE081A01020"},
    {"symbol": "TECHM", "company_name": "Tech Mahindra Ltd.", "industry": "Information Technology", "isin": "INE669C01036"},
    {"symbol": "TITAN", "company_name": "Titan Company Ltd.", "industry": "Consumer Durables", "isin": "INE280A01028"},
    {"symbol": "TRENT", "company_name": "Trent Ltd.", "industry": "Consumer Services", "isin": "INE849A01020"},
    {"symbol": "ULTRACEMCO", "company_name": "UltraTech Cement Ltd.", "industry": "Construction Materials", "isin": "INE481G01011"},
    {"symbol": "WIPRO", "company_name": "Wipro Ltd.", "industry": "Information Technology", "isin": "INE075A01022"}
]

