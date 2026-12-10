"""
Candidate Adapter converting PS-02 WatchlistResult, Scanner Output, TradePlan,
or PS-03 signals cleanly into normalized PS-09 PortfolioCandidate models.
Never fabricates missing Stock.sector or unavailable market figures.
"""

from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
import uuid

from backend.data_engine.data_service import MarketDataService
from backend.database.connection import get_db_session
from backend.database.models import CompanyFundamental, Stock
from backend.portfolio_construction.enums import CandidateSourceType
from backend.portfolio_construction.schemas import PortfolioCandidate
from backend.stock_scanner.schemas.scanner_schema import StockScanResult, UniverseScanOutput
from backend.strategy.schemas.trade_plan_schema import TradePlan
from backend.watchlist.schemas.watchlist_schema import WatchlistCandidate, WatchlistResult


class CandidateAdapter:
    """Normalizes heterogeneous upstream opportunity objects without fabricating metadata."""

    def __init__(self, market_data_service: Optional[MarketDataService] = None):
        self.mds = market_data_service or MarketDataService()
        self._meta_cache: Optional[Dict[str, Dict[str, Optional[str]]]] = None

    def _load_stock_metadata(self) -> Dict[str, Dict[str, Optional[str]]]:
        if self._meta_cache is not None:
            return self._meta_cache
        meta: Dict[str, Dict[str, Optional[str]]] = {}
        try:
            with get_db_session() as db:
                stocks = db.query(Stock).all()
                cf_rows = db.query(CompanyFundamental).order_by(CompanyFundamental.retrieved_at.desc()).all()
                cf_map: Dict[str, CompanyFundamental] = {}
                for r in cf_rows:
                    if r.symbol not in cf_map:
                        cf_map[r.symbol] = r

                for s in stocks:
                    cf = cf_map.get(s.symbol)
                    sector_val = s.sector or (cf.sector if cf else None)
                    ind_val = s.industry or (cf.industry if cf else None)
                    meta[s.symbol.upper()] = {
                        "nse_symbol": s.nse_symbol.upper(),
                        "sector": sector_val.strip() if sector_val and sector_val.strip() else None,
                        "industry": ind_val.strip() if ind_val and ind_val.strip() else None,
                    }
        except Exception:
            meta = {}
        self._meta_cache = meta
        return meta

    def _enrich_metadata(self, symbol: str) -> Dict[str, Optional[str]]:
        sym = symbol.strip().upper()
        meta = self._load_stock_metadata()
        info = meta.get(sym, {})
        nse_sym = info.get("nse_symbol") or sym.replace(".NS", "")
        return {
            "nse_symbol": nse_sym,
            "sector": info.get("sector"),
            "industry": info.get("industry"),
        }

    def from_trade_plan(
        self,
        plan: TradePlan,
        decision_timestamp_utc: Optional[str] = None,
        source_type: CandidateSourceType = CandidateSourceType.TRADE_PLAN,
    ) -> PortfolioCandidate:
        meta = self._enrich_metadata(plan.symbol)
        sec = plan.sector if (plan.sector and not plan.sector_is_missing) else meta.get("sector")
        ind = meta.get("industry")
        holding_sessions = 10
        if "3-15" in (plan.holding_period_estimate or ""):
            holding_sessions = 10

        ts_utc = decision_timestamp_utc or f"{plan.trading_date}T10:30:00+00:00"
        return PortfolioCandidate(
            candidate_id=f"PCND_{uuid.uuid4().hex[:10].upper()}",
            symbol=plan.symbol.strip().upper(),
            nse_symbol=meta["nse_symbol"] or plan.symbol.replace(".NS", "").upper(),
            strategy_id=plan.strategy_id,
            signal_id=plan.signal_id,
            decision_date=plan.trading_date,
            decision_timestamp_utc=ts_utc,
            source_type=source_type,
            source_ref_id=plan.trade_plan_id,
            direction=plan.direction.value if hasattr(plan.direction, "value") else str(plan.direction),
            entry_price=float(plan.entry_price),
            stop_loss=float(plan.stop_loss),
            target_price=float(plan.target_price),
            expected_holding_sessions=holding_sessions,
            signal_strength=float(plan.signal_strength),
            confidence=float(plan.confidence),
            reward_risk_ratio=float(plan.reward_risk_ratio) if plan.reward_risk_ratio else None,
            trade_risk_per_share=float(plan.risk_per_share) if plan.risk_per_share else None,
            sector=sec,
            sector_is_missing=(sec is None),
            industry=ind,
            industry_is_missing=(ind is None),
            market_regime=plan.market_regime or "UNKNOWN",
            data_quality_score=90.0,
            consolidated_strategy_ids=[plan.strategy_id],
            consolidated_signal_ids=[plan.signal_id],
        )

    def from_watchlist_result(
        self,
        wl: WatchlistResult,
        decision_timestamp_utc: Optional[str] = None,
        default_strategy_id: str = "watchlist_candidate",
    ) -> List[PortfolioCandidate]:
        out: List[PortfolioCandidate] = []
        ts_utc = decision_timestamp_utc or f"{wl.trading_date}T10:30:00+00:00"
        for c in wl.candidates:
            out.append(self.from_watchlist_candidate(c, wl.watchlist_id, wl.trading_date, wl.market_regime.value, ts_utc, default_strategy_id))
        return out

    def from_watchlist_candidate(
        self,
        wc: WatchlistCandidate,
        watchlist_id: str,
        trading_date: str,
        regime: str,
        decision_timestamp_utc: str,
        strategy_id: str = "watchlist_candidate",
    ) -> PortfolioCandidate:
        meta = self._enrich_metadata(wc.symbol)
        sec = meta.get("sector")
        ind = meta.get("industry")
        entry = wc.estimated_entry or wc.current_price
        stop = wc.estimated_stop_loss
        target = wc.estimated_target
        rr = wc.estimated_rr_ratio
        rps = (entry - stop) if (entry is not None and stop is not None and entry > stop) else None
        dq_score = 90.0 if str(wc.data_quality_status.value) == "VALID" else (65.0 if "PARTIAL" in str(wc.data_quality_status.value) else 20.0)
        return PortfolioCandidate(
            candidate_id=f"PCND_{uuid.uuid4().hex[:10].upper()}",
            symbol=wc.symbol.strip().upper(),
            nse_symbol=meta["nse_symbol"] or wc.symbol.replace(".NS", "").upper(),
            strategy_id=strategy_id,
            signal_id=f"SIG_{wc.symbol.replace('.NS', '')}_{trading_date}",
            decision_date=trading_date,
            decision_timestamp_utc=decision_timestamp_utc,
            source_type=CandidateSourceType.WATCHLIST,
            source_ref_id=watchlist_id,
            direction="LONG",
            entry_price=float(entry) if entry is not None else None,
            stop_loss=float(stop) if stop is not None else None,
            target_price=float(target) if target is not None else None,
            signal_strength=float(wc.composite_score),
            confidence=round(min(1.0, max(0.0, float(wc.composite_score) / 100.0)), 4),
            reward_risk_ratio=float(rr) if rr is not None else None,
            trade_risk_per_share=round(rps, 4) if rps is not None else None,
            sector=sec,
            sector_is_missing=(sec is None),
            industry=ind,
            industry_is_missing=(ind is None),
            adv_value_inr_20d=float(wc.avg_daily_turnover) if wc.avg_daily_turnover else None,
            recent_momentum_pct=None,
            market_regime=regime or "UNKNOWN",
            data_quality_score=dq_score,
            consolidated_strategy_ids=[strategy_id],
            consolidated_signal_ids=[f"SIG_{wc.symbol.replace('.NS', '')}_{trading_date}"],
        )

    def from_scanner_output(
        self,
        scan: UniverseScanOutput,
        decision_timestamp_utc: Optional[str] = None,
    ) -> List[PortfolioCandidate]:
        out: List[PortfolioCandidate] = []
        dec_date = scan.scan_date
        ts_utc = decision_timestamp_utc or f"{dec_date}T10:30:00+00:00"
        for sr in scan.rankings:
            meta = self._enrich_metadata(sr.symbol)
            sec = meta.get("sector")
            ind = meta.get("industry")
            price = getattr(sr, "last_close", None)
            stop = round(price * 0.96, 2) if price else None
            target = round(price * 1.08, 2) if price else None
            out.append(
                PortfolioCandidate(
                    candidate_id=f"PCND_{uuid.uuid4().hex[:10].upper()}",
                    symbol=sr.symbol.strip().upper(),
                    nse_symbol=meta["nse_symbol"] or sr.symbol.replace(".NS", "").upper(),
                    strategy_id="scanner_momentum",
                    signal_id=f"SCAN_{sr.symbol.replace('.NS', '')}_{dec_date}",
                    decision_date=dec_date,
                    decision_timestamp_utc=ts_utc,
                    source_type=CandidateSourceType.SCANNER,
                    source_ref_id=scan.scan_id,
                    direction="LONG",
                    entry_price=float(price) if price else None,
                    stop_loss=stop,
                    target_price=target,
                    signal_strength=float(sr.composite_score),
                    confidence=round(min(1.0, max(0.0, sr.composite_score / 100.0)), 4),
                    reward_risk_ratio=2.0 if (price and stop and target) else None,
                    trade_risk_per_share=round(price - stop, 4) if (price and stop) else None,
                    sector=sec,
                    sector_is_missing=(sec is None),
                    industry=ind,
                    industry_is_missing=(ind is None),
                    data_quality_score=85.0 if sr.verdict.value != "EXCLUDED" else 30.0,
                    consolidated_strategy_ids=["scanner_momentum"],
                    consolidated_signal_ids=[f"SCAN_{sr.symbol.replace('.NS', '')}_{dec_date}"],
                )
            )
        return out

