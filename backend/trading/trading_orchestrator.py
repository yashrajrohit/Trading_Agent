"""
Unified Strategy & Risk Orchestrator for PS-02.
Coordinates Watchlist Input -> MarketContext -> StrategyService -> RiskService ->
Persistence + Reporting. Risk Engine validation cannot be bypassed.
"""

from typing import Optional, List
from backend.data_engine.data_service import MarketDataService
from backend.indicators.indicator_service import IndicatorService
from backend.watchlist.watchlist_builder import WatchlistBuilder
from backend.watchlist.schemas.watchlist_schema import WatchlistResult
from backend.utils.helpers import get_current_ist_time
from backend.utils.logger import get_logger

from backend.strategy.strategy_config import StrategyConfig
from backend.strategy.strategy_service import StrategyService
from backend.strategy.schemas.trade_plan_schema import TradePlan, PlanStatus
from backend.strategy.schemas.strategy_schema import MarketContext

from backend.risk.risk_config import RiskConfig
from backend.risk.risk_service import RiskService
from backend.risk.schemas.risk_schema import PortfolioState, RiskDecisionType

from backend.trading.trading_schema import FinalTradeProposal, TradingPipelineResult
from backend.trading.trading_storage import TradingStorage
from backend.trading.trading_report_generator import TradingReportGenerator

logger = get_logger("trading_orchestrator")


class TradingOrchestrator:
    """
    End-to-end deterministic orchestrator linking Pre-Market Watchlist Builder,
    Strategy & Trade Planning Engine, and Risk Management Engine.
    """

    def __init__(
        self,
        watchlist_builder: Optional[WatchlistBuilder] = None,
        strategy_service: Optional[StrategyService] = None,
        risk_service: Optional[RiskService] = None,
        storage: Optional[TradingStorage] = None,
        market_data_service: Optional[MarketDataService] = None,
        indicator_service: Optional[IndicatorService] = None,
    ):
        self.market_data_service = market_data_service or MarketDataService()
        self.indicator_service = indicator_service or IndicatorService(market_service=self.market_data_service)
        self.watchlist_builder = watchlist_builder or WatchlistBuilder(
            market_data_service=self.market_data_service,
            indicator_service=self.indicator_service,
        )
        self.strategy_service = strategy_service or StrategyService(
            market_data_service=self.market_data_service,
            indicator_service=self.indicator_service,
        )
        self.risk_service = risk_service or RiskService()
        self.storage = storage or TradingStorage()

    def run_pipeline(
        self,
        watchlist: Optional[WatchlistResult] = None,
        watchlist_id: Optional[str] = None,
        trading_date: Optional[str] = None,
        universe: str = "NIFTY_50",
        strategy_config: Optional[StrategyConfig] = None,
        risk_config: Optional[RiskConfig] = None,
        initial_portfolio: Optional[PortfolioState] = None,
        market_context: Optional[MarketContext] = None,
        save: bool = True,
        generate_report: bool = True,
    ) -> TradingPipelineResult:
        """
        Execute deterministic Strategy + Risk pipeline for a WatchlistResult.
        Risk Engine validation is mandatory and cannot be skipped.
        """
        # 1. Resolve Watchlist Input
        wl = watchlist
        if wl is None and watchlist_id:
            wl = self.watchlist_builder.get_watchlist_by_id(watchlist_id)
        if wl is None and trading_date:
            wl = self.watchlist_builder.get_watchlist_by_date(trading_date, universe=universe)
            if wl is None:
                wl = self.watchlist_builder.generate_watchlist(trading_date=trading_date, save=save)
        if wl is None:
            wl = self.watchlist_builder.get_latest_watchlist(universe=universe)
            if wl is None:
                wl = self.watchlist_builder.generate_watchlist(save=save)

        if wl is None:
            raise ValueError("Unable to load or generate WatchlistResult for Strategy & Risk evaluation.")

        s_cfg = strategy_config or self.strategy_service.config
        r_cfg = risk_config or self.risk_service.config

        # Ensure RiskService uses the requested risk_config
        active_risk_svc = (
            self.risk_service
            if r_cfg == self.risk_service.config
            else RiskService(
                config=r_cfg,
                persist_kill_switch=self.risk_service.drawdown_monitor.persist_state,
                scope=self.risk_service.drawdown_monitor.scope,
            )
        )

        # 2. Build or validate Point-in-Time MarketContext
        ctx = market_context or self.strategy_service.build_market_context(wl)

        run_id = f"TRD_{wl.trading_date.replace('-', '')}_{s_cfg.compute_hash()[:6]}_{r_cfg.compute_hash()[:6]}"
        eval_ts = get_current_ist_time().isoformat()

        # 3. Evaluate Watchlist via StrategyService (Signals + TradePlans)
        strat_batch = self.strategy_service.evaluate_watchlist(
            watchlist=wl,
            market_context=ctx,
            config=s_cfg,
            run_id=run_id,
        )

        # 4. Unconditional Risk Validation via RiskService
        init_port = (
            initial_portfolio.model_copy(deep=True)
            if initial_portfolio is not None
            else active_risk_svc.create_default_portfolio_state(wl.trading_date)
        )
        risk_decisions, proj_port = active_risk_svc.evaluate_batch(
            plans=strat_batch.valid_trade_plans,
            initial_portfolio=init_port,
            price_history_map=ctx.price_history_map,
        )

        # 5. Bind TradePlans with RiskDecisions into FinalTradeProposals
        final_proposals: List[FinalTradeProposal] = []
        approved_cnt = 0
        restricted_cnt = 0
        rejected_cnt = 0

        for plan, decision in zip(strat_batch.valid_trade_plans, risk_decisions):
            is_app = decision.decision in {
                RiskDecisionType.APPROVED,
                RiskDecisionType.APPROVED_WITH_RESTRICTIONS,
            }
            if decision.decision == RiskDecisionType.APPROVED:
                approved_cnt += 1
            elif decision.decision == RiskDecisionType.APPROVED_WITH_RESTRICTIONS:
                restricted_cnt += 1
            else:
                rejected_cnt += 1

            qty = decision.approved_quantity
            cap_req = round(qty * plan.entry_price, 2) if is_app else 0.0
            max_loss = round(qty * plan.risk_per_share, 2) if is_app else 0.0
            exp_gain = round(qty * plan.potential_reward_per_share, 2) if is_app else 0.0
            updated_status = PlanStatus.VALID if is_app else PlanStatus.REJECTED

            final_plan = plan.model_copy(
                update={
                    "quantity": qty,
                    "capital_required": cap_req,
                    "maximum_loss": max_loss,
                    "expected_gain": exp_gain,
                    "plan_status": updated_status,
                }
            )
            final_proposals.append(
                FinalTradeProposal(
                    trade_plan=final_plan,
                    risk_decision=decision,
                    is_risk_approved=is_app,
                )
            )

        status_str = "COMPLETED" if (approved_cnt + restricted_cnt) > 0 else "COMPLETED_NO_APPROVED_TRADES"

        result = TradingPipelineResult(
            run_id=run_id,
            watchlist_id=wl.watchlist_id,
            trading_date=wl.trading_date,
            universe=wl.universe,
            market_regime=wl.market_regime,
            strategy_config_hash=s_cfg.compute_hash(),
            risk_config_hash=r_cfg.compute_hash(),
            risk_profile=r_cfg.risk_profile,
            evaluated_at=eval_ts,
            candidates_evaluated=strat_batch.candidates_evaluated,
            strategy_qualified_count=strat_batch.strategy_qualified_count,
            valid_signals_count=strat_batch.valid_signals_count,
            valid_plans_count=strat_batch.valid_plans_count,
            approved_count=approved_cnt,
            approved_with_restrictions_count=restricted_cnt,
            rejected_count=rejected_cnt,
            status=status_str,
            strategy_batch=strat_batch,
            final_proposals=final_proposals,
            initial_portfolio=init_port,
            projected_portfolio=proj_port,
            metadata={"cutoff_date": ctx.cutoff_date},
        )

        # 6. Persistence & Reporting
        if save:
            self.storage.save_run(result)
        if generate_report and save:
            rpt_path = TradingReportGenerator.save_markdown_report(result, output_dir=self.storage.trading_dir)
            logger.info(f"[TradingOrchestrator] Report saved to: {rpt_path}")

        logger.info(
            f"[TradingOrchestrator] Run '{run_id}' complete | evaluated={result.candidates_evaluated} | "
            f"plans={result.valid_plans_count} | approved={approved_cnt + restricted_cnt} | rejected={rejected_cnt}"
        )
        return result

