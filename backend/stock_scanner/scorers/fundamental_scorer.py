"""
Fundamental Scorer for Stock Scanner.
Sector-aware valuation, profitability, growth, and leverage scoring.
Distinguishes between Banks/NBFC/Financials and Non-Financial industrial/tech companies.
Allocates up to 25 raw points (25% total portfolio weight).
"""

from typing import Dict, Any, List, Optional
import pandas as pd
import numpy as np

from backend.stock_scanner.scorers.base_scorer import BaseScorer
from backend.stock_scanner.schemas.scanner_schema import ComponentScore


class FundamentalScorer(BaseScorer):
    """
    Evaluates fundamental metrics with sector-appropriate models.
    """

    FINANCIAL_SECTORS = {
        "financial services",
        "financials",
        "banking",
        "banks",
        "insurance",
        "capital markets",
    }

    def __init__(self, weight: float = 0.25):
        super().__init__(name="fundamental", weight=weight, max_score=25.0)

    def _is_financial_company(self, sector: Optional[str], industry: Optional[str]) -> bool:
        sec = (sector or "").strip().lower()
        ind = (industry or "").strip().lower()

        if sec in self.FINANCIAL_SECTORS:
            return True
        for term in ["bank", "finance", "nbfc", "insurance", "asset management"]:
            if term in sec or term in ind:
                return True
        return False

    def calculate(
        self,
        symbol: str,
        indicators: Optional[Any] = None,
        fundamentals: Optional[Any] = None,
        price_df: Optional[pd.DataFrame] = None,
    ) -> ComponentScore:
        evaluated_fields = []
        missing_fields = []
        positive_factors = []
        negative_factors = []
        sub_metrics = {}

        raw_score = 0.0
        max_possible = 0.0

        if fundamentals is None:
            return self.build_component_score(
                raw_score=0.0,
                max_possible=self.max_score,
                evaluated_fields=[],
                missing_fields=["fundamentals"],
                positive_factors=[],
                negative_factors=["Company fundamentals unavailable"],
                sub_metrics={},
            )

        f = fundamentals
        sector = getattr(f, "sector", None)
        industry = getattr(f, "industry", None)
        is_financial = self._is_financial_company(sector, industry)
        sub_metrics["is_financial_company"] = is_financial

        pe = getattr(f, "trailing_pe", None) or getattr(f, "forward_pe", None)
        pb = getattr(f, "price_to_book", None)
        roe = getattr(f, "return_on_equity", None)
        roa = getattr(f, "return_on_assets", None)
        profit_margin = getattr(f, "profit_margin", None) or getattr(f, "operating_margin", None)
        rev_growth = getattr(f, "revenue_growth", None) or getattr(f, "quarterly_revenue_growth", None)
        debt_to_equity = getattr(f, "debt_to_equity", None)
        ev_ebitda = getattr(f, "enterprise_to_ebitda", None)

        if is_financial:
            # =================================================================
            # MODEL A: Banks and Financial Institutions (5 x 5 pts = 25 pts)
            # =================================================================

            # 1. ROE (5 pts)
            max_possible += 5.0
            if roe is not None and not np.isnan(roe):
                evaluated_fields.append("return_on_equity")
                roe_pct = roe * 100.0 if roe < 1.0 else roe
                sub_metrics["roe_pct"] = round(roe_pct, 2)
                if roe_pct >= 15.0:
                    raw_score += 5.0
                    positive_factors.append(f"High Return on Equity (ROE: {roe_pct:.1f}%)")
                elif roe_pct >= 10.0:
                    raw_score += 3.5
                    positive_factors.append(f"Healthy Return on Equity (ROE: {roe_pct:.1f}%)")
                elif roe_pct > 0.0:
                    raw_score += 1.5
                else:
                    negative_factors.append(f"Negative Return on Equity (ROE: {roe_pct:.1f}%)")
            else:
                missing_fields.append("return_on_equity")

            # 2. ROA (5 pts) - Crucial quality indicator for banks (asset quality)
            max_possible += 5.0
            if roa is not None and not np.isnan(roa):
                evaluated_fields.append("return_on_assets")
                roa_pct = roa * 100.0 if roa < 0.20 else roa
                sub_metrics["roa_pct"] = round(roa_pct, 2)
                if roa_pct >= 1.5:
                    raw_score += 5.0
                    positive_factors.append(f"Superior banking asset return (ROA: {roa_pct:.2f}%)")
                elif roa_pct >= 1.0:
                    raw_score += 3.5
                    positive_factors.append(f"Solid banking asset return (ROA: {roa_pct:.2f}%)")
                elif roa_pct > 0.0:
                    raw_score += 1.5
                else:
                    negative_factors.append(f"Weak Return on Assets (ROA: {roa_pct:.2f}%)")
            else:
                missing_fields.append("return_on_assets")

            # 3. Profit Margin (5 pts)
            max_possible += 5.0
            if profit_margin is not None and not np.isnan(profit_margin):
                evaluated_fields.append("profit_margin")
                pm_pct = profit_margin * 100.0 if profit_margin < 1.0 else profit_margin
                sub_metrics["profit_margin_pct"] = round(pm_pct, 2)
                if pm_pct >= 20.0:
                    raw_score += 5.0
                    positive_factors.append(f"Strong net profit margin ({pm_pct:.1f}%)")
                elif pm_pct >= 10.0:
                    raw_score += 3.5
                    positive_factors.append(f"Healthy net margin ({pm_pct:.1f}%)")
                elif pm_pct > 0:
                    raw_score += 1.5
                else:
                    negative_factors.append(f"Negative operating margins ({pm_pct:.1f}%)")
            else:
                missing_fields.append("profit_margin")

            # 4. Valuation: Price to Earnings (P/E) (5 pts)
            max_possible += 5.0
            if pe is not None and not np.isnan(pe) and pe > 0:
                evaluated_fields.append("pe_ratio")
                sub_metrics["pe_ratio"] = round(float(pe), 2)
                if 10.0 <= pe <= 22.0:
                    raw_score += 5.0
                    positive_factors.append(f"Attractive financial sector valuation (P/E: {pe:.1f})")
                elif pe < 10.0:
                    raw_score += 4.0
                    positive_factors.append(f"Low valuation multiple (P/E: {pe:.1f})")
                elif 22.0 < pe <= 32.0:
                    raw_score += 3.0
                    positive_factors.append(f"Moderate valuation premium (P/E: {pe:.1f})")
                else:
                    raw_score += 1.0
                    negative_factors.append(f"Elevated valuation multiple (P/E: {pe:.1f})")
            else:
                missing_fields.append("pe_ratio")

            # 5. Valuation: Price to Book (P/B) (5 pts)
            max_possible += 5.0
            if pb is not None and not np.isnan(pb) and pb > 0:
                evaluated_fields.append("price_to_book")
                sub_metrics["price_to_book"] = round(float(pb), 2)
                if 1.0 <= pb <= 3.0:
                    raw_score += 5.0
                    positive_factors.append(f"Comfortable Price-to-Book ratio ({pb:.2f}x)")
                elif pb < 1.0:
                    raw_score += 4.0
                    positive_factors.append(f"Trading below book value ({pb:.2f}x)")
                elif 3.0 < pb <= 4.5:
                    raw_score += 3.0
                else:
                    raw_score += 1.0
                    negative_factors.append(f"High Price-to-Book multiple ({pb:.2f}x)")
            else:
                missing_fields.append("price_to_book")

        else:
            # =================================================================
            # MODEL B: Non-Financial Enterprises (5 x 5 pts = 25 pts)
            # =================================================================

            # 1. Profitability: ROE (5 pts)
            max_possible += 5.0
            if roe is not None and not np.isnan(roe):
                evaluated_fields.append("return_on_equity")
                roe_pct = roe * 100.0 if roe < 1.0 else roe
                sub_metrics["roe_pct"] = round(roe_pct, 2)
                if roe_pct >= 18.0:
                    raw_score += 5.0
                    positive_factors.append(f"High Return on Equity (ROE: {roe_pct:.1f}%)")
                elif roe_pct >= 12.0:
                    raw_score += 3.5
                    positive_factors.append(f"Healthy Return on Equity (ROE: {roe_pct:.1f}%)")
                elif roe_pct > 0.0:
                    raw_score += 1.5
                else:
                    negative_factors.append(f"Negative Return on Equity (ROE: {roe_pct:.1f}%)")
            else:
                missing_fields.append("return_on_equity")

            # 2. Operating & Profit Margins (5 pts)
            max_possible += 5.0
            if profit_margin is not None and not np.isnan(profit_margin):
                evaluated_fields.append("profit_margin")
                pm_pct = profit_margin * 100.0 if profit_margin < 1.0 else profit_margin
                sub_metrics["profit_margin_pct"] = round(pm_pct, 2)
                if pm_pct >= 15.0:
                    raw_score += 5.0
                    positive_factors.append(f"Strong operating profit margin ({pm_pct:.1f}%)")
                elif pm_pct >= 8.0:
                    raw_score += 3.5
                    positive_factors.append(f"Stable operating margin ({pm_pct:.1f}%)")
                elif pm_pct > 0.0:
                    raw_score += 1.5
                else:
                    negative_factors.append(f"Subdued or negative margin ({pm_pct:.1f}%)")
            else:
                missing_fields.append("profit_margin")

            # 3. Revenue Growth (5 pts)
            max_possible += 5.0
            if rev_growth is not None and not np.isnan(rev_growth):
                evaluated_fields.append("revenue_growth")
                rg_pct = rev_growth * 100.0 if abs(rev_growth) < 1.0 else rev_growth
                sub_metrics["revenue_growth_pct"] = round(rg_pct, 2)
                if rg_pct >= 12.0:
                    raw_score += 5.0
                    positive_factors.append(f"Robust top-line revenue growth (+{rg_pct:.1f}%)")
                elif rg_pct >= 5.0:
                    raw_score += 3.5
                    positive_factors.append(f"Moderate revenue growth (+{rg_pct:.1f}%)")
                elif rg_pct > 0.0:
                    raw_score += 2.0
                else:
                    negative_factors.append(f"Contracting revenue growth ({rg_pct:.1f}%)")
            else:
                missing_fields.append("revenue_growth")

            # 4. Valuation Multiples (P/E or EV/EBITDA) (5 pts)
            max_possible += 5.0
            val_pts = 0.0
            if pe is not None and not np.isnan(pe) and pe > 0:
                evaluated_fields.append("pe_ratio")
                sub_metrics["pe_ratio"] = round(float(pe), 2)
                if 12.0 <= pe <= 30.0:
                    val_pts = 5.0
                    positive_factors.append(f"Favorable valuation multiple (P/E: {pe:.1f})")
                elif pe < 12.0:
                    val_pts = 4.0
                    positive_factors.append(f"Deep value valuation (P/E: {pe:.1f})")
                elif 30.0 < pe <= 50.0:
                    val_pts = 3.0
                else:
                    val_pts = 1.0
                    negative_factors.append(f"Rich valuation multiple (P/E: {pe:.1f})")
            elif ev_ebitda is not None and not np.isnan(ev_ebitda) and ev_ebitda > 0:
                evaluated_fields.append("enterprise_to_ebitda")
                sub_metrics["enterprise_to_ebitda"] = round(float(ev_ebitda), 2)
                if ev_ebitda <= 15.0:
                    val_pts = 4.5
                    positive_factors.append(f"Reasonable EV/EBITDA ({ev_ebitda:.1f}x)")
                else:
                    val_pts = 2.0
            else:
                missing_fields.append("pe_ratio")

            raw_score += val_pts

            # 5. Financial Health: Debt-to-Equity (5 pts)
            max_possible += 5.0
            if debt_to_equity is not None and not np.isnan(debt_to_equity):
                evaluated_fields.append("debt_to_equity")
                # Normalize: in yfinance, debt_to_equity is often formatted as percentage e.g. 50 means 0.50
                de = debt_to_equity / 100.0 if debt_to_equity > 5.0 else debt_to_equity
                sub_metrics["debt_to_equity"] = round(float(de), 2)
                if de <= 0.30:
                    raw_score += 5.0
                    positive_factors.append(f"Pristine balance sheet: virtually debt-free (D/E: {de:.2f})")
                elif de <= 0.80:
                    raw_score += 4.0
                    positive_factors.append(f"Conservative leverage profile (D/E: {de:.2f})")
                elif de <= 1.50:
                    raw_score += 2.0
                else:
                    raw_score += 0.5
                    negative_factors.append(f"Elevated balance sheet leverage (D/E: {de:.2f})")
            else:
                missing_fields.append("debt_to_equity")

        return self.build_component_score(
            raw_score=raw_score,
            max_possible=max_possible,
            evaluated_fields=evaluated_fields,
            missing_fields=missing_fields,
            positive_factors=positive_factors,
            negative_factors=negative_factors,
            sub_metrics=sub_metrics,
        )

