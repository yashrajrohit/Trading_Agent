"""
Pydantic schemas for Stock Scanner & Quantitative Ranking Engine.
Defines structured results for component scoring, stock rankings, explanations,
exclusion logs, and universe scan summaries.
"""

from typing import List, Dict, Any, Optional
from enum import Enum
from pydantic import BaseModel, Field
from backend.stock_scanner.scanner_config import ScannerConfig


class ScanVerdict(str, Enum):
    """Qualitative verdict mapped deterministically from overall score."""
    STRONG_BUY_CANDIDATE = "STRONG_BUY_CANDIDATE"      # >= 75.0
    FAVORABLE_BUY_CANDIDATE = "FAVORABLE_BUY_CANDIDATE" # 60.0 - 74.9
    NEUTRAL_ACCUMULATE = "NEUTRAL_ACCUMULATE"          # 45.0 - 59.9
    UNFAVORABLE_AVOID = "UNFAVORABLE_AVOID"            # 30.0 - 44.9
    STRONG_AVOID = "STRONG_AVOID"                      # < 30.0


class EligibilityStatus(str, Enum):
    """Eligibility classification for a constituent stock."""
    ELIGIBLE = "ELIGIBLE"
    ELIGIBLE_PARTIAL = "ELIGIBLE_PARTIAL"
    INACTIVE_CONSTITUENT = "INACTIVE_CONSTITUENT"
    INSUFFICIENT_HISTORY = "INSUFFICIENT_HISTORY"
    MISSING_PRICE_DATA = "MISSING_PRICE_DATA"
    MISSING_INDICATOR_DATA = "MISSING_INDICATOR_DATA"
    STALE_DATA = "STALE_DATA"
    INSUFFICIENT_COVERAGE = "INSUFFICIENT_COVERAGE"
    FAILED_LIQUIDITY_FILTER = "FAILED_LIQUIDITY_FILTER"


class ComponentScore(BaseModel):
    """Score breakdown for a specific quantitative category."""
    component_name: str = Field(..., description="Name: momentum, fundamental, trend, volume_liquidity, volatility")
    weight: float = Field(..., description="Allocated weight in overall model (e.g. 0.30)")
    raw_score: float = Field(..., description="Raw points earned")
    max_possible_score: float = Field(..., description="Maximum possible points for available metrics")
    normalized_score: float = Field(..., ge=0.0, le=100.0, description="Normalized score 0.0 to 100.0")
    weighted_score: float = Field(..., description="normalized_score * weight")
    coverage: float = Field(..., ge=0.0, le=100.0, description="Coverage percentage of required metrics")
    evaluated_fields: List[str] = Field(default_factory=list, description="Fields successfully evaluated")
    missing_fields: List[str] = Field(default_factory=list, description="Fields that were missing/None")
    positive_factors: List[str] = Field(default_factory=list, description="Positive driving factors")
    negative_factors: List[str] = Field(default_factory=list, description="Risks or negative factors")
    sub_metrics: Dict[str, Any] = Field(default_factory=dict, description="Detailed sub-metric key-values")


class ExplanationSummary(BaseModel):
    """Structured, deterministic qualitative explanation for a stock's scan result."""
    verdict: ScanVerdict = Field(..., description="Deterministic qualitative verdict")
    summary: str = Field(..., description="Concise rationale narrative")
    positive_drivers: List[str] = Field(default_factory=list, description="Key positive catalyst bullet points")
    negative_risks: List[str] = Field(default_factory=list, description="Key cautionary risk bullet points")
    sector_context: Optional[str] = Field(default=None, description="Sector-specific evaluation context")


class StockScanResult(BaseModel):
    """Complete scan evaluation and ranking entry for an individual stock."""
    rank: int = Field(..., ge=1, description="Deterministic ordinal ranking in universe")
    symbol: str = Field(..., description="Yahoo Finance symbol (e.g., RELIANCE.NS)")
    nse_symbol: Optional[str] = Field(default=None, description="NSE ticker symbol (e.g., RELIANCE)")
    company_name: str = Field(..., description="Official company name")
    sector: Optional[str] = Field(default=None, description="Company sector")
    industry: Optional[str] = Field(default=None, description="Company industry")
    overall_score: float = Field(..., ge=0.0, le=100.0, description="Composite weighted score 0.0 to 100.0")
    overall_coverage: float = Field(..., ge=0.0, le=100.0, description="Aggregate metric coverage %")
    eligibility_status: str = Field(default="ELIGIBLE", description="Eligibility status")
    component_scores: Dict[str, ComponentScore] = Field(default_factory=dict, description="Component score breakdown")
    explanation: ExplanationSummary = Field(..., description="Grounded qualitative explanation")
    latest_close: Optional[float] = Field(default=None, description="Latest closing price in INR")
    latest_date: Optional[str] = Field(default=None, description="Date of latest processed session")
    average_daily_turnover_cr: Optional[float] = Field(default=None, description="20-day average daily turnover in ₹ Crores")
    metadata: Dict[str, Any] = Field(default_factory=dict, description="Additional context and flags")


class ExcludedStock(BaseModel):
    """Audit log entry for a constituent excluded from ranking."""
    symbol: str = Field(..., description="Constituent symbol")
    company_name: Optional[str] = Field(default=None, description="Company name")
    exclusion_reason: str = Field(..., description="Primary reason for exclusion")
    missing_fields: List[str] = Field(default_factory=list, description="Missing required data fields")
    data_quality_issues: List[str] = Field(default_factory=list, description="Any logged data quality flags")
    details: Optional[str] = Field(default=None, description="Additional debugging context")


class ScanSummary(BaseModel):
    """High-level statistics and metadata for an executed universe scan."""
    scan_id: str = Field(..., description="Unique scan run identifier")
    scan_date: str = Field(..., description="Execution date YYYY-MM-DD")
    universe: str = Field(..., description="Scanned universe name")
    total_constituents: int = Field(..., description="Total universe stocks")
    eligible_count: int = Field(..., description="Stocks passing eligibility criteria")
    scored_count: int = Field(..., description="Stocks successfully scored and ranked")
    excluded_count: int = Field(..., description="Stocks excluded from ranking")
    shortlist_count: int = Field(..., description="Number of stocks in shortlist")
    execution_time_sec: float = Field(..., description="Time taken to execute scan in seconds")
    config_hash: str = Field(..., description="Cryptographic hash of scan parameters")
    average_overall_score: float = Field(..., description="Mean score across scored universe")
    median_overall_score: float = Field(..., description="Median score across scored universe")
    highest_scoring_stock: Optional[str] = Field(default=None, description="Symbol of rank #1 stock")
    lowest_scoring_stock: Optional[str] = Field(default=None, description="Symbol of lowest ranked stock")


class UniverseScanOutput(BaseModel):
    """The complete, authoritative output bundle of a universe scan run."""
    scan_id: str = Field(..., description="Unique run ID")
    scan_date: str = Field(..., description="Execution date YYYY-MM-DD")
    universe: str = Field(..., description="Stock universe")
    config: ScannerConfig = Field(..., description="Scan configuration used")
    summary: ScanSummary = Field(..., description="Summary statistics")
    rankings: List[StockScanResult] = Field(default_factory=list, description="Full ranked universe list")
    shortlist: List[StockScanResult] = Field(default_factory=list, description="Top N shortlisted candidates")
    excluded_stocks: List[ExcludedStock] = Field(default_factory=list, description="List of excluded stocks")
    status: str = Field(default="COMPLETED", description="Run status")

