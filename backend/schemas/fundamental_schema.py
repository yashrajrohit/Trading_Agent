"""
Pydantic Schemas for Company Fundamentals.
"""

from datetime import datetime
from typing import Optional, Dict, Any
from pydantic import BaseModel, Field, ConfigDict


class CompanyFundamentalSchema(BaseModel):
    """
    Standardized fundamental data schema for downstream AI agents and engines.
    Explicitly distinguishes None from 0.0. Never converts missing to zero.
    """
    model_config = ConfigDict(from_attributes=True)

    symbol: str = Field(description="Ticker symbol, e.g. 'RELIANCE.NS'")
    company_name: Optional[str] = Field(default=None)
    sector: Optional[str] = Field(default=None)
    industry: Optional[str] = Field(default=None)
    website: Optional[str] = Field(default=None)
    country: Optional[str] = Field(default=None)
    market_cap: Optional[float] = Field(default=None)
    currency: Optional[str] = Field(default="INR")
    exchange: Optional[str] = Field(default=None)
    business_description: Optional[str] = Field(default=None)

    # Valuation
    trailing_pe: Optional[float] = Field(default=None)
    forward_pe: Optional[float] = Field(default=None)
    price_to_book: Optional[float] = Field(default=None)
    peg_ratio: Optional[float] = Field(default=None)
    eps: Optional[float] = Field(default=None)
    enterprise_value: Optional[float] = Field(default=None)
    enterprise_to_ebitda: Optional[float] = Field(default=None)

    # Profitability
    return_on_equity: Optional[float] = Field(default=None)
    return_on_assets: Optional[float] = Field(default=None)
    profit_margin: Optional[float] = Field(default=None)
    operating_margin: Optional[float] = Field(default=None)
    gross_margin: Optional[float] = Field(default=None)

    # Financial Health
    total_debt: Optional[float] = Field(default=None)
    total_cash: Optional[float] = Field(default=None)
    debt_to_equity: Optional[float] = Field(default=None)
    current_ratio: Optional[float] = Field(default=None)
    quick_ratio: Optional[float] = Field(default=None)
    free_cash_flow: Optional[float] = Field(default=None)

    # Growth
    revenue_growth: Optional[float] = Field(default=None)
    earnings_growth: Optional[float] = Field(default=None)
    quarterly_revenue_growth: Optional[float] = Field(default=None)
    quarterly_earnings_growth: Optional[float] = Field(default=None)

    # Dividend
    dividend_yield: Optional[float] = Field(default=None)
    payout_ratio: Optional[float] = Field(default=None)
    annual_dividend_rate: Optional[float] = Field(default=None)

    retrieved_at: Optional[datetime] = Field(default=None)

    def to_dict_clean(self) -> Dict[str, Any]:
        """Convert to dictionary preserving None values."""
        return self.model_dump()

