"""
Point-in-Time Candidate Validator for PS-09.
Enforces data quality, valid trade plans, long-only Indian equity rules,
zero look-ahead on OHLCV/events, and optional RiskService trade-risk checks.
"""

from datetime import datetime
from typing import Dict, List, Optional
import pandas as pd

from backend.portfolio_construction.config import PortfolioConstructionConfig
from backend.portfolio_construction.enums import (
    CandidateEligibilityStatus,
    CandidateRejectionReason,
)
from backend.portfolio_construction.schemas import PortfolioCandidate
from backend.risk.risk_service import RiskService
from backend.risk.schemas.risk_schema import PortfolioState, RiskDecisionType
from backend.strategy.schemas.signal_schema import TradeDirection
from backend.strategy.schemas.trade_plan_schema import PlanStatus, TradePlan


class CandidateValidator:
    """Validates and enriches PortfolioCandidate eligibility without look-ahead."""

    def __init__(
        self,
        config: Optional[PortfolioConstructionConfig] = None,
        risk_service: Optional[RiskService] = None,
    ):
        self.config = config or PortfolioConstructionConfig()
        self.risk_service = risk_service

    def validate_candidate(
        self,
        cand: PortfolioCandidate,
        price_history: Optional[pd.DataFrame] = None,
        valid_universe_symbols: Optional[List[str]] = None,
        portfolio_state: Optional[PortfolioState] = None,
    ) -> PortfolioCandidate:
        reasons: List[CandidateRejectionReason] = []
        limits: List[str] = list(cand.limitations)
        c_cfg = self.config.candidates

        sym = cand.symbol.strip().upper()
        if not sym:
            reasons.append(CandidateRejectionReason.INVALID_SYMBOL)
        if valid_universe_symbols and sym not in {s.upper() for s in valid_universe_symbols}:
            reasons.append(CandidateRejectionReason.INVALID_SYMBOL)

        if sym in {s.upper() for s in (list(c_cfg.restricted_symbols) + list(self.config.constraints.restricted_symbols))}:
            reasons.append(CandidateRejectionReason.RESTRICTED_SYMBOL)

        if cand.direction.upper() != "LONG":
            reasons.append(CandidateRejectionReason.NON_LONG_DIRECTION)

        if cand.entry_price is None or cand.entry_price <= 0:
            reasons.append(CandidateRejectionReason.MISSING_PRICE)

        if c_cfg.require_stop_loss and (cand.stop_loss is None or cand.stop_loss <= 0):
            reasons.append(CandidateRejectionReason.MISSING_STOP_LOSS)
        elif cand.entry_price and cand.stop_loss and cand.stop_loss >= cand.entry_price:
            reasons.append(CandidateRejectionReason.INVALID_TRADE_PLAN)

        if c_cfg.require_positive_rr and cand.reward_risk_ratio is not None:
            if cand.reward_risk_ratio < c_cfg.min_reward_risk_ratio:
                reasons.append(CandidateRejectionReason.INVALID_TRADE_PLAN)

        if cand.data_quality_score is not None and cand.data_quality_score < 40.0:
            reasons.append(CandidateRejectionReason.POOR_DATA_QUALITY)

        # Point-in-time historical OHLCV check (strictly <= cand.decision_date)
        enriched = cand.model_copy(deep=True)
        if price_history is not None and not price_history.empty and "date" in price_history.columns:
            hist = price_history[price_history["date"].astype(str).str[:10] <= cand.decision_date].sort_values("date")
            if hist.empty:
                reasons.append(CandidateRejectionReason.MISSING_PRICE)
            else:
                latest_dt = str(hist["date"].iloc[-1])[:10]
                enriched.data_latest_date = latest_dt
                dec_d = datetime.strptime(cand.decision_date, "%Y-%m-%d").date()
                lat_d = datetime.strptime(latest_dt, "%Y-%m-%d").date()
                if (dec_d - lat_d).days > c_cfg.max_stale_days:
                    reasons.append(CandidateRejectionReason.STALE_PRICE)

                # Compute point-in-time ADV (20d) & momentum cleanly when missing
                if "volume" in hist.columns and "close" in hist.columns:
                    tail20 = hist.tail(self.config.cost_liquidity.adv_lookback_sessions)
                    vol_series = pd.to_numeric(tail20["volume"], errors="coerce").dropna()
                    close_series = pd.to_numeric(tail20["close"], errors="coerce").dropna()
                    if not vol_series.empty and vol_series.mean() > 0:
                        enriched.adv_shares_20d = round(float(vol_series.mean()), 2)
                        if not close_series.empty:
                            enriched.adv_value_inr_20d = round(float((tail20["volume"] * tail20["close"]).mean()), 2)
                    elif enriched.adv_value_inr_20d is None:
                        limits.append("VOLUME_DATA_MISSING")

                if len(hist) >= 21 and "close" in hist.columns:
                    c_vals = pd.to_numeric(hist["close"], errors="coerce").dropna()
                    if len(c_vals) >= 21 and float(c_vals.iloc[-21]) > 0:
                        enriched.recent_momentum_pct = round(
                            (float(c_vals.iloc[-1]) / float(c_vals.iloc[-21]) - 1.0) * 100.0, 4
                        )
        elif cand.entry_price is None:
            reasons.append(CandidateRejectionReason.MISSING_PRICE)

        # Missing metadata checks
        if c_cfg.strict_required_metadata and (enriched.sector_is_missing or enriched.industry_is_missing):
            reasons.append(CandidateRejectionReason.MISSING_REQUIRED_METADATA)
        elif enriched.sector_is_missing:
            limits.append("STOCK_SECTOR_MISSING")

        # Delegate trade-level risk verification to PS-02 RiskService when provided & complete plan available
        if (
            self.risk_service is not None
            and not reasons
            and enriched.entry_price is not None
            and enriched.stop_loss is not None
            and enriched.target_price is not None
        ):
            tp = TradePlan(
                trade_plan_id=enriched.source_ref_id or enriched.candidate_id,
                signal_id=enriched.signal_id,
                watchlist_id="PS09_ALLOC",
                symbol=enriched.symbol,
                sector=enriched.sector,
                sector_is_missing=enriched.sector_is_missing,
                strategy_id=enriched.strategy_id,
                strategy_name=enriched.strategy_id,
                strategy_version="v1.0",
                direction=TradeDirection.LONG,
                reference_price=enriched.entry_price,
                entry_price=enriched.entry_price,
                stop_loss=enriched.stop_loss,
                target_price=enriched.target_price,
                quantity=1,
                risk_per_share=max(0.01, enriched.entry_price - enriched.stop_loss),
                potential_reward_per_share=max(0.0, enriched.target_price - enriched.entry_price),
                reward_risk_ratio=enriched.reward_risk_ratio or 1.5,
                market_regime=enriched.market_regime,
                signal_strength=enriched.signal_strength or 50.0,
                confidence=enriched.confidence or 0.5,
                created_at=enriched.decision_timestamp_utc,
                trading_date=enriched.decision_date,
                strategy_config_hash="ps09",
                plan_status=PlanStatus.VALID,
            )
            dec = self.risk_service.evaluate_single_plan(tp, portfolio=portfolio_state)
            if dec.decision == RiskDecisionType.REJECTED:
                reasons.append(CandidateRejectionReason.RISK_ENGINE_REJECTED)
                limits.append(f"RISK_REJECTED:{','.join(r.value for r in dec.rejection_reasons)}")

        enriched.rejection_reasons = list(dict.fromkeys(reasons))
        enriched.limitations = list(dict.fromkeys(limits))

        if enriched.rejection_reasons:
            enriched.eligibility_status = CandidateEligibilityStatus.REJECTED
        elif enriched.limitations:
            enriched.eligibility_status = CandidateEligibilityStatus.ELIGIBLE_WITH_LIMITATIONS
        else:
            enriched.eligibility_status = CandidateEligibilityStatus.ELIGIBLE
        return enriched

