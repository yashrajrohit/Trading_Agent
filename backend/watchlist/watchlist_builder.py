"""
Pre-Market Watchlist Builder (Orchestrator & Public Service) for PS-02.
Coordinates MarketDataService, IndicatorService, ScannerService, DataQualityValidator,
MarketRegimeDetector, CandidateScreener, SetupDetector, CandidateScorer,
WatchlistSelector, WatchlistStorage, and WatchlistReportGenerator.

Deterministic, zero-look-ahead, non-executing pre-market candidate pipeline.
"""

from datetime import datetime, date, timedelta
from typing import Dict, Any, List, Optional, Tuple
import time
import pandas as pd

from backend.config.settings import settings
from backend.data_engine.data_service import MarketDataService
from backend.indicators.indicator_service import IndicatorService
from backend.indicators.indicator_config import INDICATOR_ENGINE_VERSION
from backend.stock_scanner.scanner_service import ScannerService
from backend.stock_scanner.schemas.scanner_schema import UniverseScanOutput, StockScanResult
from backend.utils.helpers import (
    get_current_ist_time,
    is_trading_day,
    clean_numeric,
)
from backend.utils.logger import get_logger

from backend.watchlist.watchlist_config import WatchlistConfig
from backend.watchlist.data_quality_validator import DataQualityValidator
from backend.watchlist.market_regime import MarketRegimeDetector
from backend.watchlist.candidate_screener import CandidateScreener
from backend.watchlist.setup_detector import SetupDetector
from backend.watchlist.candidate_scorer import CandidateScorer
from backend.watchlist.watchlist_selector import WatchlistSelector
from backend.watchlist.watchlist_storage import WatchlistStorage
from backend.watchlist.report_generator import WatchlistReportGenerator
from backend.watchlist.schemas.watchlist_schema import (
    WatchlistResult,
    WatchlistCandidate,
    RejectedCandidate,
    DataQualityStatus,
    RejectionReason,
    MarketRegimeType,
)

logger = get_logger("watchlist_builder")


class WatchlistBuilder:
    """
    Central orchestrator and public interface for generating, persisting,
    querying, and reporting PS-02 Pre-Market Watchlists.
    """

    def __init__(
        self,
        market_data_service: Optional[MarketDataService] = None,
        indicator_service: Optional[IndicatorService] = None,
        scanner_service: Optional[ScannerService] = None,
        storage: Optional[WatchlistStorage] = None,
    ):
        self.market_data_service = market_data_service or MarketDataService()
        self.indicator_service = indicator_service or IndicatorService(market_service=self.market_data_service)
        self.scanner_service = scanner_service or ScannerService(
            market_data_service=self.market_data_service,
            indicator_service=self.indicator_service,
        )
        self.storage = storage or WatchlistStorage()

    @staticmethod
    def resolve_cutoff_date(trading_date_str: Optional[str]) -> Tuple[str, date]:
        """
        Determine target trading_date (YYYY-MM-DD) and finalized prior-session cutoff date.
        Pre-market watchlist for `trading_date` ONLY consumes finalized bars strictly `< trading_date`
        to enforce zero look-ahead bias.
        """
        if trading_date_str:
            target_dt = datetime.strptime(trading_date_str, "%Y-%m-%d").date()
        else:
            now_ist = get_current_ist_time()
            target_dt = now_ist.date()

        # Walk back to the most recent completed trading session strictly before target_dt
        cutoff_dt = target_dt - timedelta(days=1)
        while not is_trading_day(cutoff_dt):
            cutoff_dt -= timedelta(days=1)

        return target_dt.isoformat(), cutoff_dt

    @staticmethod
    def _slice_upto_date(df: Optional[pd.DataFrame], cutoff_str: str) -> pd.DataFrame:
        """Strictly filter DataFrame to bars <= cutoff_str for zero look-ahead safety."""
        if df is None or df.empty:
            return pd.DataFrame()
        if "date" in df.columns:
            sliced = df[df["date"].astype(str) <= cutoff_str]
            return sliced.sort_values("date").reset_index(drop=True)
        return df

    def generate_watchlist(
        self,
        trading_date: Optional[str] = None,
        config: Optional[WatchlistConfig] = None,
        scanner_output: Optional[UniverseScanOutput] = None,
        save: bool = True,
        generate_report: bool = True,
    ) -> WatchlistResult:
        """
        Execute the full deterministic Pre-Market Watchlist Builder pipeline.
        """
        t_start = time.perf_counter()
        stage_timings: Dict[str, float] = {}

        cfg = config or WatchlistConfig()
        cfg_hash = cfg.compute_hash()
        target_date_str, cutoff_dt = self.resolve_cutoff_date(trading_date)
        cutoff_str = cutoff_dt.isoformat()
        generated_ts = get_current_ist_time().isoformat()
        watchlist_id = f"WL_{target_date_str.replace('-', '')}_{cfg.scoring_profile[:4].upper()}_{cfg_hash[:8]}"

        logger.info(
            f"[Watchlist] Generation started | watchlist_id={watchlist_id} | "
            f"trading_date={target_date_str} | cutoff_date={cutoff_str} | "
            f"universe={cfg.universe} | profile={cfg.scoring_profile} | config_hash={cfg_hash}"
        )

        # ------------------------------------------------------------------
        # Stage 1: Load Scanner Input (respecting historical cutoff)
        # ------------------------------------------------------------------
        t0 = time.perf_counter()
        explicit_empty_scanner = False
        scanner_map: Dict[str, StockScanResult] = {}
        scanner_run_id: Optional[str] = None
        scanner_version: Optional[str] = None
        constituent_meta: Dict[str, Dict[str, Any]] = {}

        # Load constituent master metadata for company names / sectors
        index_display = cfg.universe.replace("_", " ")
        constituents = self.market_data_service.get_constituents(index_name=index_display)
        if not constituents:
            constituents = self.market_data_service.get_constituents()
        for c in constituents:
            constituent_meta[c.symbol] = {
                "company_name": c.company_name,
                "sector": c.sector,
                "industry": c.industry,
            }

        if scanner_output is not None:
            if not scanner_output.rankings and not scanner_output.excluded_stocks:
                explicit_empty_scanner = True
            else:
                if scanner_output.scan_date <= cutoff_str:
                    scanner_run_id = scanner_output.scan_id
                    scanner_version = f"scanner_cfg_{scanner_output.summary.config_hash}"
                    for r in scanner_output.rankings:
                        scanner_map[r.symbol] = r
        else:
            latest_scan = self.scanner_service.get_latest_scan(universe=cfg.universe)
            if latest_scan is None:
                latest_scan = self.scanner_service.run_scan(universe=cfg.universe, save=False)

            if latest_scan and latest_scan.scan_date <= cutoff_str:
                scanner_run_id = latest_scan.scan_id
                scanner_version = f"scanner_cfg_{latest_scan.summary.config_hash}"
                for r in latest_scan.rankings:
                    scanner_map[r.symbol] = r
            else:
                # Historical mode where latest scan is newer than cutoff_str -> avoid future leakage
                scanner_run_id = "HISTORICAL_POINT_IN_TIME"
                scanner_version = "point_in_time"

        # Candidate symbols come from scanner rankings (if non-historical & available) or active universe
        if explicit_empty_scanner:
            candidate_symbols: List[str] = []
        elif scanner_map:
            candidate_symbols = list(scanner_map.keys())
            # Also include any active universe symbols excluded by scanner so rejection audit captures everything if needed,
            # or restrict to scanner rankings + excluded metadata
            if scanner_output is not None:
                for ex in scanner_output.excluded_stocks:
                    if ex.symbol not in candidate_symbols:
                        candidate_symbols.append(ex.symbol)
            elif latest_scan:
                for ex in latest_scan.excluded_stocks:
                    if ex.symbol not in candidate_symbols:
                        candidate_symbols.append(ex.symbol)
        else:
            candidate_symbols = [c.symbol for c in constituents]

        stage_timings["scanner_load_ms"] = round((time.perf_counter() - t0) * 1000.0, 2)
        logger.info(
            f"[Watchlist] Scanner results loaded | watchlist_id={watchlist_id} | "
            f"scanner_run_id={scanner_run_id} | candidate_count={len(candidate_symbols)}"
        )

        # ------------------------------------------------------------------
        # Stage 2: Batch Load Benchmark & Constituent OHLCV + Indicators (<= cutoff)
        # ------------------------------------------------------------------
        t0 = time.perf_counter()
        raw_bench = self.market_data_service.get_benchmark_data(end_date=cutoff_dt)
        benchmark_df = self._slice_upto_date(raw_bench, cutoff_str)

        raw_prices = (
            self.market_data_service.get_multiple_historical_prices(symbols=candidate_symbols, end_date=cutoff_dt)
            if candidate_symbols
            else {}
        )
        price_map: Dict[str, pd.DataFrame] = {
            sym: self._slice_upto_date(df, cutoff_str) for sym, df in raw_prices.items()
        }
        indicator_map: Dict[str, pd.DataFrame] = {
            sym: self._slice_upto_date(
                self.indicator_service.get_historical_indicators(sym, end_date=cutoff_dt), cutoff_str
            )
            for sym in candidate_symbols
        }
        stage_timings["data_batch_load_ms"] = round((time.perf_counter() - t0) * 1000.0, 2)

        # Determine latest snapshot date observed across data
        latest_obs_dates = [
            str(df["date"].iloc[-1]) for df in price_map.values() if not df.empty and "date" in df.columns
        ]
        if not benchmark_df.empty and "date" in benchmark_df.columns:
            latest_obs_dates.append(str(benchmark_df["date"].iloc[-1]))
        snapshot_ts = max(latest_obs_dates) if latest_obs_dates else None

        is_data_stale = False
        if snapshot_ts:
            try:
                snap_dt = datetime.strptime(snapshot_ts, "%Y-%m-%d").date()
                gap = 0
                cur = snap_dt + timedelta(days=1)
                while cur <= cutoff_dt:
                    if is_trading_day(cur):
                        gap += 1
                    cur += timedelta(days=1)
                is_data_stale = gap > cfg.max_stale_trading_days
            except Exception:
                is_data_stale = True
        else:
            is_data_stale = True

        # ------------------------------------------------------------------
        # Stage 3: Data Quality Validation
        # ------------------------------------------------------------------
        t0 = time.perf_counter()
        validator = DataQualityValidator(cfg)
        quality_map: Dict[str, Any] = {}
        valid_indicator_map: Dict[str, pd.DataFrame] = {}
        rejected_candidates: List[RejectedCandidate] = []
        qa_passed_symbols: List[str] = []

        for sym in candidate_symbols:
            p_df = price_map.get(sym)
            i_df = indicator_map.get(sym)
            qa = validator.validate_candidate(
                symbol=sym,
                price_df=p_df,
                indicator_df=i_df,
                expected_cutoff_date=cutoff_dt,
            )
            quality_map[sym] = qa

            allow_cand = (qa.status == DataQualityStatus.VALID) or (
                qa.status == DataQualityStatus.PARTIALLY_VALID and cfg.allow_partially_valid
            )
            if not allow_cand:
                meta = constituent_meta.get(sym, {})
                rejected_candidates.append(
                    RejectedCandidate(
                        symbol=sym,
                        company_name=meta.get("company_name"),
                        rejection_reasons=qa.rejection_reasons,
                        rejection_details=qa.issue_details,
                        data_quality_status=qa.status,
                        available_metrics={
                            "observed_sessions": qa.observed_sessions,
                            "latest_date": qa.latest_date,
                        },
                    )
                )
            else:
                qa_passed_symbols.append(sym)
                if i_df is not None and not i_df.empty:
                    valid_indicator_map[sym] = i_df

        stage_timings["data_validation_ms"] = round((time.perf_counter() - t0) * 1000.0, 2)
        logger.info(
            f"[Watchlist] Data validation completed | watchlist_id={watchlist_id} | "
            f"passed={len(qa_passed_symbols)} | failed={len(rejected_candidates)}"
        )

        # ------------------------------------------------------------------
        # Stage 4: Market Regime Classification
        # ------------------------------------------------------------------
        t0 = time.perf_counter()
        regime_detector = MarketRegimeDetector(cfg)
        regime_assessment = regime_detector.detect_regime(
            benchmark_df=benchmark_df,
            constituent_indicators=valid_indicator_map,
        )
        stage_timings["regime_detection_ms"] = round((time.perf_counter() - t0) * 1000.0, 2)
        logger.info(
            f"[Watchlist] Market regime classified | watchlist_id={watchlist_id} | "
            f"regime={regime_assessment.regime.value} | strength={regime_assessment.evidence.evidence_strength}"
        )

        # ------------------------------------------------------------------
        # Stage 5: Screening, Setup Detection, Level Estimation, Scoring
        # ------------------------------------------------------------------
        t0_screen = time.perf_counter()
        screener = CandidateScreener(cfg)
        setup_detector = SetupDetector(cfg)
        scorer = CandidateScorer(cfg)

        eligible_candidates: List[WatchlistCandidate] = []

        for sym in qa_passed_symbols:
            p_df = price_map[sym]
            i_df = indicator_map[sym]
            qa = quality_map[sym]
            meta = constituent_meta.get(sym, {})
            scan_rec = scanner_map.get(sym)

            # Screen Stages A-F
            scr_res = screener.screen(
                symbol=sym,
                price_df=p_df,
                indicator_df=i_df,
                benchmark_df=benchmark_df,
            )

            if not scr_res.passed:
                rejected_candidates.append(
                    RejectedCandidate(
                        symbol=sym,
                        company_name=(scan_rec.company_name if scan_rec else meta.get("company_name")),
                        rejection_reasons=scr_res.rejection_reasons,
                        rejection_details=scr_res.failed_stages,
                        data_quality_status=qa.status,
                        available_metrics=scr_res.stage_details.get("liquidity_metrics", {}),
                    )
                )
                continue

            # Detect Setup & Hypothetical Levels
            setup_detail, levels = setup_detector.detect_setup(
                symbol=sym,
                price_df=p_df,
                screening=scr_res,
                market_regime=regime_assessment.regime,
            )

            # Score Candidate
            score_breakdown = scorer.score_candidate(
                symbol=sym,
                screening=scr_res,
                setup=setup_detail,
                market_regime=regime_assessment.regime,
            )

            # Assemble compact candidate record
            details = scr_res.stage_details
            last_ind = i_df.iloc[-1]
            ind_snapshot = {
                "date": str(last_ind["date"]) if "date" in last_ind else None,
                "rsi_14": clean_numeric(last_ind.get("rsi_14")),
                "atr_14": clean_numeric(last_ind.get("atr_14")),
                "sma_20": clean_numeric(last_ind.get("sma_20")),
                "sma_50": clean_numeric(last_ind.get("sma_50")),
                "sma_200": clean_numeric(last_ind.get("sma_200")),
                "macd": clean_numeric(last_ind.get("macd")),
                "macd_signal": clean_numeric(last_ind.get("macd_signal")),
                "relative_volume": clean_numeric(last_ind.get("relative_volume")),
            }

            warnings = list(scr_res.warnings)
            if qa.status == DataQualityStatus.PARTIALLY_VALID:
                warnings.append(f"Partially valid indicator data: missing {qa.missing_indicators[:3]}")
            if not levels.is_valid and levels.explanation:
                warnings.append(levels.explanation)

            industry_val = (scan_rec.industry if scan_rec and scan_rec.industry else meta.get("industry"))
            sector_val = (scan_rec.sector if scan_rec and scan_rec.sector else meta.get("sector")) or industry_val
            company_name = (scan_rec.company_name if scan_rec else meta.get("company_name")) or sym

            cand = WatchlistCandidate(
                symbol=sym,
                company_name=company_name,
                sector=sector_val,
                industry=industry_val,
                rank=1,  # Assigned by WatchlistSelector
                score=score_breakdown.overall_score,
                eligibility_status="ELIGIBLE",
                data_quality_status=qa.status,
                scanner_rank=scan_rec.rank if scan_rec else None,
                scanner_score=scan_rec.overall_score if scan_rec else None,
                scanner_verdict=scan_rec.explanation.verdict.value if scan_rec else None,
                market_metrics=details.get("market_metrics", {}),
                indicator_snapshot=ind_snapshot,
                trend_metrics=details.get("trend_metrics", {}),
                momentum_metrics=details.get("momentum_metrics", {}),
                relative_strength_metrics=details.get("relative_strength_metrics", {}),
                liquidity_metrics=details.get("liquidity_metrics", {}),
                volatility_metrics=details.get("volatility_metrics", {}),
                setup=setup_detail,
                hypothetical_entry=levels.hypothetical_entry,
                hypothetical_stop=levels.hypothetical_stop,
                hypothetical_target=levels.hypothetical_target,
                risk_reward_ratio=levels.risk_reward_ratio,
                invalidation_condition=levels.invalidation_condition or setup_detail.invalidation_condition,
                score_breakdown=score_breakdown,
                explanation=score_breakdown.explanation,
                warnings=warnings,
            )
            eligible_candidates.append(cand)

        stage_timings["screen_setup_score_ms"] = round((time.perf_counter() - t0_screen) * 1000.0, 2)
        logger.info(
            f"[Watchlist] Screening, setup detection & scoring completed | "
            f"watchlist_id={watchlist_id} | eligible_count={len(eligible_candidates)}"
        )

        # ------------------------------------------------------------------
        # Stage 6: Ranking & Watchlist Selection
        # ------------------------------------------------------------------
        t0 = time.perf_counter()
        selector = WatchlistSelector(cfg)
        selected_candidates, selection_rejected = selector.select(eligible_candidates)
        rejected_candidates.extend(selection_rejected)
        stage_timings["ranking_selection_ms"] = round((time.perf_counter() - t0) * 1000.0, 2)

        logger.info(
            f"[Watchlist] Ranking & selection completed | watchlist_id={watchlist_id} | "
            f"selected={len(selected_candidates)} | rejected_total={len(rejected_candidates)}"
        )

        total_duration_ms = round((time.perf_counter() - t_start) * 1000.0, 2)
        stage_timings["total_ms"] = total_duration_ms

        status_str = "COMPLETED" if selected_candidates else "COMPLETED_EMPTY"
        if is_data_stale and candidate_symbols:
            status_str = f"{status_str}_STALE_DATA"

        result = WatchlistResult(
            watchlist_id=watchlist_id,
            trading_date=target_date_str,
            generated_at=generated_ts,
            timezone=cfg.timezone,
            universe=cfg.universe,
            benchmark=cfg.benchmark,
            market_regime=regime_assessment.regime,
            market_regime_evidence=regime_assessment.evidence,
            scanner_run_id=scanner_run_id,
            scanner_version=scanner_version,
            indicator_version=INDICATOR_ENGINE_VERSION,
            data_snapshot_timestamp=snapshot_ts,
            configuration_hash=cfg_hash,
            scoring_profile=cfg.scoring_profile,
            candidate_count=len(candidate_symbols),
            eligible_count=len(eligible_candidates),
            selected_count=len(selected_candidates),
            rejected_count=len(rejected_candidates),
            status=status_str,
            is_data_stale=is_data_stale,
            candidates=selected_candidates,
            rejected_candidates=rejected_candidates,
            generation_metadata={
                "cutoff_date": cutoff_str,
                "market_data_cutoff_ist": cfg.market_data_cutoff_ist,
                "builder_version": cfg.builder_version,
                "stage_timings_ms": stage_timings,
                "execution_duration_sec": round(total_duration_ms / 1000.0, 3),
            },
        )

        # ------------------------------------------------------------------
        # Stage 7: Persistence & Reporting
        # ------------------------------------------------------------------
        if save:
            self.storage.save_watchlist(result)
            logger.info(f"[Watchlist] Watchlist persisted | watchlist_id={watchlist_id}")

        if generate_report and save:
            report_path = WatchlistReportGenerator.save_markdown_report(result, output_dir=self.storage.watchlists_dir)
            logger.info(f"[Watchlist] Report generated | path={report_path}")

        logger.info(
            f"[Watchlist] Generation completed | watchlist_id={watchlist_id} | "
            f"selected={result.selected_count} | duration={total_duration_ms:.1f}ms"
        )
        return result

    # ----------------------------------------------------------------------
    # Public Retrieval & Integration Interfaces for Strategy / Agents / Risk
    # ----------------------------------------------------------------------
    def get_latest_watchlist(self, universe: Optional[str] = None) -> Optional[WatchlistResult]:
        """Retrieve latest persisted watchlist for active universe."""
        return self.storage.load_latest(universe=universe or settings.active_universe)

    def get_watchlist_by_id(self, watchlist_id: str) -> Optional[WatchlistResult]:
        """Retrieve watchlist by unique ID."""
        return self.storage.load_by_id(watchlist_id)

    def get_watchlist_by_date(self, trading_date: str, universe: Optional[str] = None) -> Optional[WatchlistResult]:
        """Retrieve watchlist for a specific trading date."""
        return self.storage.load_by_date(trading_date, universe=universe or settings.active_universe)

    def list_historical_watchlists(self, universe: Optional[str] = None, limit: int = 20) -> List[Dict[str, Any]]:
        """List historical watchlist execution summaries."""
        return self.storage.list_watchlists(universe=universe, limit=limit)

    def get_candidate_for_strategy(self, symbol: str, universe: Optional[str] = None) -> Optional[WatchlistCandidate]:
        """Clean integration interface for downstream Strategy/Risk/Agentic layers."""
        latest = self.get_latest_watchlist(universe=universe)
        if not latest:
            return None
        sym_norm = symbol.strip().upper()
        if not sym_norm.endswith(".NS") and not sym_norm.startswith("^"):
            sym_norm = f"{sym_norm}.NS"
        for c in latest.candidates:
            if c.symbol.upper() == sym_norm:
                return c
        return None
