"""
Stock Filter module for querying and segmenting scanned stocks.
Provides filtering functions for sectors, minimum score thresholds, verdicts,
and specific quantitative attributes.
"""

from typing import List, Optional, Callable, Dict, Any
from backend.stock_scanner.schemas.scanner_schema import StockScanResult, ScanVerdict


class StockFilter:
    """
    Utility class for post-scan filtering, grouping, and slice analysis.
    """

    @staticmethod
    def filter_by_min_score(results: List[StockScanResult], min_score: float) -> List[StockScanResult]:
        """Filters results with overall_score >= min_score."""
        return [r for r in results if r.overall_score >= min_score]

    @staticmethod
    def filter_by_sector(results: List[StockScanResult], sector: str) -> List[StockScanResult]:
        """Filters results matching a specific sector (case-insensitive)."""
        sec_lower = sector.strip().lower()
        return [r for r in results if r.sector and r.sector.strip().lower() == sec_lower]

    @staticmethod
    def filter_by_verdict(results: List[StockScanResult], verdict: ScanVerdict) -> List[StockScanResult]:
        """Filters results matching a qualitative verdict."""
        return [r for r in results if r.explanation.verdict == verdict]

    @staticmethod
    def filter_by_component_min(
        results: List[StockScanResult], component_name: str, min_normalized_score: float
    ) -> List[StockScanResult]:
        """Filters results where a specific component scored >= min_normalized_score."""
        filtered = []
        for r in results:
            comp = r.component_scores.get(component_name)
            if comp and comp.normalized_score >= min_normalized_score:
                filtered.append(r)
        return filtered

    @staticmethod
    def filter_custom(
        results: List[StockScanResult], predicate: Callable[[StockScanResult], bool]
    ) -> List[StockScanResult]:
        """Applies a custom boolean filter predicate."""
        return [r for r in results if predicate(r)]

    @staticmethod
    def get_sector_summary(results: List[StockScanResult]) -> Dict[str, Dict[str, Any]]:
        """Computes aggregate scoring summary per sector."""
        sectors: Dict[str, List[StockScanResult]] = {}
        for r in results:
            sec = r.sector or "Unknown"
            if sec not in sectors:
                sectors[sec] = []
            sectors[sec].append(r)

        summary = {}
        for sec, items in sectors.items():
            scores = [i.overall_score for i in items]
            summary[sec] = {
                "count": len(items),
                "avg_score": round(sum(scores) / len(scores), 2),
                "top_stock": max(items, key=lambda x: x.overall_score).symbol,
                "symbols": [i.symbol for i in items],
            }
        return summary

