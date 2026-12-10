"""
Scanner Validator for Stock Scanner.
Audits mathematical validity, rank integrity, coverage consistency,
and schema invariants of scan results.
"""

from typing import List, Dict, Any, Tuple
import math
from backend.stock_scanner.schemas.scanner_schema import (
    UniverseScanOutput,
    StockScanResult,
    ExcludedStock,
)
from backend.utils.logger import get_logger

logger = get_logger("scanner_validator")


class ValidationReport:
    """Encapsulates results of scanner integrity audit."""

    def __init__(self, is_valid: bool, errors: List[str], warnings: List[str], checks_passed: int):
        self.is_valid = is_valid
        self.errors = errors
        self.warnings = warnings
        self.checks_passed = checks_passed

    def to_dict(self) -> Dict[str, Any]:
        return {
            "is_valid": self.is_valid,
            "errors": self.errors,
            "warnings": self.warnings,
            "checks_passed": self.checks_passed,
        }


class ScannerValidator:
    """
    Performs comprehensive verification of scan outputs.
    """

    @classmethod
    def validate_scan_output(cls, scan_output: UniverseScanOutput) -> ValidationReport:
        errors: List[str] = []
        warnings: List[str] = []
        checks = 0

        # 1. Total constituent count balance
        checks += 1
        expected_total = len(scan_output.rankings) + len(scan_output.excluded_stocks)
        if scan_output.summary.total_constituents != expected_total:
            warnings.append(
                f"Summary total_constituents ({scan_output.summary.total_constituents}) != ranked + excluded ({expected_total})"
            )

        # 2. Shortlist size check
        checks += 1
        expected_shortlist_len = min(scan_output.config.shortlist_size, len(scan_output.rankings))
        if len(scan_output.shortlist) != expected_shortlist_len:
            errors.append(
                f"Shortlist length {len(scan_output.shortlist)} does not match expected {expected_shortlist_len}"
            )

        # 3. Rank continuity and strictly monotonic ordering
        checks += 1
        seen_ranks = set()
        prev_score = float("inf")
        prev_cov = float("inf")

        for idx, item in enumerate(scan_output.rankings, start=1):
            # Check rank sequence
            if item.rank != idx:
                errors.append(f"Stock {item.symbol} has rank {item.rank}, expected contiguous {idx}")
            if item.rank in seen_ranks:
                errors.append(f"Duplicate rank detected: {item.rank} for {item.symbol}")
            seen_ranks.add(item.rank)

            # Check bounds on scores
            checks += 1
            if math.isnan(item.overall_score) or math.isinf(item.overall_score):
                errors.append(f"Stock {item.symbol} has non-finite overall score: {item.overall_score}")
            elif not (0.0 <= item.overall_score <= 100.0):
                errors.append(f"Stock {item.symbol} overall score {item.overall_score} out of bounds [0, 100]")

            # Check coverage bounds
            if not (0.0 <= item.overall_coverage <= 100.0):
                errors.append(f"Stock {item.symbol} overall coverage {item.overall_coverage} out of bounds [0, 100]")

            # Check tie-breaker ordering: score must be <= previous score
            if item.overall_score > prev_score:
                errors.append(
                    f"Ranking order inversion: {item.symbol} score {item.overall_score} > previous score {prev_score}"
                )
            elif item.overall_score == prev_score:
                if item.overall_coverage > prev_cov:
                    errors.append(
                        f"Tie-breaker coverage inversion for score {item.overall_score}: {item.symbol} cov {item.overall_coverage} > prev cov {prev_cov}"
                    )

            prev_score = item.overall_score
            prev_cov = item.overall_coverage

            # Component score integrity
            for comp_name, cs in item.component_scores.items():
                checks += 1
                if not (0.0 <= cs.normalized_score <= 100.0):
                    errors.append(f"{item.symbol} {comp_name} normalized score {cs.normalized_score} out of bounds")
                if not (0.0 <= cs.coverage <= 100.0):
                    errors.append(f"{item.symbol} {comp_name} coverage {cs.coverage} out of bounds")

            # Explanation completeness
            checks += 1
            if not item.explanation.summary:
                errors.append(f"Stock {item.symbol} has empty explanation summary")
            if not item.explanation.verdict:
                errors.append(f"Stock {item.symbol} has missing verdict")

        # 4. Excluded stocks validation
        for ex in scan_output.excluded_stocks:
            checks += 1
            if not ex.exclusion_reason:
                errors.append(f"Excluded stock {ex.symbol} has empty exclusion reason")

        is_valid = len(errors) == 0
        return ValidationReport(
            is_valid=is_valid,
            errors=errors,
            warnings=warnings,
            checks_passed=checks,
        )

