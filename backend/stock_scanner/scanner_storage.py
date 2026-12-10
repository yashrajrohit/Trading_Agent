"""
Scanner Storage Engine.
Provides persistent storage and historical retrieval of universe scans
using SQLite relational tables (scanner_runs, stock_rankings) and
atomic Parquet snapshot archives.
"""

from pathlib import Path
from typing import Dict, Any, List, Optional
from datetime import datetime, date
import json
import pandas as pd
from sqlalchemy import desc
from sqlalchemy.orm import Session

from backend.config.settings import settings
from backend.database.connection import get_db_session
from backend.database.models import ScannerRun, StockRankingRecord
from backend.stock_scanner.scanner_config import ScannerConfig
from backend.stock_scanner.schemas.scanner_schema import (
    UniverseScanOutput,
    StockScanResult,
    ExcludedStock,
    ScanSummary,
    ExplanationSummary,
    ComponentScore,
    ScanVerdict,
)
from backend.utils.logger import get_logger

logger = get_logger("scanner_storage")


class ScannerStorage:
    """
    Manages persistence, serialization, and retrieval of stock scans.
    """

    def __init__(self, scans_dir: Optional[Path] = None):
        self.scans_dir = scans_dir or settings.scans_dir
        self.scans_dir.mkdir(parents=True, exist_ok=True)

    def save_scan(self, scan_output: UniverseScanOutput) -> bool:
        """
        Atomically saves scan metadata to SQLite and ranking snapshot to Parquet.
        """
        try:
            # 1. SQLite persistence
            with get_db_session() as session:
                # Check if scan_id already exists
                existing = session.query(ScannerRun).filter_by(scan_id=scan_output.scan_id).first()
                if existing:
                    session.delete(existing)
                    session.flush()

                # Parse scan_date
                s_date = datetime.strptime(scan_output.scan_date, "%Y-%m-%d").date()

                run_record = ScannerRun(
                    scan_id=scan_output.scan_id,
                    scan_date=s_date,
                    universe=scan_output.universe,
                    total_scanned=scan_output.summary.total_constituents,
                    eligible_count=scan_output.summary.eligible_count,
                    excluded_count=scan_output.summary.excluded_count,
                    execution_time_sec=scan_output.summary.execution_time_sec,
                    config_hash=scan_output.summary.config_hash,
                    config_json=json.dumps(scan_output.config.model_dump()),
                    summary_json=json.dumps(scan_output.summary.model_dump()),
                    status=scan_output.status,
                    created_at=datetime.utcnow(),
                )
                session.add(run_record)
                session.flush()

                # Insert ranking records
                for r in scan_output.rankings:
                    rec = StockRankingRecord(
                        scan_id=scan_output.scan_id,
                        scan_date=s_date,
                        symbol=r.symbol,
                        rank=r.rank,
                        overall_score=r.overall_score,
                        coverage=r.overall_coverage,
                        eligibility_status=r.eligibility_status,
                        momentum_score=r.component_scores.get("momentum").normalized_score if "momentum" in r.component_scores else None,
                        fundamental_score=r.component_scores.get("fundamental").normalized_score if "fundamental" in r.component_scores else None,
                        trend_score=r.component_scores.get("trend").normalized_score if "trend" in r.component_scores else None,
                        volume_score=r.component_scores.get("volume_liquidity").normalized_score if "volume_liquidity" in r.component_scores else None,
                        volatility_score=r.component_scores.get("volatility").normalized_score if "volatility" in r.component_scores else None,
                        verdict=r.explanation.verdict.value if hasattr(r.explanation.verdict, "value") else str(r.explanation.verdict),
                        explanation_json=json.dumps(r.explanation.model_dump()),
                        created_at=datetime.utcnow(),
                    )
                    session.add(rec)

                session.commit()
                logger.info(f"Scan '{scan_output.scan_id}' stored in SQLite successfully.")

            # 2. Parquet Snapshot
            self._save_parquet_snapshot(scan_output)
            return True

        except Exception as e:
            logger.error(f"Failed to save scan '{scan_output.scan_id}': {e}", exc_info=True)
            return False

    def _save_parquet_snapshot(self, scan_output: UniverseScanOutput) -> Path:
        """Saves tabular snapshot to Parquet for high-speed analytical queries."""
        rows = []
        for r in scan_output.rankings:
            row = {
                "scan_id": scan_output.scan_id,
                "scan_date": scan_output.scan_date,
                "universe": scan_output.universe,
                "rank": r.rank,
                "symbol": r.symbol,
                "nse_symbol": r.nse_symbol,
                "company_name": r.company_name,
                "sector": r.sector,
                "industry": r.industry,
                "overall_score": r.overall_score,
                "overall_coverage": r.overall_coverage,
                "latest_close": r.latest_close,
                "average_daily_turnover_cr": r.average_daily_turnover_cr,
                "verdict": r.explanation.verdict.value if hasattr(r.explanation.verdict, "value") else str(r.explanation.verdict),
                "summary": r.explanation.summary,
            }
            # Add component normalized scores
            for c_name, cs in r.component_scores.items():
                row[f"{c_name}_score"] = cs.normalized_score
                row[f"{c_name}_coverage"] = cs.coverage
            rows.append(row)

        df = pd.DataFrame(rows)
        filename = f"scan_{scan_output.scan_date}_{scan_output.universe}_{scan_output.scan_id}.parquet"
        file_path = self.scans_dir / filename

        # Atomic write
        temp_path = self.scans_dir / f"{filename}.tmp"
        df.to_parquet(temp_path, index=False, engine="pyarrow")
        temp_path.replace(file_path)

        # Also write/overwrite canonical latest symlink/file
        latest_path = self.scans_dir / f"latest_{scan_output.universe}.parquet"
        df.to_parquet(latest_path, index=False, engine="pyarrow")

        # Save complete JSON bundle for full fidelity reload
        json_path = self.scans_dir / f"scan_{scan_output.scan_date}_{scan_output.universe}_{scan_output.scan_id}.json"
        with open(json_path, "w", encoding="utf-8") as f:
            f.write(scan_output.model_dump_json(indent=2))

        latest_json = self.scans_dir / f"latest_{scan_output.universe}.json"
        with open(latest_json, "w", encoding="utf-8") as f:
            f.write(scan_output.model_dump_json(indent=2))

        logger.info(f"Parquet snapshot saved to: {file_path}")
        return file_path

    def load_latest_scan(self, universe: str = "NIFTY_50") -> Optional[UniverseScanOutput]:
        """Loads the most recent scan output for a given universe."""
        latest_json = self.scans_dir / f"latest_{universe}.json"
        if latest_json.exists():
            try:
                with open(latest_json, "r", encoding="utf-8") as f:
                    data = json.load(f)
                return UniverseScanOutput.model_validate(data)
            except Exception as e:
                logger.warning(f"Error loading {latest_json}: {e}. Falling back to SQLite.")

        with get_db_session() as session:
            run = (
                session.query(ScannerRun)
                .filter_by(universe=universe, status="COMPLETED")
                .order_by(desc(ScannerRun.scan_date), desc(ScannerRun.id))
                .first()
            )
            if run:
                return self.load_scan_by_id(run.scan_id)
        return None

    def load_scan_by_id(self, scan_id: str) -> Optional[UniverseScanOutput]:
        """Loads scan by its unique ID from JSON file or reconstitutes from SQLite."""
        # Check if json archive exists
        matches = list(self.scans_dir.glob(f"*{scan_id}*.json"))
        if matches:
            try:
                with open(matches[0], "r", encoding="utf-8") as f:
                    return UniverseScanOutput.model_validate_json(f.read())
            except Exception as e:
                logger.warning(f"Failed to read json for scan {scan_id}: {e}")

        # Reconstitute from SQLite
        with get_db_session() as session:
            run = session.query(ScannerRun).filter_by(scan_id=scan_id).first()
            if not run:
                return None

            config_dict = json.loads(run.config_json) if run.config_json else {}
            config = ScannerConfig.model_validate(config_dict)

            summary_dict = json.loads(run.summary_json) if run.summary_json else {}
            summary = ScanSummary.model_validate(summary_dict)

            ranking_records = (
                session.query(StockRankingRecord)
                .filter_by(scan_id=scan_id)
                .order_by(StockRankingRecord.rank)
                .all()
            )

            rankings = []
            for rec in ranking_records:
                exp_dict = json.loads(rec.explanation_json) if rec.explanation_json else {}
                exp = ExplanationSummary.model_validate(exp_dict) if exp_dict else ExplanationSummary(
                    verdict=ScanVerdict(rec.verdict or "NEUTRAL_ACCUMULATE"),
                    summary=f"Score: {rec.overall_score}",
                )

                item = StockScanResult(
                    rank=rec.rank,
                    symbol=rec.symbol,
                    company_name=rec.symbol,
                    overall_score=rec.overall_score,
                    overall_coverage=rec.coverage,
                    eligibility_status=rec.eligibility_status,
                    component_scores={},
                    explanation=exp,
                )
                rankings.append(item)

            return UniverseScanOutput(
                scan_id=run.scan_id,
                scan_date=run.scan_date.isoformat(),
                universe=run.universe,
                config=config,
                summary=summary,
                rankings=rankings,
                shortlist=rankings[: config.shortlist_size],
                excluded_stocks=[],
                status=run.status,
            )

    def list_historical_scans(
        self, universe: Optional[str] = None, limit: int = 20
    ) -> List[Dict[str, Any]]:
        """Lists metadata of past scan runs."""
        with get_db_session() as session:
            query = session.query(ScannerRun)
            if universe:
                query = query.filter_by(universe=universe)
            runs = query.order_by(desc(ScannerRun.scan_date), desc(ScannerRun.id)).limit(limit).all()

            results = []
            for r in runs:
                results.append({
                    "scan_id": r.scan_id,
                    "scan_date": r.scan_date.isoformat(),
                    "universe": r.universe,
                    "total_scanned": r.total_scanned,
                    "eligible_count": r.eligible_count,
                    "excluded_count": r.excluded_count,
                    "execution_time_sec": r.execution_time_sec,
                    "config_hash": r.config_hash,
                    "status": r.status,
                    "created_at": r.created_at.isoformat() if r.created_at else None,
                })
            return results

    def compare_scans(self, scan_id_newer: str, scan_id_older: str) -> Dict[str, Any]:
        """
        Compares two scans and computes rank drift, score changes, new entrants, and dropouts.
        """
        s_newer = self.load_scan_by_id(scan_id_newer)
        s_older = self.load_scan_by_id(scan_id_older)

        if not s_newer or not s_older:
            return {"error": "One or both scan IDs could not be loaded"}

        newer_map = {r.symbol: r for r in s_newer.rankings}
        older_map = {r.symbol: r for r in s_older.rankings}

        newer_shortlist = {r.symbol for r in s_newer.shortlist}
        older_shortlist = {r.symbol for r in s_older.shortlist}

        new_shortlist_entrants = list(newer_shortlist - older_shortlist)
        dropped_from_shortlist = list(older_shortlist - newer_shortlist)

        rank_changes = []
        for symbol, n_item in newer_map.items():
            if symbol in older_map:
                o_item = older_map[symbol]
                rank_diff = o_item.rank - n_item.rank  # Positive means improved rank
                score_diff = round(n_item.overall_score - o_item.overall_score, 2)
                rank_changes.append({
                    "symbol": symbol,
                    "newer_rank": n_item.rank,
                    "older_rank": o_item.rank,
                    "rank_change": rank_diff,
                    "newer_score": n_item.overall_score,
                    "older_score": o_item.overall_score,
                    "score_change": score_diff,
                })

        # Sort by biggest positive rank improvement
        rank_changes.sort(key=lambda x: x["rank_change"], reverse=True)

        return {
            "newer_scan_id": scan_id_newer,
            "older_scan_id": scan_id_older,
            "newer_date": s_newer.scan_date,
            "older_date": s_older.scan_date,
            "universe": s_newer.universe,
            "new_shortlist_entrants": new_shortlist_entrants,
            "dropped_from_shortlist": dropped_from_shortlist,
            "biggest_gainers": rank_changes[:5],
            "biggest_decliners": sorted(rank_changes, key=lambda x: x["rank_change"])[:5],
            "all_rank_changes": rank_changes,
        }

