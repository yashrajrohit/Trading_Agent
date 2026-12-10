"""
Watchlist Repository & Storage Engine for PS-02 Pre-Market Watchlist Builder.
Provides transactional SQLite persistence (watchlist_runs, watchlist_candidates,
watchlist_rejected) and atomic JSON + Parquet snapshot storage in data/watchlists/.
"""

import json
from datetime import datetime, date
from pathlib import Path
from typing import Dict, Any, List, Optional
import pandas as pd
from sqlalchemy import desc

from backend.config.settings import settings
from backend.database.connection import get_db_session
from backend.database.models import (
    WatchlistRun,
    WatchlistCandidateRecord,
    WatchlistRejectedRecord,
)
from backend.utils.helpers import atomic_write
from backend.utils.logger import get_logger
from backend.watchlist.schemas.watchlist_schema import WatchlistResult

logger = get_logger("watchlist_storage")


class WatchlistStorage:
    """Manages persistence and historical retrieval of pre-market watchlists."""

    def __init__(self, watchlists_dir: Optional[Path] = None):
        self.watchlists_dir = watchlists_dir or settings.watchlists_dir
        self.watchlists_dir.mkdir(parents=True, exist_ok=True)

    def save_watchlist(self, result: WatchlistResult) -> bool:
        """
        Transactionally persist watchlist run, selected candidates, rejected candidates
        into SQLite and write atomic JSON & Parquet archives.
        """
        try:
            t_date = datetime.strptime(result.trading_date, "%Y-%m-%d").date()

            with get_db_session() as session:
                existing = session.query(WatchlistRun).filter_by(watchlist_id=result.watchlist_id).first()
                if existing:
                    session.delete(existing)
                    session.flush()

                run_row = WatchlistRun(
                    watchlist_id=result.watchlist_id,
                    trading_date=t_date,
                    generated_at=result.generated_at,
                    timezone=result.timezone,
                    universe=result.universe,
                    benchmark=result.benchmark,
                    market_regime=result.market_regime.value,
                    scanner_run_id=result.scanner_run_id,
                    configuration_hash=result.configuration_hash,
                    scoring_profile=result.scoring_profile,
                    candidate_count=result.candidate_count,
                    eligible_count=result.eligible_count,
                    selected_count=result.selected_count,
                    rejected_count=result.rejected_count,
                    status=result.status,
                    data_snapshot_timestamp=result.data_snapshot_timestamp,
                    payload_json=result.model_dump_json(),
                    created_at=datetime.utcnow(),
                )
                session.add(run_row)
                session.flush()

                for cand in result.candidates:
                    c_row = WatchlistCandidateRecord(
                        watchlist_id=result.watchlist_id,
                        trading_date=t_date,
                        symbol=cand.symbol,
                        rank=cand.rank,
                        score=cand.score,
                        setup_type=cand.setup.setup_type.value,
                        data_quality_status=cand.data_quality_status.value,
                        hypothetical_entry=cand.hypothetical_entry,
                        hypothetical_stop=cand.hypothetical_stop,
                        hypothetical_target=cand.hypothetical_target,
                        risk_reward_ratio=cand.risk_reward_ratio,
                        candidate_json=cand.model_dump_json(),
                        created_at=datetime.utcnow(),
                    )
                    session.add(c_row)

                for rej in result.rejected_candidates:
                    r_row = WatchlistRejectedRecord(
                        watchlist_id=result.watchlist_id,
                        trading_date=t_date,
                        symbol=rej.symbol,
                        data_quality_status=rej.data_quality_status.value,
                        rejection_reasons_json=json.dumps([r.value for r in rej.rejection_reasons]),
                        available_metrics_json=json.dumps(rej.available_metrics),
                        created_at=datetime.utcnow(),
                    )
                    session.add(r_row)

                session.commit()
                logger.info(f"Persisted watchlist '{result.watchlist_id}' into SQLite.")

            self._save_snapshots(result)
            return True

        except Exception as exc:
            logger.error(f"Failed to persist watchlist '{result.watchlist_id}': {exc}", exc_info=True)
            return False

    def _save_snapshots(self, result: WatchlistResult) -> None:
        """Atomically save full JSON bundle and tabular Parquet summary."""
        base_name = f"watchlist_{result.trading_date}_{result.universe}_{result.watchlist_id}"
        json_path = self.watchlists_dir / f"{base_name}.json"
        latest_json = self.watchlists_dir / f"latest_{result.universe}.json"

        payload = result.model_dump_json(indent=2)
        atomic_write(json_path, lambda tmp: tmp.write_text(payload, encoding="utf-8"))
        atomic_write(latest_json, lambda tmp: tmp.write_text(payload, encoding="utf-8"))

        # Save Parquet summary if candidates exist (or empty schema-preserving parquet)
        rows = []
        for c in result.candidates:
            rows.append({
                "watchlist_id": result.watchlist_id,
                "trading_date": result.trading_date,
                "universe": result.universe,
                "market_regime": result.market_regime.value,
                "rank": c.rank,
                "symbol": c.symbol,
                "company_name": c.company_name,
                "sector": c.sector,
                "score": c.score,
                "setup_type": c.setup.setup_type.value,
                "setup_quality": c.setup.setup_quality,
                "trend_score": c.score_breakdown.trend_score,
                "momentum_score": c.score_breakdown.momentum_score,
                "relative_strength_score": c.score_breakdown.relative_strength_score,
                "liquidity_score": c.score_breakdown.liquidity_score,
                "volatility_score": c.score_breakdown.volatility_score,
                "hypothetical_entry": c.hypothetical_entry,
                "hypothetical_stop": c.hypothetical_stop,
                "hypothetical_target": c.hypothetical_target,
                "risk_reward_ratio": c.risk_reward_ratio,
                "data_quality_status": c.data_quality_status.value,
            })

        df = pd.DataFrame(rows)
        pq_path = self.watchlists_dir / f"{base_name}.parquet"
        latest_pq = self.watchlists_dir / f"latest_{result.universe}.parquet"
        atomic_write(pq_path, lambda tmp: df.to_parquet(tmp, index=False, engine="pyarrow"))
        atomic_write(latest_pq, lambda tmp: df.to_parquet(tmp, index=False, engine="pyarrow"))

    def load_by_id(self, watchlist_id: str) -> Optional[WatchlistResult]:
        """Retrieve a watchlist by its unique ID."""
        matches = list(self.watchlists_dir.glob(f"*{watchlist_id}*.json"))
        if matches:
            try:
                return WatchlistResult.model_validate_json(matches[0].read_text(encoding="utf-8"))
            except Exception as exc:
                logger.warning(f"Failed to load JSON file {matches[0]}: {exc}")

        with get_db_session() as session:
            row = session.query(WatchlistRun).filter_by(watchlist_id=watchlist_id).first()
            if row and row.payload_json:
                return WatchlistResult.model_validate_json(row.payload_json)
        return None

    def load_by_date(self, trading_date: str, universe: str = "NIFTY_50") -> Optional[WatchlistResult]:
        """Retrieve the most recent watchlist generated for a specific trading date."""
        t_date = datetime.strptime(trading_date, "%Y-%m-%d").date()
        with get_db_session() as session:
            row = (
                session.query(WatchlistRun)
                .filter_by(trading_date=t_date, universe=universe)
                .order_by(desc(WatchlistRun.id))
                .first()
            )
            if row and row.payload_json:
                return WatchlistResult.model_validate_json(row.payload_json)

        matches = sorted(self.watchlists_dir.glob(f"watchlist_{trading_date}_{universe}_*.json"))
        if matches:
            return WatchlistResult.model_validate_json(matches[-1].read_text(encoding="utf-8"))
        return None

    def load_latest(self, universe: str = "NIFTY_50") -> Optional[WatchlistResult]:
        """Retrieve the latest watchlist for the universe."""
        with get_db_session() as session:
            row = (
                session.query(WatchlistRun)
                .filter_by(universe=universe)
                .order_by(desc(WatchlistRun.trading_date), desc(WatchlistRun.id))
                .first()
            )
            if row and row.payload_json:
                return WatchlistResult.model_validate_json(row.payload_json)

        latest_json = self.watchlists_dir / f"latest_{universe}.json"
        if latest_json.exists():
            return WatchlistResult.model_validate_json(latest_json.read_text(encoding="utf-8"))
        return None

    def list_watchlists(self, universe: Optional[str] = None, limit: int = 20) -> List[Dict[str, Any]]:
        """List historical watchlist execution summaries."""
        with get_db_session() as session:
            query = session.query(WatchlistRun)
            if universe:
                query = query.filter_by(universe=universe)
            rows = query.order_by(desc(WatchlistRun.trading_date), desc(WatchlistRun.id)).limit(limit).all()

            return [
                {
                    "watchlist_id": r.watchlist_id,
                    "trading_date": r.trading_date.isoformat(),
                    "generated_at": r.generated_at,
                    "universe": r.universe,
                    "market_regime": r.market_regime,
                    "scoring_profile": r.scoring_profile,
                    "selected_count": r.selected_count,
                    "eligible_count": r.eligible_count,
                    "rejected_count": r.rejected_count,
                    "configuration_hash": r.configuration_hash,
                    "status": r.status,
                }
                for r in rows
            ]

    def compare_watchlists(self, watchlist_id_newer: str, watchlist_id_older: str) -> Dict[str, Any]:
        """Compare two watchlists for additions, removals, and score/rank changes."""
        w_new = self.load_by_id(watchlist_id_newer)
        w_old = self.load_by_id(watchlist_id_older)
        if not w_new or not w_old:
            return {"error": "One or both watchlist IDs not found"}

        new_map = {c.symbol: c for c in w_new.candidates}
        old_map = {c.symbol: c for c in w_old.candidates}

        added = sorted(set(new_map.keys()) - set(old_map.keys()))
        removed = sorted(set(old_map.keys()) - set(new_map.keys()))
        retained = sorted(set(new_map.keys()) & set(old_map.keys()))

        changes = []
        for sym in retained:
            changes.append({
                "symbol": sym,
                "new_rank": new_map[sym].rank,
                "old_rank": old_map[sym].rank,
                "rank_change": old_map[sym].rank - new_map[sym].rank,
                "new_score": new_map[sym].score,
                "old_score": old_map[sym].score,
                "score_change": round(new_map[sym].score - old_map[sym].score, 2),
                "new_setup": new_map[sym].setup.setup_type.value,
                "old_setup": old_map[sym].setup.setup_type.value,
            })

        return {
            "newer_watchlist_id": watchlist_id_newer,
            "older_watchlist_id": watchlist_id_older,
            "newer_date": w_new.trading_date,
            "older_date": w_old.trading_date,
            "regime_transition": f"{w_old.market_regime.value} -> {w_new.market_regime.value}",
            "added_symbols": added,
            "removed_symbols": removed,
            "retained_changes": changes,
        }

