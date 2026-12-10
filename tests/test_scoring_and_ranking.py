"""
Unit tests for ScoringEngine, RankingEngine, ExplanationEngine, and ScannerValidator.
Verifies multi-level tie-breaking, coverage gating, verdict generation, and schema audits.
"""

from backend.stock_scanner.scanner_config import ScannerConfig
from backend.stock_scanner.scoring_engine import ScoringEngine
from backend.stock_scanner.ranking_engine import RankingEngine
from backend.stock_scanner.explanation_engine import ExplanationEngine
from backend.stock_scanner.scanner_validator import ScannerValidator
from backend.stock_scanner.schemas.scanner_schema import (
    StockScanResult,
    ComponentScore,
    ExplanationSummary,
    ScanVerdict,
    ExcludedStock,
    UniverseScanOutput,
)


def make_dummy_component_score(name, weight, norm_score, cov=100.0):
    return ComponentScore(
        component_name=name,
        weight=weight,
        raw_score=norm_score * 0.3,
        max_possible_score=30.0,
        normalized_score=norm_score,
        weighted_score=norm_score * weight,
        coverage=cov,
        evaluated_fields=["f1"],
        missing_fields=[],
        positive_factors=[f"{name} bullish"],
        negative_factors=[],
        sub_metrics={},
    )


def test_ranking_engine_deterministic_tie_breaking():
    """
    Tie-breaking hierarchy:
    1. Overall score (descending)
    2. Overall coverage (descending)
    3. Symbol (alphabetical ascending)
    """
    cfg = ScannerConfig(shortlist_size=5)
    ranking_engine = RankingEngine(cfg)

    # 4 candidates:
    # A: Score 80, Cov 90, Sym: 'B_CORP.NS'
    # B: Score 80, Cov 90, Sym: 'A_CORP.NS' -> Should beat B_CORP due to alphabetical order!
    # C: Score 80, Cov 95, Sym: 'Z_CORP.NS' -> Should beat both due to higher coverage (95 > 90)!
    # D: Score 90, Cov 80, Sym: 'M_CORP.NS' -> Should be Rank #1 due to higher score (90 > 80)!

    cands = [
        StockScanResult(
            rank=1,
            symbol="B_CORP.NS",
            company_name="B Corp",
            overall_score=80.0,
            overall_coverage=90.0,
            component_scores={},
            explanation=ExplanationSummary(verdict=ScanVerdict.STRONG_BUY_CANDIDATE, summary=""),
        ),
        StockScanResult(
            rank=1,
            symbol="A_CORP.NS",
            company_name="A Corp",
            overall_score=80.0,
            overall_coverage=90.0,
            component_scores={},
            explanation=ExplanationSummary(verdict=ScanVerdict.STRONG_BUY_CANDIDATE, summary=""),
        ),
        StockScanResult(
            rank=1,
            symbol="Z_CORP.NS",
            company_name="Z Corp",
            overall_score=80.0,
            overall_coverage=95.0,
            component_scores={},
            explanation=ExplanationSummary(verdict=ScanVerdict.STRONG_BUY_CANDIDATE, summary=""),
        ),
        StockScanResult(
            rank=1,
            symbol="M_CORP.NS",
            company_name="M Corp",
            overall_score=90.0,
            overall_coverage=80.0,
            component_scores={},
            explanation=ExplanationSummary(verdict=ScanVerdict.STRONG_BUY_CANDIDATE, summary=""),
        ),
    ]

    ranked, shortlist, summary = ranking_engine.rank_stocks(
        scored_candidates=cands,
        excluded_stocks=[],
        scan_id="TEST_SCAN",
        scan_date="2026-11-06",
        execution_time_sec=0.1,
        total_constituents=4,
    )

    ranked_symbols = [r.symbol for r in ranked]
    assert ranked_symbols == ["M_CORP.NS", "Z_CORP.NS", "A_CORP.NS", "B_CORP.NS"]
    assert [r.rank for r in ranked] == [1, 2, 3, 4]
    assert summary.highest_scoring_stock == "M_CORP.NS"
    assert summary.lowest_scoring_stock == "B_CORP.NS"


def test_explanation_engine_verdicts():
    """Verify deterministic mapping from score to qualitative verdicts."""
    assert ExplanationEngine.determine_verdict(85.0) == ScanVerdict.STRONG_BUY_CANDIDATE
    assert ExplanationEngine.determine_verdict(68.0) == ScanVerdict.FAVORABLE_BUY_CANDIDATE
    assert ExplanationEngine.determine_verdict(52.0) == ScanVerdict.NEUTRAL_ACCUMULATE
    assert ExplanationEngine.determine_verdict(38.0) == ScanVerdict.UNFAVORABLE_AVOID
    assert ExplanationEngine.determine_verdict(22.0) == ScanVerdict.STRONG_AVOID


def test_scanner_validator_detects_ranking_inversion():
    """Validator detects if rankings are inverted or ranks not contiguous."""
    cfg = ScannerConfig(shortlist_size=2)
    cands = [
        StockScanResult(
            rank=1,
            symbol="LOW.NS",
            company_name="Low",
            overall_score=50.0,
            overall_coverage=100.0,
            component_scores={},
            explanation=ExplanationSummary(verdict=ScanVerdict.NEUTRAL_ACCUMULATE, summary="Test"),
        ),
        StockScanResult(
            rank=2,
            symbol="HIGH.NS",
            company_name="High",
            overall_score=80.0,  # INVERSION: rank 2 has higher score than rank 1
            overall_coverage=100.0,
            component_scores={},
            explanation=ExplanationSummary(verdict=ScanVerdict.STRONG_BUY_CANDIDATE, summary="Test"),
        ),
    ]

    scan_out = UniverseScanOutput(
        scan_id="INV_SCAN",
        scan_date="2026-11-06",
        universe="NIFTY_50",
        config=cfg,
        summary=RankingEngine(cfg).rank_stocks(cands, [], "INV_SCAN", "2026-11-06", 0.1, 2)[2],
        rankings=cands,
        shortlist=cands,
        excluded_stocks=[],
    )

    report = ScannerValidator.validate_scan_output(scan_out)
    assert report.is_valid is False
    assert any("Ranking order inversion" in err for err in report.errors)
