"""
Resumable NSE Historical Disclosure Backfill Coordinator for PS-08A.
Reuses PS-08 NewsIntelligenceService & NSEAnnouncementsProvider strictly without
duplicating HTTP logic, enforces conservative RPM <= 15, tracks per-window checkpoints,
detects survivorship limitations, and computes per-symbol/monthly/yearly coverage.
"""

import time
import uuid
from datetime import datetime, timezone
from typing import Dict, List, Optional

from backend.backtesting.data.historical_universe import HistoricalUniverseProvider
from backend.config.stock_universe import yahoo_to_nse_symbol
from backend.data_engine.data_service import MarketDataService
from backend.event_risk_research.backfill.date_windows import generate_date_windows
from backend.event_risk_research.config import EventRiskResearchConfig
from backend.event_risk_research.enums import (
    BackfillJobStatus,
    CheckpointStatus,
    UniverseBackfillMode,
)
from backend.event_risk_research.exceptions import BackfillCheckpointError
from backend.event_risk_research.persistence.repository import EventRiskRepository
from backend.event_risk_research.schemas import BackfillCheckpointState, BackfillJobState
from backend.news_intelligence.enums import IngestionStatus
from backend.news_intelligence.services.intelligence_service import NewsIntelligenceService


class HistoricalDisclosureBackfillCoordinator:
    """Orchestrates resumable, checkpointed NSE historical corporate disclosure ingestion."""

    def __init__(
        self,
        config: Optional[EventRiskResearchConfig] = None,
        repository: Optional[EventRiskRepository] = None,
        news_service: Optional[NewsIntelligenceService] = None,
        market_data_service: Optional[MarketDataService] = None,
    ):
        self.config = config or EventRiskResearchConfig()
        self.repository = repository or EventRiskRepository()
        self.news_service = news_service or NewsIntelligenceService(market_data_service=market_data_service)
        self.mds = market_data_service or MarketDataService()

    def _resolve_symbols(self, symbols: Optional[List[str]]) -> List[str]:
        if symbols:
            return sorted({yahoo_to_nse_symbol(s) for s in symbols if str(s).strip()})
        active = self.mds.get_active_symbols()
        return sorted({yahoo_to_nse_symbol(s) for s in active if str(s).strip()})

    def create_and_run_backfill(
        self,
        start_date: str,
        end_date: str,
        symbols: Optional[List[str]] = None,
        universe_mode: Optional[UniverseBackfillMode] = None,
        max_windows_to_run: Optional[int] = None,
        stop_after_windows: Optional[int] = None,
    ) -> BackfillJobState:
        """
        Create a backfill job with deterministic symbol x window checkpoints and run it.
        `stop_after_windows` enables controlled bounded pausing & resumability testing.
        """
        mode = universe_mode or self.config.backfill.default_universe_mode
        target_syms = self._resolve_symbols(symbols)
        if not target_syms:
            raise ValueError("No target NSE symbols resolved for historical backfill.")

        windows = generate_date_windows(start_date, end_date, window_days=self.config.backfill.window_days)
        now_utc = datetime.now(timezone.utc).isoformat()
        job_id = f"BFJOB_{start_date.replace('-', '')}_{end_date.replace('-', '')}_{uuid.uuid4().hex[:8].upper()}"

        # Assess honest survivorship bias metadata via PS-02 HistoricalUniverseProvider
        limitations: List[str] = []
        pit = HistoricalUniverseProvider(universe=self.config.universe, market_data_service=self.mds)
        pit.get_all_candidate_symbols_for_range(start_date, end_date)
        if mode == UniverseBackfillMode.CURRENT_NIFTY50_BACKFILL or not pit.is_survivorship_bias_free:
            limitations.append(
                f"Universe mode '{mode.value}' is NOT free from historical survivorship bias for {start_date}..{end_date} "
                f"(PIT provider mode={pit.methodology_label})."
            )

        job = BackfillJobState(
            job_id=job_id,
            universe_mode=mode,
            start_date=start_date,
            end_date=end_date,
            status=BackfillJobStatus.PENDING,
            total_symbols=len(target_syms),
            total_windows=len(target_syms) * len(windows),
            config_hash=self.config.compute_hash(),
            started_at_utc=now_utc,
            limitations=limitations,
        )
        self.repository.save_backfill_job(job)

        for sym in target_syms:
            for w_idx, (w_s, w_e) in enumerate(windows, start=1):
                cp = BackfillCheckpointState(
                    checkpoint_id=f"BFCP_{uuid.uuid4().hex[:10].upper()}",
                    job_id=job_id,
                    nse_symbol=sym,
                    window_index=w_idx,
                    window_start=w_s,
                    window_end=w_e,
                    status=CheckpointStatus.PENDING,
                    updated_at_utc=now_utc,
                )
                self.repository.upsert_checkpoint(cp)

        return self.resume_job(
            job_id=job_id,
            max_windows_to_run=max_windows_to_run,
            stop_after_windows=stop_after_windows,
        )

    def resume_job(
        self,
        job_id: str,
        max_windows_to_run: Optional[int] = None,
        stop_after_windows: Optional[int] = None,
    ) -> BackfillJobState:
        """Resume an interrupted, paused, or partial backfill skipping COMPLETED checkpoints."""
        job = self.repository.get_backfill_job(job_id)
        if job is None:
            raise BackfillCheckpointError(f"Backfill job '{job_id}' not found.")

        checkpoints = self.repository.list_checkpoints(job_id)
        self.news_service.list_sources(sync_db=True)

        job = job.model_copy(update={"status": BackfillJobStatus.RUNNING})
        self.repository.save_backfill_job(job)

        executed_this_call = 0
        budget = stop_after_windows if stop_after_windows is not None else max_windows_to_run

        for cp in checkpoints:
            if cp.status == CheckpointStatus.COMPLETED:
                continue
            if budget is not None and executed_this_call >= budget:
                break

            now_utc = datetime.now(timezone.utc).isoformat()
            try:
                run = self.news_service.ingest_historical_nse(
                    symbol=cp.nse_symbol,
                    start_date=cp.window_start,
                    end_date=cp.window_end,
                    limit=self.config.backfill.per_window_limit,
                )
                ok = run.status != IngestionStatus.FAILED
                upd_cp = cp.model_copy(
                    update={
                        "status": CheckpointStatus.COMPLETED if ok else CheckpointStatus.FAILED,
                        "fetched_count": run.items_fetched,
                        "persisted_count": run.items_persisted,
                        "duplicate_count": run.items_duplicate,
                        "revised_count": run.items_revised,
                        "error_message": run.error_message,
                        "updated_at_utc": now_utc,
                    }
                )
            except Exception as exc:
                upd_cp = cp.model_copy(
                    update={
                        "status": CheckpointStatus.FAILED,
                        "error_message": f"{type(exc).__name__}: {exc}",
                        "updated_at_utc": now_utc,
                    }
                )
            self.repository.upsert_checkpoint(upd_cp)
            executed_this_call += 1
            if self.config.backfill.min_delay_seconds > 0:
                time.sleep(min(self.config.backfill.min_delay_seconds, 1.0))

        # Process newly persisted articles through PS-08 deterministic classifier
        events_proc = 0
        if self.config.backfill.process_after_fetch:
            evs = self.news_service.process_pending(limit=max(200, executed_this_call * 50))
            events_proc = len(evs)

        # Recompute aggregate counters & symbol/monthly/yearly coverage cleanly from DB checkpoints + events
        all_cps = self.repository.list_checkpoints(job_id)
        succ = sum(1 for c in all_cps if c.status == CheckpointStatus.COMPLETED)
        fail = sum(1 for c in all_cps if c.status == CheckpointStatus.FAILED)
        pend = sum(1 for c in all_cps if c.status == CheckpointStatus.PENDING)

        sym_groups: Dict[str, List[BackfillCheckpointState]] = {}
        for c in all_cps:
            sym_groups.setdefault(c.nse_symbol, []).append(c)
        completed_syms = sum(1 for s_cps in sym_groups.values() if all(x.status == CheckpointStatus.COMPLETED for x in s_cps))

        # Aggregate stored event coverage inside job date span
        stored_evs = self.news_service.repository.query_events(
            start_utc=f"{job.start_date}T00:00:00+00:00",
            end_utc=f"{job.end_date}T23:59:59+00:00",
            limit=5000,
        )
        sym_cov: Dict[str, int] = {}
        mon_cov: Dict[str, int] = {}
        yr_cov: Dict[str, int] = {}
        target_sym_set = set(sym_groups.keys())
        for ev in stored_evs:
            nse = (ev.primary_nse_symbol or "").upper()
            if nse and nse in target_sym_set:
                sym_cov[nse] = sym_cov.get(nse, 0) + 1
                day_str = ev.available_at_utc[:10]
                mon_cov[day_str[:7]] = mon_cov.get(day_str[:7], 0) + 1
                yr_cov[day_str[:4]] = yr_cov.get(day_str[:4], 0) + 1

        if pend > 0:
            final_status = BackfillJobStatus.PAUSED
        elif fail > 0 and succ > 0:
            final_status = BackfillJobStatus.PARTIAL
        elif fail > 0 and succ == 0:
            final_status = BackfillJobStatus.FAILED
        else:
            final_status = BackfillJobStatus.COMPLETED

        done_utc = datetime.now(timezone.utc).isoformat() if final_status in {BackfillJobStatus.COMPLETED, BackfillJobStatus.PARTIAL, BackfillJobStatus.FAILED} else None

        final_job = job.model_copy(
            update={
                "status": final_status,
                "completed_symbols": completed_syms,
                "successful_windows": succ,
                "failed_windows": fail,
                "fetched_records": sum(c.fetched_count for c in all_cps),
                "persisted_records": sum(c.persisted_count for c in all_cps),
                "duplicate_records": sum(c.duplicate_count for c in all_cps),
                "revised_records": sum(c.revised_count for c in all_cps),
                "events_processed": job.events_processed + events_proc,
                "completed_at_utc": done_utc,
                "symbol_coverage": sym_cov,
                "monthly_coverage": dict(sorted(mon_cov.items())),
                "yearly_coverage": dict(sorted(yr_cov.items())),
            }
        )
        self.repository.save_backfill_job(final_job)
        return final_job
