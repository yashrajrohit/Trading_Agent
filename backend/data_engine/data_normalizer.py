"""
Data Normalization Module.
Standardizes heterogeneous raw inputs from yfinance and external sources into clean,
predictable, and type-safe schemas for downstream processing.
"""

from datetime import datetime, date
from typing import Dict, Any, List, Optional
import pandas as pd
import numpy as np

from backend.config.settings import settings
from backend.schemas.fundamental_schema import CompanyFundamentalSchema
from backend.utils.helpers import clean_numeric, clean_int, to_ist_date_string
from backend.utils.logger import get_logger

logger = get_logger("data_normalizer")


class DataNormalizer:
    """Normalizes price DataFrames, company fundamentals, and financial statements."""

    @staticmethod
    def normalize_price_dataframe(
        raw_df: pd.DataFrame,
        symbol: str,
        adjustment_basis: Optional[str] = None,
    ) -> pd.DataFrame:
        """
        Normalize a raw price DataFrame from yfinance (Ticker.history or yf.download)
        into a standardized OHLCV DataFrame for a single symbol.
        """
        if raw_df is None or raw_df.empty:
            return pd.DataFrame(columns=[
                "date", "symbol", "open", "high", "low", "close", "adj_close", "volume", "adjustment_basis"
            ])

        df = raw_df.copy()

        # 1. Handle MultiIndex columns from yf.download
        if isinstance(df.columns, pd.MultiIndex):
            # Check levels: either ('Price', 'Ticker') or ('Ticker', 'Price')
            price_level = None
            ticker_level = None
            for idx, name in enumerate(df.columns.names):
                if name and "ticker" in name.lower():
                    ticker_level = idx
                elif name and "price" in name.lower():
                    price_level = idx

            # If symbol is present in columns level 1 or 0
            if symbol in df.columns.get_level_values(1 if ticker_level is None else ticker_level):
                # Extract columns for this symbol
                sub_cols = {}
                for col in df.columns:
                    col_price = col[0] if (ticker_level == 1 or ticker_level is None) else col[1]
                    col_sym = col[1] if (ticker_level == 1 or ticker_level is None) else col[0]
                    if col_sym == symbol:
                        sub_cols[col_price] = df[col]
                df = pd.DataFrame(sub_cols, index=df.index)
            elif symbol in df.columns.get_level_values(0):
                df = df[symbol].copy()

        # 2. Normalize Column Names to lowercase snake_case
        clean_col_map = {}
        for col in df.columns:
            c_str = str(col).strip().lower().replace(" ", "_")
            if "open" in c_str:
                clean_col_map[col] = "open"
            elif "high" in c_str:
                clean_col_map[col] = "high"
            elif "low" in c_str:
                clean_col_map[col] = "low"
            elif "adj" in c_str and "close" in c_str:
                clean_col_map[col] = "adj_close"
            elif "close" in c_str:
                clean_col_map[col] = "close"
            elif "vol" in c_str:
                clean_col_map[col] = "volume"
        df.rename(columns=clean_col_map, inplace=True)

        # Ensure required columns exist
        for req in ["open", "high", "low", "close", "volume"]:
            if req not in df.columns:
                raise ValueError(f"Missing required price column '{req}' in raw data for {symbol}")

        if "adj_close" not in df.columns:
            # If adj_close not present (e.g. from Ticker.history with auto_adjust=True), use close
            df["adj_close"] = df["close"]

        # 3. Normalize Date index / column
        if "Date" in df.columns or "date" in df.columns:
            date_col = "Date" if "Date" in df.columns else "date"
            df["date"] = pd.to_datetime(df[date_col]).dt.strftime("%Y-%m-%d")
        elif isinstance(df.index, pd.DatetimeIndex):
            df["date"] = df.index.strftime("%Y-%m-%d")
        else:
            df["date"] = pd.to_datetime(df.index).strftime("%Y-%m-%d")

        # 4. Standardize types
        df["symbol"] = symbol
        df["open"] = pd.to_numeric(df["open"], errors="coerce")
        df["high"] = pd.to_numeric(df["high"], errors="coerce")
        df["low"] = pd.to_numeric(df["low"], errors="coerce")
        df["close"] = pd.to_numeric(df["close"], errors="coerce")
        df["adj_close"] = pd.to_numeric(df["adj_close"], errors="coerce")
        df["volume"] = pd.to_numeric(df["volume"], errors="coerce").fillna(0).astype(np.int64)
        df["adjustment_basis"] = adjustment_basis or settings.adjustment_basis

        # 5. Order and sort chronologically
        cols = ["date", "symbol", "open", "high", "low", "close", "adj_close", "volume", "adjustment_basis"]
        res_df = df[cols].copy()
        res_df.sort_values(by="date", ascending=True, inplace=True)
        res_df.drop_duplicates(subset=["date", "symbol"], keep="last", inplace=True)
        res_df.reset_index(drop=True, inplace=True)

        return res_df

    @staticmethod
    def normalize_fundamentals(raw_info: Dict[str, Any], symbol: str) -> CompanyFundamentalSchema:
        """
        Normalize raw yfinance info dictionary into CompanyFundamentalSchema.
        Ensures missing fields remain None rather than 0.
        """
        if not raw_info:
            return CompanyFundamentalSchema(symbol=symbol, retrieved_at=datetime.utcnow())

        return CompanyFundamentalSchema(
            symbol=symbol,
            company_name=raw_info.get("longName") or raw_info.get("shortName"),
            sector=raw_info.get("sector"),
            industry=raw_info.get("industry"),
            website=raw_info.get("website"),
            country=raw_info.get("country"),
            market_cap=clean_numeric(raw_info.get("marketCap")),
            currency=raw_info.get("currency") or "INR",
            exchange=raw_info.get("exchange"),
            business_description=raw_info.get("longBusinessSummary"),
            # Valuation
            trailing_pe=clean_numeric(raw_info.get("trailingPE")),
            forward_pe=clean_numeric(raw_info.get("forwardPE")),
            price_to_book=clean_numeric(raw_info.get("priceToBook")),
            peg_ratio=clean_numeric(raw_info.get("pegRatio")),
            eps=clean_numeric(raw_info.get("trailingEps")),
            enterprise_value=clean_numeric(raw_info.get("enterpriseValue")),
            enterprise_to_ebitda=clean_numeric(raw_info.get("enterpriseToEbitda")),
            # Profitability
            return_on_equity=clean_numeric(raw_info.get("returnOnEquity")),
            return_on_assets=clean_numeric(raw_info.get("returnOnAssets")),
            profit_margin=clean_numeric(raw_info.get("profitMargins")),
            operating_margin=clean_numeric(raw_info.get("operatingMargins")),
            gross_margin=clean_numeric(raw_info.get("grossMargins")),
            # Health
            total_debt=clean_numeric(raw_info.get("totalDebt")),
            total_cash=clean_numeric(raw_info.get("totalCash")),
            debt_to_equity=clean_numeric(raw_info.get("debtToEquity")),
            current_ratio=clean_numeric(raw_info.get("currentRatio")),
            quick_ratio=clean_numeric(raw_info.get("quickRatio")),
            free_cash_flow=clean_numeric(raw_info.get("freeCashflow")),
            # Growth
            revenue_growth=clean_numeric(raw_info.get("revenueGrowth")),
            earnings_growth=clean_numeric(raw_info.get("earningsGrowth")),
            quarterly_revenue_growth=clean_numeric(raw_info.get("revenueQuarterlyGrowth")),
            quarterly_earnings_growth=clean_numeric(raw_info.get("earningsQuarterlyGrowth")),
            # Dividend
            dividend_yield=clean_numeric(raw_info.get("dividendYield")),
            payout_ratio=clean_numeric(raw_info.get("payoutRatio")),
            annual_dividend_rate=clean_numeric(raw_info.get("dividendRate")),
            retrieved_at=datetime.utcnow(),
        )

    @staticmethod
    def normalize_financial_statements(
        statement_df: pd.DataFrame,
        symbol: str,
        statement_type: str,
    ) -> List[Dict[str, Any]]:
        """
        Normalize a financial statement DataFrame from yfinance (index=metric, columns=period dates)
        into a list of database-ready row dictionaries.
        """
        if statement_df is None or statement_df.empty:
            return []

        records: List[Dict[str, Any]] = []
        now = datetime.utcnow()

        for period_col in statement_df.columns:
            # Parse period date
            try:
                if isinstance(period_col, (datetime, pd.Timestamp)):
                    period_date = period_col.date()
                else:
                    period_date = pd.to_datetime(period_col).date()
            except Exception:
                continue

            for metric_raw, val in statement_df[period_col].items():
                metric_name = str(metric_raw).strip()
                cleaned_val = clean_numeric(val)
                records.append({
                    "symbol": symbol,
                    "statement_type": statement_type,
                    "period_ending": period_date,
                    "metric_name": metric_name,
                    "metric_value": cleaned_val,
                    "currency": "INR",
                    "retrieved_at": now,
                })

        return records

