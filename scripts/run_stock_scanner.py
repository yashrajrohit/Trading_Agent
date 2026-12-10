"""
Standalone script to execute and report on the Stock Scanner & Quantitative Ranking Engine.
Runs a scan across active Nifty 50 constituents, prints formatted terminal tables,
and verifies output storage and schema validity.

Usage:
    python scripts/run_stock_scanner.py [--universe NIFTY_50] [--top 10]
"""

import sys
import argparse
from pathlib import Path

# Ensure root is in python path
BASE_DIR = Path(__file__).resolve().parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from backend.database.connection import init_db
from backend.stock_scanner.scanner_config import ScannerConfig
from backend.stock_scanner.scanner_service import ScannerService
from backend.stock_scanner.scanner_validator import ScannerValidator
from backend.utils.logger import get_logger

logger = get_logger("run_stock_scanner_script")


def main():
    parser = argparse.ArgumentParser(description="Run Nifty 50 Stock Scanner & Quantitative Ranking Engine.")
    parser.add_argument("--universe", default="NIFTY_50", choices=["NIFTY_50", "NIFTY_100"], help="Universe to scan")
    parser.add_argument("--top", type=int, default=10, help="Number of top candidates to display (default: 10)")
    parser.add_argument("--min-coverage", type=float, default=75.0, help="Minimum overall coverage %")
    parser.add_argument("--min-fundamental-coverage", type=float, default=0.0, help="Minimum fundamental coverage % (default: 0.0)")
    args = parser.parse_args()

    # Ensure database schema is ready
    init_db()

    config = ScannerConfig(
        universe=args.universe,
        shortlist_size=args.top,
        min_overall_coverage=args.min_coverage,
        min_fundamental_coverage=args.min_fundamental_coverage,
    )

    scanner_service = ScannerService()
    print("\n" + "=" * 90)
    print(f"       EXECUTING STOCK SCANNER & QUANTITATIVE RANKING: {args.universe}")
    print(f"       Config Hash: {config.compute_hash()} | Shortlist: Top {args.top} | Min Coverage: {args.min_coverage}%")
    print("=" * 90)

    scan_output = scanner_service.run_scan(universe=args.universe, config=config, save=True)

    summary = scan_output.summary
    print("\n" + "-" * 90)
    print("                           SCAN EXECUTION SUMMARY")
    print("-" * 90)
    print(f"Scan ID               : {summary.scan_id}")
    print(f"Scan Date             : {summary.scan_date}")
    print(f"Universe              : {summary.universe}")
    print(f"Execution Time        : {summary.execution_time_sec:.2f} seconds")
    print(f"Total Constituents    : {summary.total_constituents}")
    print(f"Eligible / Scored     : {summary.eligible_count} / {summary.scored_count}")
    print(f"Excluded Count        : {summary.excluded_count}")
    print(f"Average Score         : {summary.average_overall_score:.2f} / 100")
    print(f"Median Score          : {summary.median_overall_score:.2f} / 100")
    print(f"Top Candidate         : {summary.highest_scoring_stock}")
    print(f"Lowest Candidate      : {summary.lowest_scoring_stock}")

    # Top Shortlist Table
    print("\n" + "=" * 90)
    print(f"                    TOP {len(scan_output.shortlist)} QUANTITATIVELY RANKED STOCKS")
    print("=" * 90)
    header = f"{'Rank':<5} {'Symbol':<14} {'Score':<8} {'Cov %':<7} {'Mom (30)':<9} {'Fund (25)':<10} {'Trnd (20)':<10} {'Vol (15)':<9} {'Volt (10)':<10} {'Verdict':<20}"
    print(header)
    print("-" * 90)

    for item in scan_output.shortlist:
        cs = item.component_scores
        mom_s = f"{cs['momentum'].normalized_score:.1f}" if "momentum" in cs else "N/A"
        fund_s = f"{cs['fundamental'].normalized_score:.1f}" if "fundamental" in cs else "N/A"
        trnd_s = f"{cs['trend'].normalized_score:.1f}" if "trend" in cs else "N/A"
        vol_s = f"{cs['volume_liquidity'].normalized_score:.1f}" if "volume_liquidity" in cs else "N/A"
        volt_s = f"{cs['volatility'].normalized_score:.1f}" if "volatility" in cs else "N/A"

        row = (
            f"{item.rank:<5} "
            f"{item.symbol:<14} "
            f"{item.overall_score:<8.1f} "
            f"{item.overall_coverage:<7.1f} "
            f"{mom_s:<9} "
            f"{fund_s:<10} "
            f"{trnd_s:<10} "
            f"{vol_s:<9} "
            f"{volt_s:<10} "
            f"{item.explanation.verdict.value:<20}"
        )
        print(row)

    print("=" * 90)

    # Detailed Highlight of Top 3 Picks
    print("\n" + "=" * 90)
    print("                   TOP 3 CANDIDATE EXPLANATION HIGHLIGHTS")
    print("=" * 90)
    for top_pick in scan_output.shortlist[:3]:
        print(f"\n[#{top_pick.rank}] {top_pick.symbol} ({top_pick.company_name}) - Score: {top_pick.overall_score:.1f}/100 | Verdict: {top_pick.explanation.verdict.value}")
        print(f"Sector Context: {top_pick.explanation.sector_context}")
        print(f"Summary: {top_pick.explanation.summary}")
        if top_pick.explanation.positive_drivers:
            print("Key Catalysts:")
            for p in top_pick.explanation.positive_drivers[:3]:
                print(f"  (+) {p}")
        if top_pick.explanation.negative_risks:
            print("Cautionary Factors:")
            for n in top_pick.explanation.negative_risks[:2]:
                print(f"  (-) {n}")

    # Excluded Stocks (if any)
    if scan_output.excluded_stocks:
        print("\n" + "=" * 90)
        print(f"                    EXCLUDED CONSTITUENTS ({len(scan_output.excluded_stocks)})")
        print("=" * 90)
        for ex in scan_output.excluded_stocks:
            print(f"Symbol: {ex.symbol:<15} Reason: {ex.exclusion_reason}")
            if ex.missing_fields:
                print(f"  Missing: {ex.missing_fields}")

    # Validation Check
    report = ScannerValidator.validate_scan_output(scan_output)
    print("\n" + "-" * 90)
    print(f"Validation Audit: {'PASS' if report.is_valid else 'FAIL'} ({report.checks_passed} checks passed, {len(report.errors)} errors, {len(report.warnings)} warnings)")
    print("-" * 90 + "\n")


if __name__ == "__main__":
    main()
