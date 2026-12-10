export const NIFTY50_COMPANY_NAMES: Record<string, string> = {
  "RELIANCE.NS": "Reliance Industries Ltd.",
  "TCS.NS": "Tata Consultancy Services Ltd.",
  "HDFCBANK.NS": "HDFC Bank Ltd.",
  "ICICIBANK.NS": "ICICI Bank Ltd.",
  "INFY.NS": "Infosys Ltd.",
  "BHARTIARTL.NS": "Bharti Airtel Ltd.",
  "ITC.NS": "ITC Ltd.",
  "SBIN.NS": "State Bank of India",
  "LICI.NS": "Life Insurance Corp of India",
  "HINDUNILVR.NS": "Hindustan Unilever Ltd.",
  "LT.NS": "Larsen & Toubro Ltd.",
  "BAJFINANCE.NS": "Bajaj Finance Ltd.",
  "HCLTECH.NS": "HCL Technologies Ltd.",
  "MARUTI.NS": "Maruti Suzuki India Ltd.",
  "SUNPHARMA.NS": "Sun Pharmaceutical Industries Ltd.",
  "TATAMOTORS.NS": "Tata Motors Ltd.",
  "KOTAKBANK.NS": "Kotak Mahindra Bank Ltd.",
  "AXISBANK.NS": "Axis Bank Ltd.",
  "NTPC.NS": "NTPC Ltd.",
  "ONGC.NS": "Oil & Natural Gas Corp Ltd.",
  "TITAN.NS": "Titan Company Ltd.",
  "ADANIENT.NS": "Adani Enterprises Ltd.",
  "ADANIPORTS.NS": "Adani Ports & SEZ Ltd.",
  "COALINDIA.NS": "Coal India Ltd.",
  "POWERGRID.NS": "Power Grid Corp of India Ltd.",
  "TATASTEEL.NS": "Tata Steel Ltd.",
  "BAJAJFINSV.NS": "Bajaj Finserv Ltd.",
  "ASIANPAINT.NS": "Asian Paints Ltd.",
  "ULTRACEMCO.NS": "UltraTech Cement Ltd.",
  "NESTLEIND.NS": "Nestle India Ltd.",
  "WIPRO.NS": "Wipro Ltd.",
  "JSWSTEEL.NS": "JSW Steel Ltd.",
  "M&M.NS": "Mahindra & Mahindra Ltd.",
  "HDFCLIFE.NS": "HDFC Life Insurance Co Ltd.",
  "SBILIFE.NS": "SBI Life Insurance Co Ltd.",
  "GRASIM.NS": "Grasim Industries Ltd.",
  "TECHM.NS": "Tech Mahindra Ltd.",
  "BRITANNIA.NS": "Britannia Industries Ltd.",
  "HINDALCO.NS": "Hindalco Industries Ltd.",
  "CIPLA.NS": "Cipla Ltd.",
  "EICHERMOT.NS": "Eicher Motors Ltd.",
  "TATACONSUM.NS": "Tata Consumer Products Ltd.",
  "DRREDDY.NS": "Dr. Reddy's Laboratories Ltd.",
  "APOLLOHOSP.NS": "Apollo Hospitals Enterprise Ltd.",
  "HEROMOTOCO.NS": "Hero MotoCorp Ltd.",
  "BPCL.NS": "Bharat Petroleum Corp Ltd.",
  "INDUSINDBK.NS": "IndusInd Bank Ltd.",
  "DIVISLAB.NS": "Divi's Laboratories Ltd.",
  "SHRIRAMFIN.NS": "Shriram Finance Ltd.",
  "BAJAJ-AUTO.NS": "Bajaj Auto Ltd.",
  "TRENT.NS": "Trent Ltd.",
  "BEL.NS": "Bharat Electronics Ltd.",
};

export function getCompanyName(symbol: string, defaultName?: string): string {
  if (defaultName && defaultName.trim().length > 0 && defaultName !== symbol) {
    return defaultName;
  }
  const cleanSym = symbol ? symbol.trim() : "";
  if (NIFTY50_COMPANY_NAMES[cleanSym]) {
    return NIFTY50_COMPANY_NAMES[cleanSym];
  }
  const stripped = cleanSym.replace(/\.NS$/i, "");
  return NIFTY50_COMPANY_NAMES[`${stripped}.NS`] || `${stripped} Ltd.`;
}

