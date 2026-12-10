"""
Pydantic Schemas for Stocks, Index Membership, Financial Statements, and Data Quality Reports.
"""

from datetime import date, datetime
from typing import Optional, List, Dict, Any
from pydantic import BaseModel, Field, ConfigDict


class StockSchema(BaseModel):
    """Schema for Stock Master entity."""
    model_config = ConfigDict(from_attributes=True)

    symbol: str
    nse_symbol: str
    company_name: str
    isin: Optional[str] = None
    industry: Optional[str] = None
    sector: Optional[str] = None
    is_active: bool = True


class IndexMembershipSchema(BaseModel):
    """Schema for Index Membership record."""
    model_config = ConfigDict(from_attributes=True)

    index_name: str
    symbol: str
    is_active: bool = True
    joined_date: Optional[date] = None
    left_date: Optional[date] = None
    source: str
    retrieved_at: datetime


class FinancialStatementItemSchema(BaseModel):
    """Schema for single financial statement row."""
    model_config = ConfigDict(from_attributes=True)

    symbol: str
    statement_type: str  # 'income_statement', 'balance_sheet', 'cash_flow'
    period_ending: date
    metric_name: str
    metric_value: Optional[float] = None
    currency: Optional[str] = "INR"
    retrieved_at: datetime


class DataQualityReportSchema(BaseModel):
    """Comprehensive data quality status report per symbol."""
    symbol: str
    overall_status: str  # VALID, PARTIAL, STALE, INVALID, FAILED
    price_status: str
    fundamental_status: str
    statement_status: str
    missing_fields: List[str] = Field(default_factory=list)
    issues: List[str] = Field(default_factory=list)
    last_price_update: Optional[str] = None
    last_fundamental_update: Optional[str] = None
    last_statement_update: Optional[str] = None


class CollectionSummarySchema(BaseModel):
    """Audit summary of data collection batch."""
    task_name: str
    universe: str
    started_at: datetime
    finished_at: Optional[datetime] = None
    duration_seconds: float = 0.0
    total_symbols: int = 0
    successful: int = 0
    partial: int = 0
    failed: int = 0
    benchmark_status: str = "PENDING"
    records_count: int = 0
    errors: List[str] = Field(default_factory=list)

