"""
Base Scorer module for quantitative categories.
Provides common interfaces, normalization routines, and metric tracking.
"""

from abc import ABC, abstractmethod
from typing import Dict, Any, List, Optional
import pandas as pd
from backend.stock_scanner.schemas.scanner_schema import ComponentScore


class BaseScorer(ABC):
    """
    Abstract base class for all stock category scorers.
    """

    def __init__(self, name: str, weight: float, max_score: float):
        self.name = name
        self.weight = weight
        self.max_score = max_score

    @abstractmethod
    def calculate(
        self,
        symbol: str,
        indicators: Optional[Any],
        fundamentals: Optional[Any],
        price_df: Optional[pd.DataFrame] = None,
    ) -> ComponentScore:
        """
        Calculates raw score, normalized score, and factor breakdown.
        """
        pass

    def build_component_score(
        self,
        raw_score: float,
        max_possible: float,
        evaluated_fields: List[str],
        missing_fields: List[str],
        positive_factors: List[str],
        negative_factors: List[str],
        sub_metrics: Dict[str, Any],
    ) -> ComponentScore:
        """
        Constructs standardized ComponentScore schema with boundary validation.
        """
        total_fields = len(evaluated_fields) + len(missing_fields)
        coverage = (len(evaluated_fields) / total_fields * 100.0) if total_fields > 0 else 0.0

        # Normalized score on 0-100 scale
        if max_possible > 0:
            normalized = max(0.0, min(100.0, (raw_score / max_possible) * 100.0))
        else:
            normalized = 0.0

        weighted = round(normalized * self.weight, 4)

        return ComponentScore(
            component_name=self.name,
            weight=self.weight,
            raw_score=round(raw_score, 2),
            max_possible_score=round(max_possible, 2),
            normalized_score=round(normalized, 2),
            weighted_score=weighted,
            coverage=round(coverage, 2),
            evaluated_fields=evaluated_fields,
            missing_fields=missing_fields,
            positive_factors=positive_factors,
            negative_factors=negative_factors,
            sub_metrics=sub_metrics,
        )

