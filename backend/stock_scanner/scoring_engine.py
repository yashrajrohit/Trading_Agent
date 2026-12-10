"""
Scoring Engine for Stock Scanner.
Coordinates all quantitative component scorers, applies coverage thresholds,
and computes coverage-normalized composite scores.
"""

from typing import Dict, Any, List, Optional, Tuple
import pandas as pd
import numpy as np

from backend.stock_scanner.scanner_config import ScannerConfig
from backend.stock_scanner.scorers.momentum_scorer import MomentumScorer
from backend.stock_scanner.scorers.fundamental_scorer import FundamentalScorer
from backend.stock_scanner.scorers.trend_scorer import TrendScorer
from backend.stock_scanner.scorers.volume_scorer import VolumeScorer
from backend.stock_scanner.scorers.volatility_scorer import VolatilityScorer
from backend.stock_scanner.schemas.scanner_schema import ComponentScore, EligibilityStatus
from backend.utils.logger import get_logger

logger = get_logger("scoring_engine")


class StockScoreResult:
    """Internal container for multi-component scoring output."""

    def __init__(
        self,
        symbol: str,
        overall_score: float,
        overall_coverage: float,
        fundamental_coverage: float,
        technical_coverage: float,
        is_coverage_sufficient: bool,
        coverage_failure_reason: Optional[str],
        component_scores: Dict[str, ComponentScore],
    ):
        self.symbol = symbol
        self.overall_score = overall_score
        self.overall_coverage = overall_coverage
        self.fundamental_coverage = fundamental_coverage
        self.technical_coverage = technical_coverage
        self.is_coverage_sufficient = is_coverage_sufficient
        self.coverage_failure_reason = coverage_failure_reason
        self.component_scores = component_scores


class ScoringEngine:
    """
    Central engine orchestrating the 5 quantitative category scorers.
    """

    def __init__(self, config: Optional[ScannerConfig] = None):
        self.config = config or ScannerConfig()
        self.momentum_scorer = MomentumScorer(weight=self.config.weight_momentum)
        self.fundamental_scorer = FundamentalScorer(weight=self.config.weight_fundamental)
        self.trend_scorer = TrendScorer(weight=self.config.weight_trend)
        self.volume_scorer = VolumeScorer(weight=self.config.weight_volume_liquidity)
        self.volatility_scorer = VolatilityScorer(weight=self.config.weight_volatility)

    def score_stock(
        self,
        symbol: str,
        indicators: Optional[Any],
        fundamentals: Optional[Any],
        price_df: Optional[pd.DataFrame] = None,
    ) -> StockScoreResult:
        """
        Executes all 5 category scorers and calculates coverage-normalized overall score.
        """
        # 1. Execute individual scorers
        momentum_score = self.momentum_scorer.calculate(symbol, indicators, fundamentals, price_df)
        fundamental_score = self.fundamental_scorer.calculate(symbol, indicators, fundamentals, price_df)
        trend_score = self.trend_scorer.calculate(symbol, indicators, fundamentals, price_df)
        volume_score = self.volume_scorer.calculate(symbol, indicators, fundamentals, price_df)
        volatility_score = self.volatility_scorer.calculate(symbol, indicators, fundamentals, price_df)

        component_scores: Dict[str, ComponentScore] = {
            "momentum": momentum_score,
            "fundamental": fundamental_score,
            "trend": trend_score,
            "volume_liquidity": volume_score,
            "volatility": volatility_score,
        }

        # 2. Coverage calculation
        # Overall coverage is weighted sum of component coverage
        overall_cov = sum(cs.weight * cs.coverage for cs in component_scores.values())
        fund_cov = fundamental_score.coverage

        # Technical coverage is weighted sum of the 4 technical components
        tech_weights = (
            self.config.weight_momentum
            + self.config.weight_trend
            + self.config.weight_volume_liquidity
            + self.config.weight_volatility
        )
        tech_cov = (
            (
                self.config.weight_momentum * momentum_score.coverage
                + self.config.weight_trend * trend_score.coverage
                + self.config.weight_volume_liquidity * volume_score.coverage
                + self.config.weight_volatility * volatility_score.coverage
            )
            / tech_weights
            if tech_weights > 0
            else 0.0
        )

        # 3. Check coverage thresholds
        is_coverage_sufficient = True
        failure_reasons = []

        if overall_cov < self.config.min_overall_coverage:
            is_coverage_sufficient = False
            failure_reasons.append(
                f"Overall coverage {overall_cov:.1f}% below minimum {self.config.min_overall_coverage:.1f}%"
            )

        if fund_cov < self.config.min_fundamental_coverage:
            is_coverage_sufficient = False
            failure_reasons.append(
                f"Fundamental coverage {fund_cov:.1f}% below minimum {self.config.min_fundamental_coverage:.1f}%"
            )

        if tech_cov < self.config.min_technical_coverage:
            is_coverage_sufficient = False
            failure_reasons.append(
                f"Technical coverage {tech_cov:.1f}% below minimum {self.config.min_technical_coverage:.1f}%"
            )

        # 4. Coverage-aware denominator normalization
        # Sum of (weight * normalized_score) / sum of active weights
        active_weights = 0.0
        weighted_sum = 0.0

        for cs in component_scores.values():
            if cs.coverage > 0:
                active_weights += cs.weight
                weighted_sum += cs.weight * cs.normalized_score

        if active_weights > 0:
            overall_score = weighted_sum / active_weights
        else:
            overall_score = 0.0

        overall_score = round(max(0.0, min(100.0, overall_score)), 2)

        return StockScoreResult(
            symbol=symbol,
            overall_score=overall_score,
            overall_coverage=round(overall_cov, 2),
            fundamental_coverage=round(fund_cov, 2),
            technical_coverage=round(tech_cov, 2),
            is_coverage_sufficient=is_coverage_sufficient,
            coverage_failure_reason="; ".join(failure_reasons) if failure_reasons else None,
            component_scores=component_scores,
        )

