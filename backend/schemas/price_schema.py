"""
Pydantic Schemas for Historical Price Data.
"""

from datetime import date
from typing import Optional, List
from pydantic import BaseModel, Field, ConfigDict


class PriceRecord(BaseModel):
    """Normalized daily OHLCV price record."""
    model_config = ConfigDict(from_attributes=True)

    symbol: str = Field(description="Ticker symbol, e.g., 'RELIANCE.NS'")
    date: str = Field(description="ISO trading date string YYYY-MM-DD")
    open: float = Field(description="Opening price")
    high: float = Field(description="Highest price of session")
    low: float = Field(description="Lowest price of session")
    close: float = Field(description="Closing price")
    adj_close: Optional[float] = Field(default=None, description="Adjusted closing price")
    volume: int = Field(description="Trading volume")
    adjustment_basis: str = Field(default="unadjusted_with_adj_close", description="Price adjustment basis")


class PriceHistoryQuery(BaseModel):
    """Query parameter model for historical price extraction."""
    symbol: str
    start_date: Optional[date] = None
    end_date: Optional[date] = None


class PriceValidationResult(BaseModel):
    """Validation report summary for historical price dataset."""
    symbol: str
    total_records: int
    is_valid: bool
    status: str  # VALID, PARTIAL, STALE, INVALID
    issues: List[str] = Field(default_factory=list)
    earliest_date: Optional[str] = None
    latest_date: Optional[str] = None

