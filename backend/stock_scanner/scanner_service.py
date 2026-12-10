"""
Scanner Service.
Central integration facade coordinating MarketDataService, IndicatorService,
EligibilityEngine, ScoringEngine, ExplanationEngine, RankingEngine, and ScannerStorage.
"""

from typing import Dict, Any, List, Optional
from datetime import datetime, date
import time
import uuid
import pandas as pd

from backend.config.settings import settings
from backend.data_engine.data_service import MarketDataService
from backend.indicators.indicator_service import IndicatorService
from backend.stock_scanner.scanner_config import ScannerConfig
from backend.stock_scanner.eligibility_engine import EligibilityEngine
from backend.stock_scanner.scoring_engine import ScoringEngine
from backend.stock_scanner.explanation_engine import ExplanationEngine
from backend.stock_scanner.ranking_engine import RankingEngine
from backend.stock_scanner.scanner_validator import ScannerValidator
from backend.stock_scanner.scanner_storage import ScannerStorage
from backend.stock_scanner.schemas.scanner_schema import (
    UniverseScanOutput,
    StockScanResult,
    ExcludedStock,
    ScanSummary,
    ScanVerdict,
)
from backend.utils.logger import get_logger

logger = get_logger("scanner_service")


class ScannerService:
    """
    Primary interface for the Stock Scanner and Quantitative Ranking Engine.
    """

    def __init__(
        self,
        market_data_service: Optional[MarketDataService] = None,
        indicator_service: Optional[IndicatorService] = None,
        storage: Optional[ScannerStorage] = None,
    ):
        self.market_data_service = market_data_service or MarketDataService()
        self.indicator_service = indicator_service or IndicatorService(market_service=self.market_data_service)
        self.storage = storage or ScannerStorage()

    def run_scan(
        self,
        universe: Optional[str] = None,
        config: Optional[ScannerConfig] = None,
        scan_date: Optional[str] = None,
        save: bool = True,
    ) -> UniverseScanOutput:
        """
        Executes a deterministic end-to-end scan on the configured stock universe.
        """
        start_time = time.perf_counter()
        scan_universe = universe or settings.active_universe
        cfg = config or ScannerConfig(universe=scan_universe)

        # 1. Retrieve active universe constituents
        index_display_name = scan_universe.replace("_", " ")
        constituents = self.market_data_service.get_constituents(index_name=index_display_name)
        if not constituents:
            # Fallback query if index_name differs
            constituents = self.market_data_service.get_constituents()

        total_constituents = len(constituents)
        logger.info(f"Starting universe scan for '{scan_universe}' across {total_constituents} constituents.")

        # 2. Retrieve benchmark data to determine universe reference date
        benchmark_df = self.market_data_service.get_benchmark_data()
        benchmark_latest_date: Optional[date] = None
        if not benchmark_df.empty:
            b_val = benchmark_df["date"].iloc[-1] if "date" in benchmark_df.columns else benchmark_df.index[-1]
            if isinstance(b_val, (datetime, pd.Timestamp)):
                benchmark_latest_date = b_val.date()
            elif isinstance(b_val, date):
                benchmark_latest_date = b_val
            else:
                try:
                    benchmark_latest_date = pd.to_datetime(b_val).date()
                except Exception:
                    benchmark_latest_date = date.today()

        # Determine scan_date string
        if scan_date:
            exec_date_str = scan_date
        elif benchmark_latest_date:
            exec_date_str = benchmark_latest_date.isoformat()
        else:
            exec_date_str = date.today().isoformat()

        scan_id = f"SCAN_{exec_date_str.replace('-', '')}_{uuid.uuid4().hex[:8].upper()}"

        # 3. Instantiate sub-engines
        eligibility_engine = EligibilityEngine(config=cfg)
        scoring_engine = ScoringEngine(config=cfg)
        ranking_engine = RankingEngine(config=cfg)

        scored_candidates: List[StockScanResult] = []
        excluded_stocks: List[ExcludedStock] = []

        # 4. Process each constituent
        for stock_schema in constituents:
            symbol = stock_schema.symbol
            company_dict = {
                "symbol": symbol,
                "company_name": stock_schema.company_name,
                "sector": stock_schema.sector,
                "industry": stock_schema.industry,
                "is_active": stock_schema.is_active,
            }

            # Fetch local historical prices
            price_df = self.market_data_service.get_historical_prices(symbol)

            # Fetch local technical indicators
            latest_indicators = self.indicator_service.get_latest_indicators(symbol)

            # Evaluate eligibility
            eligibility = eligibility_engine.evaluate_stock(
                symbol=symbol,
                company_info=company_dict,
                price_df=price_df,
                latest_indicator_summary=latest_indicators,
                benchmark_latest_date=benchmark_latest_date,
            )

            if not eligibility.is_eligible:
                excluded = eligibility.to_excluded_stock(symbol, stock_schema.company_name)
                excluded_stocks.append(excluded)
                logger.debug(f"Constituent '{symbol}' excluded: {eligibility.reason}")
                continue

            # Fetch company fundamentals
            fundamentals = self.market_data_service.get_company_fundamentals(symbol)

            # Score constituent
            score_res = scoring_engine.score_stock(
                symbol=symbol,
                indicators=latest_indicators,
                fundamentals=fundamentals,
                price_df=price_df,
            )

            # Verify coverage sufficiency
            if not score_res.is_coverage_sufficient:
                excluded = ExcludedStock(
                    symbol=symbol,
                    company_name=stock_schema.company_name,
                    exclusion_reason=f"Insufficient coverage: {score_res.coverage_failure_reason}",
                    missing_fields=[
                        f
                        for cs in score_res.component_scores.values()
                        for f in cs.missing_fields
                    ],
                )
                excluded_stocks.append(excluded)
                continue

            # Generate qualitative explanation and verdict
            explanation = ExplanationEngine.generate_explanation(
                symbol=symbol,
                overall_score=score_res.overall_score,
                component_scores=score_res.component_scores,
                sector=stock_schema.sector,
                industry=stock_schema.industry,
            )

            candidate = StockScanResult(
                rank=1,  # Placeholder rank, assigned deterministically by RankingEngine
                symbol=symbol,
                nse_symbol=stock_schema.nse_symbol,
                company_name=stock_schema.company_name,
                sector=stock_schema.sector,
                industry=stock_schema.industry,
                overall_score=score_res.overall_score,
                overall_coverage=score_res.overall_coverage,
                eligibility_status="ELIGIBLE",
                component_scores=score_res.component_scores,
                explanation=explanation,
                latest_close=eligibility.latest_close,
                latest_date=eligibility.latest_date,
                average_daily_turnover_cr=eligibility.average_daily_turnover_cr,
                metadata={
                    "fundamental_coverage": score_res.fundamental_coverage,
                    "technical_coverage": score_res.technical_coverage,
                },
            )
            scored_candidates.append(candidate)

        # 5. Deterministic ranking and shortlisting
        execution_duration = time.perf_counter() - start_time
        rankings, shortlist, summary = ranking_engine.rank_stocks(
            scored_candidates=scored_candidates,
            excluded_stocks=excluded_stocks,
            scan_id=scan_id,
            scan_date=exec_date_str,
            execution_time_sec=execution_duration,
            total_constituents=total_constituents,
        )

        scan_output = UniverseScanOutput(
            scan_id=scan_id,
            scan_date=exec_date_str,
            universe=scan_universe,
            config=cfg,
            summary=summary,
            rankings=rankings,
            shortlist=shortlist,
            excluded_stocks=excluded_stocks,
            status="COMPLETED",
        )

        # 6. Audit output with ScannerValidator
        validation = ScannerValidator.validate_scan_output(scan_output)
        if not validation.is_valid:
            logger.warning(f"Scan validation warnings/errors: {validation.errors}")

        # 7. Persist results
        if save:
            self.storage.save_scan(scan_output)

        logger.info(
            f"Scan '{scan_id}' completed in {execution_duration:.2f}s. "
            f"Scored {len(rankings)}/{total_constituents} stocks. "
            f"Top stock: {summary.highest_scoring_stock} (Avg Score: {summary.average_overall_score})."
        )
        return scan_output

    def get_latest_scan(self, universe: Optional[str] = None) -> Optional[UniverseScanOutput]:
        """Loads latest scan result for the active universe."""
        u = universe or settings.active_universe
        return self.storage.load_latest_scan(universe=u)

    def get_top_stocks(self, n: int = 10, universe: Optional[str] = None) -> List[StockScanResult]:
        """Returns top N stocks from latest scan."""
        latest = self.get_latest_scan(universe=universe)
        if not latest:
            return []
        return latest.rankings[:n]

    def get_stock_score(self, symbol: str, universe: Optional[str] = None) -> Optional[StockScanResult]:
        """Retrieves scan result for an individual symbol from latest scan."""
        latest = self.get_latest_scan(universe=universe)
        if not latest:
            return None
        sym_norm = symbol.strip().upper()
        if not sym_norm.endswith(".NS") and not sym_norm.startswith("^"):
            sym_norm = f"{sym_norm}.NS"

        for r in latest.rankings:
            if r.symbol.upper() == sym_norm:
                return r
        return None

    def get_stock_breakdown(self, symbol: str, universe: Optional[str] = None) -> Optional[Dict[str, Any]]:
        """Returns detailed component and metric breakdown for a stock."""
        stock_result = self.get_stock_score(symbol, universe=universe)
        if not stock_result:
            return None
        return stock_result.model_dump()

    def get_excluded_stocks(self, universe: Optional[str] = None) -> List[ExcludedStock]:
        """Returns list of excluded stocks from latest scan."""
        latest = self.get_latest_scan(universe=universe)
        if not latest:
            return []
        return latest.excluded_stocks

    def compare_scans(self, scan_id_1: str, scan_id_2: str) -> Dict[str, Any]:
        """Compares two historical scans."""
        return self.storage.compare_scans(scan_id_1, scan_id_2)
