"""
Standalone PS-08 News, Events & Sentiment Intelligence Pipeline Runner.
Usage:
    python scripts/run_news_intelligence.py --symbol RELIANCE --historical --start-date 2026-07-01 --end-date 2026-08-31
    python scripts/run_news_intelligence.py --ingest-all --export
"""

import argparse
import json
import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from backend.database.connection import init_db
from backend.news_intelligence import NewsIntelligenceConfig, NewsIntelligenceService


def main() -> None:
    parser = argparse.ArgumentParser(description="Run PS-08 News, Events & Sentiment Intelligence pipeline.")
    parser.add_argument("--symbol", default=None, help="Target NSE/Yahoo stock symbol (e.g., RELIANCE).")
    parser.add_argument("--historical", action="store_true", help="Ingest historical NSE disclosures.")
    parser.add_argument("--start-date", default="2026-07-01", help="Start date YYYY-MM-DD.")
    parser.add_argument("--end-date", default="2026-10-31", help="End date YYYY-MM-DD.")
    parser.add_argument("--ingest-all", action="store_true", help="Poll all enabled NSE/RSS/yfinance sources.")
    parser.add_argument("--limit", type=int, default=40, help="Bounded per-provider fetch limit (default: 40).")
    parser.add_argument("--export", action="store_true", help="Export JSON/Markdown/CSV summary reports.")
    args = parser.parse_args()

    init_db()
    ni = NewsIntelligenceService(config=NewsIntelligenceConfig())

    out: dict = {"sources": [s.provider_id for s in ni.list_sources(sync_db=True)]}
    if args.historical and args.symbol:
        run = ni.ingest_historical_nse(args.symbol, start_date=args.start_date, end_date=args.end_date, limit=args.limit)
        out["historical_nse_run"] = run.model_dump(mode="json")
    elif args.ingest_all:
        runs = ni.ingest_all(symbol=args.symbol, limit=args.limit)
        out["ingestion_runs"] = [r.model_dump(mode="json") for r in runs]
    elif args.symbol:
        run = ni.ingest_provider("nse_corporate_announcements", symbol=args.symbol, limit=args.limit)
        out["nse_run"] = run.model_dump(mode="json")

    events = ni.process_pending(limit=args.limit * 2)
    out["processed_events_count"] = len(events)
    if args.export:
        out["exported_reports"] = ni.export_full_intelligence_reports()

    print(json.dumps(out, indent=2, default=str))


if __name__ == "__main__":
    main()

