"""
Unit and integration tests for ScannerStorage, ScannerService, and StockFilter.
Verifies persistence, retrieval, analytical queries, scan comparisons, and filtering.
"""

import pytest
from pathlib import Path
from backend.stock_scanner.scanner_config import ScannerConfig
from backend.stock_scanner.scanner_storage import ScannerStorage
from backend.stock_scanner.scanner_service import ScannerService
from backend.stock_scanner.stock_filter import StockFilter
from backend.stock_scanner.schemas.scanner_schema import (
    UniverseScanOutput,
    StockScanResult,
    ExplanationSummary,
    ScanVerdict,
    ScanSummary,
)


def make_sample_scan_output(scan_id="TEST_SCAN_1", date_str="2026-11-06", score_offset=0.0):
    cfg = ScannerConfig(universe="NIFTY_50", shortlist_size=2)
    rankings = [
        StockScanResult(
            rank=1,
            symbol="ALPHA.NS",
            company_name="Alpha Ltd",
            sector="Technology",
            overall_score=85.0 + score_offset,
            overall_coverage=100.0,
            component_scores={},
            explanation=ExplanationSummary(verdict=ScanVerdict.STRONG_BUY_CANDIDATE, summary="Alpha setup"),
        ),
        StockScanResult(
            rank=2,
            symbol="BETA.NS",
            company_name="Beta Bank",
            sector="Financial Services",
            overall_score=75.0 + score_offset,
            overall_coverage=100.0,
            component_scores={},
            explanation=ExplanationSummary(verdict=ScanVerdict.STRONG_BUY_CANDIDATE, summary="Beta setup"),
        ),
    ]
    summary = ScanSummary(
        scan_id=scan_id,
        scan_date=date_str,
        universe="NIFTY_50",
        total_constituents=2,
        eligible_count=2,
        scored_count=2,
        excluded_count=0,
        shortlist_count=2,
        execution_time_sec=0.5,
        config_hash=cfg.compute_hash(),
        average_overall_score=80.0 + score_offset,
        median_overall_score=80.0 + score_offset,
        highest_scoring_stock="ALPHA.NS",
        lowest_scoring_stock="BETA.NS",
    )
    return UniverseScanOutput(
        scan_id=scan_id,
        scan_date=date_str,
        universe="NIFTY_50",
        config=cfg,
        summary=summary,
        rankings=rankings,
        shortlist=rankings,
        excluded_stocks=[],
    )


def test_scanner_storage_atomic_save_and_reload(tmp_path):
    storage = ScannerStorage(scans_dir=tmp_path / "scans")
    output = make_sample_scan_output(scan_id="SCAN_STORAGE_TEST")

    success = storage.save_scan(output)
    assert success is True

    # Reload from storage
    reloaded = storage.load_scan_by_id("SCAN_STORAGE_TEST")
    assert reloaded is not None
    assert reloaded.scan_id == "SCAN_STORAGE_TEST"
    assert len(reloaded.rankings) == 2
    assert reloaded.rankings[0].symbol == "ALPHA.NS"


def test_scanner_storage_compare_scans(tmp_path):
    storage = ScannerStorage(scans_dir=tmp_path / "scans")
    scan_1 = make_sample_scan_output(scan_id="SCAN_V1", date_str="2026-11-05", score_offset=0.0)
    scan_2 = make_sample_scan_output(scan_id="SCAN_V2", date_str="2026-11-06", score_offset=2.5)

    storage.save_scan(scan_1)
    storage.save_scan(scan_2)

    diff = storage.compare_scans(scan_id_newer="SCAN_V2", scan_id_older="SCAN_V1")
    assert "error" not in diff
    assert len(diff["all_rank_changes"]) == 2
    alpha_change = [c for c in diff["all_rank_changes"] if c["symbol"] == "ALPHA.NS"][0]
    assert alpha_change["score_change"] == 2.5


def test_stock_filter_capabilities():
    output = make_sample_scan_output()
    results = output.rankings

    # Filter by minimum score
    high_scorers = StockFilter.filter_by_min_score(results, 80.0)
    assert len(high_scorers) == 1
    assert high_scorers[0].symbol == "ALPHA.NS"

    # Filter by sector
    tech_stocks = StockFilter.filter_by_sector(results, "technology")
    assert len(tech_stocks) == 1
    assert tech_stocks[0].symbol == "ALPHA.NS"

    # Sector summary
    summary = StockFilter.get_sector_summary(results)
    assert "Technology" in summary
    assert "Financial Services" in summary
    assert summary["Technology"]["count"] == 1
    assert summary["Financial Services"]["avg_score"] == 75.0


def test_scanner_service_query_methods():
    svc = ScannerService()
    # Query latest scan
    latest = svc.get_latest_scan()
    assert latest is not None
    assert len(latest.rankings) >= 1

    # Query top stocks
    top_5 = svc.get_top_stocks(n=5)
    assert len(top_5) <= 5
    assert top_5[0].rank == 1

    # Query individual symbol
    top_sym = top_5[0].symbol
    score_res = svc.get_stock_score(top_sym)
    assert score_res is not None
    assert score_res.symbol == top_sym

    # Query breakdown dict
    breakdown = svc.get_stock_breakdown(top_sym)
    assert isinstance(breakdown, dict)
    assert "overall_score" in breakdown
    assert "component_scores" in breakdown

