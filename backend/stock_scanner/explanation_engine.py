"""
Explanation Engine for Stock Scanner.
Generates deterministic, human-readable qualitative explanations and verdicts
grounded strictly in component scores, factor contributions, and sector models.
"""

from typing import Dict, Any, List, Optional
from backend.stock_scanner.schemas.scanner_schema import (
    ComponentScore,
    ExplanationSummary,
    ScanVerdict,
)


class ExplanationEngine:
    """
    Synthesizes qualitative rationale and deterministic verdicts from quantitative scores.
    """

    @staticmethod
    def determine_verdict(overall_score: float) -> ScanVerdict:
        """Deterministically maps numerical score to qualitative verdict."""
        if overall_score >= 75.0:
            return ScanVerdict.STRONG_BUY_CANDIDATE
        elif overall_score >= 60.0:
            return ScanVerdict.FAVORABLE_BUY_CANDIDATE
        elif overall_score >= 45.0:
            return ScanVerdict.NEUTRAL_ACCUMULATE
        elif overall_score >= 30.0:
            return ScanVerdict.UNFAVORABLE_AVOID
        else:
            return ScanVerdict.STRONG_AVOID

    @classmethod
    def generate_explanation(
        cls,
        symbol: str,
        overall_score: float,
        component_scores: Dict[str, ComponentScore],
        sector: Optional[str] = None,
        industry: Optional[str] = None,
    ) -> ExplanationSummary:
        """
        Builds grounded summary, key positive catalysts, and risk factors.
        """
        verdict = cls.determine_verdict(overall_score)

        # Collect positive drivers and negative risks across components
        # Priority order by component weight: Momentum (0.30), Fundamental (0.25), Trend (0.20), Volume (0.15), Volatility (0.10)
        component_order = ["momentum", "fundamental", "trend", "volume_liquidity", "volatility"]

        positive_drivers: List[str] = []
        negative_risks: List[str] = []

        for comp_name in component_order:
            cs = component_scores.get(comp_name)
            if not cs:
                continue
            for pf in cs.positive_factors:
                if len(positive_drivers) < 5 and pf not in positive_drivers:
                    positive_drivers.append(pf)
            for nf in cs.negative_factors:
                if len(negative_risks) < 4 and nf not in negative_risks:
                    negative_risks.append(nf)

        # Build sector context
        is_financial = False
        fund_comp = component_scores.get("fundamental")
        if fund_comp and fund_comp.sub_metrics.get("is_financial_company"):
            is_financial = True

        if is_financial:
            sector_context = f"Evaluated under Financial Institutions model (ROE/ROA/NIM focus; D/E excluded). Sector: {sector or 'Financials'}."
        else:
            sector_context = f"Evaluated under Non-Financial Industrial model. Sector: {sector or 'General Industry'}."

        # Synthesize concise summary
        trend_cs = component_scores.get("trend")
        mom_cs = component_scores.get("momentum")
        vol_cs = component_scores.get("volume_liquidity")

        trend_regime = (
            trend_cs.sub_metrics.get("trend_classification", "NEUTRAL") if trend_cs else "NEUTRAL"
        )
        rsi_val = mom_cs.sub_metrics.get("rsi_14") if mom_cs else None
        rsi_str = f"RSI {rsi_val:.1f}" if rsi_val else "momentum"

        if verdict == ScanVerdict.STRONG_BUY_CANDIDATE:
            summary = (
                f"{symbol} demonstrates high quantitative conviction (Score: {overall_score:.1f}/100). "
                f"Features strong multi-timeframe trend alignment ({trend_regime}), healthy {rsi_str}, "
                f"and robust institutional volume confirmation."
            )
        elif verdict == ScanVerdict.FAVORABLE_BUY_CANDIDATE:
            summary = (
                f"{symbol} exhibits a favorable quantitative profile (Score: {overall_score:.1f}/100) "
                f"with constructive {trend_regime} characteristics and sound fundamental support."
            )
        elif verdict == ScanVerdict.NEUTRAL_ACCUMULATE:
            summary = (
                f"{symbol} presents a balanced neutral profile (Score: {overall_score:.1f}/100). "
                f"Currently in a {trend_regime} phase; watch for further volume or momentum confirmation."
            )
        elif verdict == ScanVerdict.UNFAVORABLE_AVOID:
            summary = (
                f"{symbol} displays suboptimal metrics (Score: {overall_score:.1f}/100) "
                f"with headwinds in {trend_regime} alignment and softer momentum."
            )
        else:
            summary = (
                f"{symbol} exhibits weak quantitative posture (Score: {overall_score:.1f}/100) "
                f"marked by {trend_regime} deterioration and elevated risk metrics."
            )

        return ExplanationSummary(
            verdict=verdict,
            summary=summary,
            positive_drivers=positive_drivers,
            negative_risks=negative_risks,
            sector_context=sector_context,
        )

