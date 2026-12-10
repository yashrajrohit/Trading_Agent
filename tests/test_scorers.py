"""
Unit tests for all 5 Quantitative Scorers:
Momentum, Fundamental (Sector-Aware), Trend, Volume & Liquidity, Volatility Suitability.
"""

from types import SimpleNamespace
import pandas as pd
import pytest

from backend.stock_scanner.scorers.momentum_scorer import MomentumScorer
from backend.stock_scanner.scorers.fundamental_scorer import FundamentalScorer
from backend.stock_scanner.scorers.trend_scorer import TrendScorer
from backend.stock_scanner.scorers.volume_scorer import VolumeScorer
from backend.stock_scanner.scorers.volatility_scorer import VolatilityScorer


def test_momentum_scorer_bullish_profile():
    scorer = MomentumScorer(weight=0.30)
    mock_mom = SimpleNamespace(
        rsi_14=60.0,  # Optimal bullish zone: +10 pts
        macd=15.0,
        macd_signal=10.0,  # macd > signal: +4 pts
        macd_histogram=5.0,  # hist > 0: +3 pts
        macd_bullish_crossover=True,  # crossover: +3 pts -> MACD 10 pts
        macd_bearish_crossover=False,
        roc_10=3.5,  # > 2%: +5 pts
        roc_20=4.5,  # > 3%: +5 pts -> ROC 10 pts
    )
    mock_indicators = SimpleNamespace(momentum=mock_mom)

    res = scorer.calculate("TEST.NS", indicators=mock_indicators)
    assert res.raw_score == 30.0  # Perfect score: 10 + 10 + 10 = 30
    assert res.normalized_score == 100.0
    assert res.weighted_score == 30.0
    assert res.coverage == 100.0
    assert len(res.positive_factors) >= 4


def test_momentum_scorer_bearish_profile():
    scorer = MomentumScorer(weight=0.30)
    mock_mom = SimpleNamespace(
        rsi_14=25.0,  # Deep oversold: +2 pts
        macd=-10.0,
        macd_signal=-5.0,  # macd < signal: 0 pts
        macd_histogram=-5.0,
        macd_bullish_crossover=False,
        macd_bearish_crossover=True,
        roc_10=-4.0,  # Negative: 0 pts
        roc_20=-8.0,  # Negative: 0 pts
    )
    mock_indicators = SimpleNamespace(momentum=mock_mom)

    res = scorer.calculate("TEST.NS", indicators=mock_indicators)
    assert res.raw_score == 2.0
    assert res.normalized_score == round((2.0 / 30.0) * 100.0, 2)
    assert len(res.negative_factors) >= 3


def test_fundamental_scorer_bank_sector_awareness():
    """Verify banks are evaluated under banking model without debt-to-equity penalty."""
    scorer = FundamentalScorer(weight=0.25)
    mock_bank = SimpleNamespace(
        sector="Financial Services",
        industry="Banks",
        return_on_equity=0.17,  # 17% -> +5 pts
        return_on_assets=0.021,  # 2.1% -> +5 pts
        profit_margin=0.28,  # 28% -> +5 pts
        trailing_pe=15.0,  # 15x -> +5 pts
        forward_pe=13.0,
        price_to_book=2.2,  # 2.2x -> +5 pts
        debt_to_equity=None,  # Missing, as expected for banks!
    )

    res = scorer.calculate("BANK.NS", fundamentals=mock_bank)
    assert res.sub_metrics["is_financial_company"] is True
    assert res.raw_score == 25.0  # Max score
    assert res.normalized_score == 100.0
    assert "debt_to_equity" not in res.evaluated_fields
    assert "debt_to_equity" not in res.missing_fields  # Not required for banks!


def test_fundamental_scorer_industrial_company():
    """Verify non-financial company evaluates leverage and growth."""
    scorer = FundamentalScorer(weight=0.25)
    mock_ind = SimpleNamespace(
        sector="Technology",
        industry="Software",
        return_on_equity=0.25,  # 25% -> +5 pts
        profit_margin=0.22,  # 22% -> +5 pts
        revenue_growth=0.15,  # 15% -> +5 pts
        trailing_pe=22.0,  # 22x -> +5 pts
        debt_to_equity=15.0,  # 0.15 D/E -> +5 pts
    )

    res = scorer.calculate("TECH.NS", fundamentals=mock_ind)
    assert res.sub_metrics["is_financial_company"] is False
    assert res.raw_score == 25.0
    assert res.normalized_score == 100.0
    assert "debt_to_equity" in res.evaluated_fields


def test_trend_scorer_strong_uptrend():
    scorer = TrendScorer(weight=0.20)
    mock_trend = SimpleNamespace(
        close_above_sma20=True,  # +2.5
        close_above_sma50=True,  # +2.5
        close_above_sma200=True,  # +3.0
        sma20_above_sma50=True,  # +2.0
        sma50_above_sma200=True,  # +2.0
        ema20_above_ema50=True,  # +2.0
        trend_classification="STRONG_UPTREND",  # +6.0
    )
    mock_indicators = SimpleNamespace(trend=mock_trend)

    res = scorer.calculate("TREND.NS", indicators=mock_indicators)
    assert res.raw_score == 20.0
    assert res.normalized_score == 100.0


def test_volume_scorer_accumulation_and_liquidity():
    scorer = VolumeScorer(weight=0.15)
    mock_vol = SimpleNamespace(
        relative_volume=2.0,  # RVOL >= 1.5 -> +5.0 pts
        price_up_volume_up=True,  # Accumulation -> +4.0 pts
        price_down_volume_down=False,
        price_up_volume_down=False,
        price_down_volume_up=False,
        volume_classification="HIGH_VOLUME",  # -> +3.0 pts
    )
    mock_indicators = SimpleNamespace(volume=mock_vol)
    # Price df generating turnover: 500 * 2_500_000 = 125 Cr > 100 Cr -> +3.0 pts
    price_df = pd.DataFrame({
        "close": [500.0] * 20,
        "volume": [2_500_000] * 20,
    })

    res = scorer.calculate("VOL.NS", indicators=mock_indicators, price_df=price_df)
    assert res.raw_score == 15.0
    assert res.normalized_score == 100.0
    assert res.sub_metrics["volume_price_behavior"] == "ACCUMULATION"


def test_volatility_scorer_sweet_spot():
    scorer = VolatilityScorer(weight=0.10)
    mock_volatility = SimpleNamespace(
        atr_14=20.0,  # ATR / Close = 20 / 1000 = 2.0% -> +4.0 pts
        historical_volatility=25.0,  # 25% -> +3.0 pts
        bollinger_bandwidth=0.08,  # Expansion 0.08 -> +3.0 pts
    )
    mock_indicators = SimpleNamespace(volatility=mock_volatility)
    price_df = pd.DataFrame({"close": [1000.0] * 20})

    res = scorer.calculate("VOLT.NS", indicators=mock_indicators, price_df=price_df)
    assert res.raw_score == 10.0
    assert res.normalized_score == 100.0

