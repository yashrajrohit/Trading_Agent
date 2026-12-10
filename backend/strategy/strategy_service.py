"""
Public Strategy & Trade Planning Service for PS-02.
Callable programmatically by TradingOrchestrator, Backtesting Engine, or CLI.
Communicates exclusively through WatchlistResult, MarketContext, StrategySignal, and TradePlan.
Does NOT depend on Risk Engine internals and does NOT execute trades.
"""

from datetime import datetime
from typing import Optional, Dict, List
import pandas as pd

from backend.data_engine.data_service import MarketDataService
from backend.indicators.indicator_service import IndicatorService
from backend.utils.helpers import get_current_ist_time
from backend.utils.logger import get_logger
from backend.watchlist.schemas.watchlist_schema import WatchlistResult

from backend.strategy.strategy_config import StrategyConfig
from backend.strategy.registry import StrategyRegistry, create_default_registry
from backend.strategy.signals.signal_generator import SignalGenerator
from backend.strategy.planning.trade_planner import TradePlanner
from backend.strategy.schemas.signal_schema import SignalType
from backend.strategy.schemas.trade_plan_schema import TradePlan, PlanStatus
from backend.strategy.schemas.strategy_schema import (
    MarketContext,
    CandidateStrategyResult,
    StrategyBatchOutput,
)

logger = get_logger("strategy_service")


class StrategyService:
    """Orchestrates Strategy Selection, Signal Generation, and Trade Planning."""

    def __init__(
        self,
        registry: Optional[StrategyRegistry] = None,
        config: Optional[StrategyConfig] = None,
        market_data_service: Optional[MarketDataService] = None,
        indicator_service: Optional[IndicatorService] = None,
    ):
        self.registry = registry or create_default_registry()
        self.config = config or StrategyConfig()
        self.market_data_service = market_data_service or MarketDataService()
        self.indicator_service = indicator_service or IndicatorService(market_service=self.market_data_service)

    def build_market_context(
        self,
        watchlist: WatchlistResult,
        cutoff_date_str: Optional[str] = None,
    ) -> MarketContext:
        """
        Batch-load point-in-time historical OHLCV, indicators, and authoritative
        Stock.sector metadata strictly <= cutoff_date for zero look-ahead bias.
        """
        cutoff = (
            cutoff_date_str
            or watchlist.generation_metadata.get("cutoff_date")
            or watchlist.data_snapshot_timestamp
            or watchlist.trading_date
        )
        cutoff_dt = datetime.strptime(cutoff, "%Y-%m-%d").date()

        symbols = [c.symbol for c in watchlist.candidates]

        # Batch fetch prices & indicators truncated strictly <= cutoff
        raw_prices = (
            self.market_data_service.get_multiple_historical_prices(symbols=symbols, end_date=cutoff_dt)
            if symbols
            else {}
        )
        price_map: Dict[str, pd.DataFrame] = {}
        ind_map: Dict[str, pd.DataFrame] = {}

        for sym in symbols:
            p_df = raw_prices.get(sym, pd.DataFrame())
            if not p_df.empty and "date" in p_df.columns:
                p_df = p_df[p_df["date"].astype(str) <= cutoff].sort_values("date").reset_index(drop=True)
            price_map[sym] = p_df

            i_df = self.indicator_service.get_historical_indicators(sym, end_date=cutoff_dt)
            if not i_df.empty and "date" in i_df.columns:
                i_df = i_df[i_df["date"].astype(str) <= cutoff].sort_values("date").reset_index(drop=True)
            ind_map[sym] = i_df

        bench_df = self.market_data_service.get_benchmark_data(end_date=cutoff_dt)
        if not bench_df.empty and "date" in bench_df.columns:
            bench_df = bench_df[bench_df["date"].astype(str) <= cutoff].sort_values("date").reset_index(drop=True)

        # Retrieve authoritative Stock.sector (explicitly distinguishing missing from industry fallback)
        true_sector_map: Dict[str, Optional[str]] = {}
        try:
            constituents = self.market_data_service.get_constituents(
                index_name=watchlist.universe.replace("_", " ")
            ) or self.market_data_service.get_constituents()
            for st in constituents:
                true_sector_map[st.symbol] = st.sector
        except Exception:
            pass

        return MarketContext(
            watchlist_id=watchlist.watchlist_id,
            trading_date=watchlist.trading_date,
            cutoff_date=cutoff,
            universe=watchlist.universe,
            market_regime=watchlist.market_regime,
            regime_evidence=watchlist.market_regime_evidence,
            is_data_stale=watchlist.is_data_stale,
            price_history_map=price_map,
            indicator_history_map=ind_map,
            benchmark_df=bench_df,
            true_sector_map=true_sector_map,
        )

    def evaluate_watchlist(
        self,
        watchlist: WatchlistResult,
        market_context: Optional[MarketContext] = None,
        config: Optional[StrategyConfig] = None,
        run_id: Optional[str] = None,
    ) -> StrategyBatchOutput:
        """
        Evaluate all candidates in `watchlist` through StrategyRegistry, SignalGenerator,
        and TradePlanner. Returns StrategyBatchOutput with valid plans and NO_TRADE rationales.
        """
        cfg = config or self.config
        ctx = market_context or self.build_market_context(watchlist)
        cfg_hash = cfg.compute_hash()
        eval_ts = get_current_ist_time().isoformat()
        s_run_id = run_id or f"STRAT_{watchlist.trading_date.replace('-', '')}_{cfg_hash[:8]}"

        sig_gen = SignalGenerator(self.registry, cfg)
        sig_gen.reset_dedup_cache()
        planner = TradePlanner(cfg)

        candidate_results: List[CandidateStrategyResult] = []
        valid_plans: List[TradePlan] = []
        invalid_plans: List[TradePlan] = []
        qualified_cnt = 0
        valid_signals_cnt = 0
        no_trade_cnt = 0

        for cand in watchlist.candidates:
            primary_sig, all_sigs, app_ids, qual_ids, no_trade_reason = sig_gen.evaluate_candidate(cand, ctx)

            if qual_ids:
                qualified_cnt += 1

            trade_plan: Optional[TradePlan] = None
            if primary_sig.signal_type == SignalType.LONG_ENTRY and primary_sig.is_valid:
                valid_signals_cnt += 1
                strat_obj = self.registry.get(primary_sig.strategy_id)
                trade_plan = planner.create_trade_plan(primary_sig, strat_obj, cand, ctx)
                if trade_plan.plan_status == PlanStatus.VALID:
                    valid_plans.append(trade_plan)
                else:
                    invalid_plans.append(trade_plan)
            else:
                no_trade_cnt += 1

            candidate_results.append(
                CandidateStrategyResult(
                    symbol=cand.symbol,
                    watchlist_rank=cand.rank,
                    watchlist_score=cand.score,
                    applicable_strategies=app_ids,
                    qualifying_strategies=qual_ids,
                    selected_strategy_id=primary_sig.strategy_id if primary_sig.signal_type != SignalType.NO_TRADE else None,
                    signal=primary_sig,
                    all_signals=all_sigs,
                    trade_plan=trade_plan,
                    no_trade_explanation=no_trade_reason,
                )
            )

        logger.info(
            f"[StrategyService] Evaluated {len(watchlist.candidates)} watchlist candidates | "
            f"qualified={qualified_cnt} | valid_signals={valid_signals_cnt} | "
            f"valid_plans={len(valid_plans)} | no_trade={no_trade_cnt}"
        )

        return StrategyBatchOutput(
            run_id=s_run_id,
            watchlist_id=watchlist.watchlist_id,
            trading_date=watchlist.trading_date,
            universe=watchlist.universe,
            market_regime=watchlist.market_regime,
            strategy_config_hash=cfg_hash,
            evaluated_at=eval_ts,
            candidates_evaluated=len(watchlist.candidates),
            strategy_qualified_count=qualified_cnt,
            valid_signals_count=valid_signals_cnt,
            valid_plans_count=len(valid_plans),
            no_trade_count=no_trade_cnt,
            invalid_plans_count=len(invalid_plans),
            candidate_results=candidate_results,
            valid_trade_plans=valid_plans,
            rejected_or_invalid_plans=invalid_plans,
        )

