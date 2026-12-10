"""
Trade Planner for PS-02 Strategy & Trade Planning Engine.
Transforms validated StrategySignals into hypothetical TradePlans with verified
entry, stop-loss, target, R:R ordering, and sector attribution flags.
"""

import math
from typing import Optional, List
from backend.utils.helpers import get_current_ist_time
from backend.watchlist.schemas.watchlist_schema import WatchlistCandidate, DataQualityStatus
from backend.strategy.strategy_config import StrategyConfig
from backend.strategy.strategies.base_strategy import BaseStrategy
from backend.strategy.planning.entry_estimator import EntryEstimator
from backend.strategy.planning.stop_loss_estimator import StopLossEstimator
from backend.strategy.planning.target_estimator import TargetEstimator
from backend.strategy.planning.reward_risk_calculator import RewardRiskCalculator
from backend.strategy.schemas.signal_schema import StrategySignal, SignalType, TradeDirection
from backend.strategy.schemas.trade_plan_schema import TradePlan, PlanStatus
from backend.strategy.schemas.strategy_schema import MarketContext


class TradePlanner:
    """Transforms valid StrategySignals into validated TradePlan proposals."""

    def __init__(self, config: Optional[StrategyConfig] = None):
        self.config = config or StrategyConfig()
        self.entry_estimator = EntryEstimator(self.config)
        self.stop_estimator = StopLossEstimator(self.config)
        self.target_estimator = TargetEstimator(self.config)

    @staticmethod
    def build_plan_id(trading_date: str, symbol: str, strategy_id: str) -> str:
        sym_clean = symbol.replace(".NS", "").replace("^", "")
        return f"PLAN_{trading_date.replace('-', '')}_{sym_clean}_{strategy_id.upper()}"

    def create_trade_plan(
        self,
        signal: StrategySignal,
        strategy: Optional[BaseStrategy],
        candidate: WatchlistCandidate,
        market_context: MarketContext,
    ) -> TradePlan:
        """
        Construct and validate a TradePlan from a StrategySignal.
        Returns TradePlan with PlanStatus.VALID or PlanStatus.INVALID (with audit reasons).
        """
        created_ts = f"{market_context.cutoff_date}T15:35:00+05:30"
        plan_id = self.build_plan_id(market_context.trading_date, candidate.symbol, signal.strategy_id)
        errors: List[str] = []

        # Determine true sector vs missing/fallback sector
        if candidate.symbol in market_context.true_sector_map:
            auth_sector = market_context.true_sector_map[candidate.symbol]
            if auth_sector and auth_sector.strip() and auth_sector.strip().lower() != "unknown":
                resolved_sector = auth_sector.strip()
                sector_missing = False
            else:
                resolved_sector = None
                sector_missing = True
        else:
            if candidate.sector and candidate.sector.strip() and candidate.sector.strip().lower() != "unknown":
                resolved_sector = candidate.sector.strip()
                sector_missing = False
            else:
                resolved_sector = None
                sector_missing = True

        # Reject immediately if signal invalid or NO_TRADE or candidate invalid
        if signal.signal_type == SignalType.NO_TRADE or not signal.is_valid:
            errors.append("INVALID_OR_NO_TRADE_SIGNAL")

        if candidate.data_quality_status == DataQualityStatus.INVALID:
            errors.append("INVALID_CANDIDATE_DATA_QUALITY")

        if market_context.is_data_stale:
            errors.append("STALE_MARKET_DATA")

        if errors:
            ref_p = signal.reference_price or 0.0
            return TradePlan(
                trade_plan_id=plan_id,
                signal_id=signal.signal_id,
                watchlist_id=market_context.watchlist_id,
                symbol=candidate.symbol,
                company_name=candidate.company_name,
                sector=resolved_sector,
                sector_is_missing=sector_missing,
                strategy_id=signal.strategy_id,
                strategy_name=signal.strategy_name,
                strategy_version=signal.strategy_version,
                direction=TradeDirection.NONE,
                reference_price=ref_p,
                entry_price=0.0,
                stop_loss=0.0,
                target_price=0.0,
                execution_assumption=self.config.daily_execution_assumption,
                market_regime=market_context.market_regime.value,
                watchlist_rank=candidate.rank,
                watchlist_score=candidate.score,
                signal_strength=signal.signal_strength,
                confidence=signal.confidence,
                trade_rationale="; ".join(errors),
                invalidation_conditions=signal.invalidation_conditions,
                validation_errors=errors,
                created_at=created_ts,
                trading_date=market_context.trading_date,
                strategy_config_hash=self.config.compute_hash(),
                plan_status=PlanStatus.INVALID,
            )

        # 1. Entry estimation & staleness check
        entry, entry_method, entry_err = self.entry_estimator.estimate_entry(signal, candidate, market_context)
        if entry_err or entry is None:
            errors.append(entry_err or "ENTRY_ESTIMATION_FAILED")

        # 2. Stop-loss estimation
        stop_loss, stop_method, stop_err = (None, "NONE", None)
        if entry is not None:
            stop_loss, stop_method, stop_err = self.stop_estimator.estimate_stop_loss(
                entry, signal, candidate, market_context
            )
            if stop_err or stop_loss is None:
                errors.append(stop_err or "STOP_ESTIMATION_FAILED")

        # 3. Target estimation
        target, target_method, target_err = (None, "NONE", None)
        if entry is not None and stop_loss is not None:
            target, target_method, target_err = self.target_estimator.estimate_target(entry, stop_loss, signal)
            if target_err or target is None:
                errors.append(target_err or "TARGET_ESTIMATION_FAILED")

        # 4. Reward-to-Risk calculation & final invariant validation
        risk_ps, reward_ps, rrr = 0.0, 0.0, 0.0
        if entry is not None and stop_loss is not None and target is not None:
            for val_name, val in [("entry", entry), ("stop_loss", stop_loss), ("target", target)]:
                if math.isnan(val) or math.isinf(val) or val <= 0:
                    errors.append(f"NON_FINITE_OR_NON_POSITIVE_{val_name.upper()}")

            if not errors:
                risk_ps, reward_ps, rrr, rr_err = RewardRiskCalculator.calculate(entry, stop_loss, target)
                if rr_err:
                    errors.append(rr_err)
                elif rrr < self.config.min_reward_risk_ratio:
                    errors.append(
                        f"RRR_BELOW_MIN ({rrr:.2f} < {self.config.min_reward_risk_ratio:.2f})"
                    )

                target_dist_pct = ((target - entry) / entry) * 100.0
                if target_dist_pct > self.config.max_target_distance_pct + 0.05:
                    errors.append(
                        f"TARGET_TOO_DISTANT ({target_dist_pct:.2f}% > {self.config.max_target_distance_pct}%)"
                    )

        is_valid = len(errors) == 0
        cost_pct = RewardRiskCalculator.estimate_roundtrip_cost_pct(self.config)
        holding_est = strategy.holding_period_estimate if strategy else "5-15 trading sessions"

        rationale = (
            f"[{signal.strategy_name}] {'; '.join(signal.supporting_conditions[:3])}. "
            f"Assumed execution: {self.config.daily_execution_assumption}."
            if is_valid
            else f"Invalid TradePlan: {'; '.join(errors)}"
        )

        return TradePlan(
            trade_plan_id=plan_id,
            signal_id=signal.signal_id,
            watchlist_id=market_context.watchlist_id,
            symbol=candidate.symbol,
            company_name=candidate.company_name,
            sector=resolved_sector,
            sector_is_missing=sector_missing,
            strategy_id=signal.strategy_id,
            strategy_name=signal.strategy_name,
            strategy_version=signal.strategy_version,
            direction=signal.direction,
            reference_price=round(signal.reference_price or 0.0, 2),
            entry_price=entry or 0.0,
            stop_loss=stop_loss or 0.0,
            target_price=target or 0.0,
            entry_method=entry_method,
            stop_loss_method=stop_method,
            target_method=target_method,
            execution_assumption=self.config.daily_execution_assumption,
            quantity=0,  # Risk Engine is sole authority for position sizing
            risk_per_share=round(risk_ps, 2),
            potential_reward_per_share=round(reward_ps, 2),
            reward_risk_ratio=round(rrr, 2),
            capital_required=0.0,
            maximum_loss=0.0,
            expected_gain=0.0,
            estimated_cost_pct=cost_pct,
            holding_period_estimate=holding_est,
            market_regime=market_context.market_regime.value,
            watchlist_rank=candidate.rank,
            watchlist_score=candidate.score,
            signal_strength=signal.signal_strength,
            confidence=signal.confidence,
            trade_rationale=rationale,
            invalidation_conditions=signal.invalidation_conditions,
            validation_errors=errors,
            created_at=created_ts,
            trading_date=market_context.trading_date,
            strategy_config_hash=self.config.compute_hash(),
            plan_status=PlanStatus.VALID if is_valid else PlanStatus.INVALID,
        )

