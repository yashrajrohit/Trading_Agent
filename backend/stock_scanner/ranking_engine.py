"""
Ranking Engine for Stock Scanner.
Applies deterministic multi-level tie-breaking, assigns ordinal ranks,
and extracts shortlists and summary statistics.
"""

from typing import List, Tuple, Optional
import numpy as np

from backend.stock_scanner.scanner_config import ScannerConfig
from backend.stock_scanner.schemas.scanner_schema import (
    StockScanResult,
    ScanSummary,
    ExcludedStock,
)
from backend.utils.logger import get_logger

logger = get_logger("ranking_engine")


class RankingEngine:
    """
    Ranks scored stocks with strict deterministic tie-breakers:
    1. Overall Score (Descending)
    2. Overall Coverage (Descending)
    3. Symbol (Alphabetical Ascending)
    """

    def __init__(self, config: Optional[ScannerConfig] = None):
        self.config = config or ScannerConfig()

    def rank_stocks(
        self,
        scored_candidates: List[StockScanResult],
        excluded_stocks: List[ExcludedStock],
        scan_id: str,
        scan_date: str,
        execution_time_sec: float,
        total_constituents: int,
    ) -> Tuple[List[StockScanResult], List[StockScanResult], ScanSummary]:
        """
        Sorts candidates, assigns unique integer ranks (1..N), extracts shortlist,
        and computes universe statistical summary.
        """
        # Deterministic sort
        # Key: (-score, -coverage, symbol)
        sorted_candidates = sorted(
            scored_candidates,
            key=lambda x: (-x.overall_score, -x.overall_coverage, x.symbol),
        )

        # Assign ordinal ranks (1 to N)
        ranked_results: List[StockScanResult] = []
        for idx, item in enumerate(sorted_candidates, start=1):
            # Update rank
            updated = item.model_copy(update={"rank": idx})
            ranked_results.append(updated)

        # Extract top N shortlist
        shortlist = ranked_results[: self.config.shortlist_size]

        # Calculate summary statistics
        scores = [r.overall_score for r in ranked_results]
        avg_score = round(float(np.mean(scores)), 2) if scores else 0.0
        med_score = round(float(np.median(scores)), 2) if scores else 0.0
        highest = ranked_results[0].symbol if ranked_results else None
        lowest = ranked_results[-1].symbol if ranked_results else None

        summary = ScanSummary(
            scan_id=scan_id,
            scan_date=scan_date,
            universe=self.config.universe,
            total_constituents=total_constituents,
            eligible_count=len(ranked_results),
            scored_count=len(ranked_results),
            excluded_count=len(excluded_stocks),
            shortlist_count=len(shortlist),
            execution_time_sec=round(execution_time_sec, 2),
            config_hash=self.config.compute_hash(),
            average_overall_score=avg_score,
            median_overall_score=med_score,
            highest_scoring_stock=highest,
            lowest_scoring_stock=lowest,
        )

        return ranked_results, shortlist, summary

