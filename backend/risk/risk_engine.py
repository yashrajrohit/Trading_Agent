"""
Standalone Risk Management Engine for PS-02.
Final authority on trade approval, position sizing, portfolio concentration,
and daily drawdown kill switch. Cannot be bypassed by strategies or AI agents.
"""

from typing import Dict, List, Optional
import pandas as pd

from backend.utils.helpers import get_current_ist_time
from backend.strategy.schemas.trade_plan_schema import TradePlan
from backend.risk.risk_config import RiskConfig
from backend.risk.position_sizing import PositionSizer
from backend.risk.drawdown_monitor import DrawdownMonitor
from backend.risk.validation import (
    TradeRiskValidator,
    PortfolioRiskValidator,
    ExposureValidator,
)
from backend.risk.schemas.risk_schema import (
    PortfolioState,
    RiskDecision,
    RiskDecisionType,
)


class RiskEngine:
    """Deterministic multi-stage risk validation and position sizing engine."""

    def __init__(
        self,
        config: Optional[RiskConfig] = None,
        drawdown_monitor: Optional[DrawdownMonitor] = None,
        persist_kill_switch: bool = True,
    ):
        self.config = config or RiskConfig()
        self.drawdown_monitor = drawdown_monitor or DrawdownMonitor(
            self.config, persist_state=persist_kill_switch
        )
        self.trade_validator = TradeRiskValidator(self.config)
        self.portfolio_validator = PortfolioRiskValidator(self.config)
        self.exposure_validator = ExposureValidator(self.config)
        self.sizer = PositionSizer(self.config)

    @staticmethod
    def _build_decision_id(plan: TradePlan) -> str:
        return f"RISK_{plan.trade_plan_id.replace('PLAN_', '')}"

    def evaluate_trade_plan(
        self,
        plan: TradePlan,
        portfolio: PortfolioState,
        price_history_map: Optional[Dict[str, pd.DataFrame]] = None,
    ) -> RiskDecision:
        """
        Execute deterministic validation pipeline on a TradePlan against PortfolioState.
        Never approves if any mandatory check fails.
        """
        eval_ts = get_current_ist_time().isoformat()
        cfg_hash = self.config.compute_hash()
        dec_id = self._build_decision_id(plan)

        checks: Dict[str, str] = {}
        rejection_reasons: List[str] = []
        warnings: List[str] = []

        # ------------------------------------------------------------------
        # Stage 1: Schema & Trade-Level Validation (Stop-loss, R:R, Prices)
        # ------------------------------------------------------------------
        trade_ok, trade_checks, trade_reasons = self.trade_validator.validate(plan)
        checks.update(trade_checks)
        rejection_reasons.extend(trade_reasons)

        # ------------------------------------------------------------------
        # Stage 2: Daily Loss Limit & Kill Switch
        # ------------------------------------------------------------------
        dd_ok, dd_reason = self.drawdown_monitor.evaluate_daily_loss(portfolio)
        checks["daily_loss_limit"] = "PASS" if dd_ok else "FAIL"
        if not dd_ok and dd_reason:
            rejection_reasons.append(dd_reason)

        # ------------------------------------------------------------------
        # Stage 3: Pre-Sizing Portfolio & Sector Limits
        # ------------------------------------------------------------------
        port_pre_ok, port_pre_checks, port_pre_reasons = self.portfolio_validator.validate_pre_sizing(plan, portfolio)
        checks.update(port_pre_checks)
        rejection_reasons.extend(port_pre_reasons)

        exp_pre_ok, exp_pre_checks, exp_pre_reasons, exp_pre_warns = self.exposure_validator.validate_pre_sizing(
            plan, portfolio
        )
        checks.update(exp_pre_checks)
        rejection_reasons.extend(exp_pre_reasons)
        warnings.extend(exp_pre_warns)

        # Short-circuit sizing if mandatory pre-sizing checks already failed
        if rejection_reasons:
            checks["position_sizing"] = "FAIL"
            checks["capital_availability"] = "SKIPPED"
            checks["portfolio_exposure"] = "SKIPPED"
            checks["sector_exposure"] = "SKIPPED"
            return RiskDecision(
                risk_decision_id=dec_id,
                trade_plan_id=plan.trade_plan_id,
                symbol=plan.symbol,
                decision=RiskDecisionType.REJECTED,
                approved_quantity=0,
                approved_capital=0.0,
                risk_amount=0.0,
                risk_percentage=0.0,
                portfolio_exposure=portfolio.current_exposure_pct,
                sector_exposure=0.0,
                rejection_reasons=list(dict.fromkeys(rejection_reasons)),
                warnings=list(dict.fromkeys(warnings)),
                risk_checks=checks,
                sizing_details={},
                evaluated_at=eval_ts,
                risk_config_version=self.config.config_version,
                risk_config_hash=cfg_hash,
                explanation=f"REJECTED for {plan.symbol}: {'; '.join(list(dict.fromkeys(rejection_reasons)))}",
            )

        # ------------------------------------------------------------------
        # Stage 4: Risk-Based & Capital-Constrained Position Sizing
        # ------------------------------------------------------------------
        _, cur_sec_inv, _, sec_cap_pct = self.exposure_validator.get_sector_context(plan, portfolio)
        enforce_sec_cap = (not plan.sector_is_missing and bool(plan.sector)) or (
            self.config.missing_sector_policy == "CAP_AS_UNKNOWN"
        )
        sizing = self.sizer.calculate_size(
            plan=plan,
            portfolio=portfolio,
            current_sector_invested=cur_sec_inv,
            sector_cap_pct=(sec_cap_pct if enforce_sec_cap else 100.0),
        )
        warnings.extend(sizing.cap_warnings)

        if sizing.rejection_reason or sizing.final_quantity < self.config.min_trade_quantity:
            checks["position_sizing"] = "FAIL"
            rejection_reasons.append(sizing.rejection_reason or "ZERO_CALCULATED_QUANTITY")
            return RiskDecision(
                risk_decision_id=dec_id,
                trade_plan_id=plan.trade_plan_id,
                symbol=plan.symbol,
                decision=RiskDecisionType.REJECTED,
                approved_quantity=0,
                approved_capital=0.0,
                risk_amount=0.0,
                risk_percentage=0.0,
                portfolio_exposure=portfolio.current_exposure_pct,
                sector_exposure=0.0,
                rejection_reasons=list(dict.fromkeys(rejection_reasons)),
                warnings=list(dict.fromkeys(warnings)),
                risk_checks=checks,
                sizing_details=sizing.to_dict(),
                evaluated_at=eval_ts,
                risk_config_version=self.config.config_version,
                risk_config_hash=cfg_hash,
                explanation=f"REJECTED during position sizing for {plan.symbol}: {'; '.join(rejection_reasons)}",
            )

        checks["position_sizing"] = "PASS"
        qty = sizing.final_quantity

        # ------------------------------------------------------------------
        # Stage 5: Post-Sizing Capital, Portfolio Exposure, Sector & Correlation
        # ------------------------------------------------------------------
        port_post_ok, proj_port_exp_pct, port_post_checks, port_post_reasons = self.portfolio_validator.validate_post_sizing(
            plan, portfolio, qty
        )
        checks.update(port_post_checks)
        rejection_reasons.extend(port_post_reasons)

        exp_post_ok, proj_sec_exp_pct, exp_post_checks, exp_post_reasons, exp_post_warns = self.exposure_validator.validate_post_sizing(
            plan, portfolio, qty, price_history_map=price_history_map
        )
        checks.update(exp_post_checks)
        rejection_reasons.extend(exp_post_reasons)
        warnings.extend(exp_post_warns)

        if rejection_reasons:
            return RiskDecision(
                risk_decision_id=dec_id,
                trade_plan_id=plan.trade_plan_id,
                symbol=plan.symbol,
                decision=RiskDecisionType.REJECTED,
                approved_quantity=0,
                approved_capital=0.0,
                risk_amount=0.0,
                risk_percentage=0.0,
                portfolio_exposure=proj_port_exp_pct,
                sector_exposure=proj_sec_exp_pct,
                rejection_reasons=list(dict.fromkeys(rejection_reasons)),
                warnings=list(dict.fromkeys(warnings)),
                risk_checks=checks,
                sizing_details=sizing.to_dict(),
                evaluated_at=eval_ts,
                risk_config_version=self.config.config_version,
                risk_config_hash=cfg_hash,
                explanation=f"REJECTED for {plan.symbol}: {'; '.join(list(dict.fromkeys(rejection_reasons)))}",
            )

        approved_cap = round(qty * plan.entry_price, 2)
        risk_amt = round(qty * (plan.entry_price - plan.stop_loss), 2)
        risk_pct = round((risk_amt / portfolio.account_equity) * 100.0, 3)

        decision_type = (
            RiskDecisionType.APPROVED_WITH_RESTRICTIONS
            if (sizing.was_capped_from_risk_qty or warnings)
            else RiskDecisionType.APPROVED
        )

        return RiskDecision(
            risk_decision_id=dec_id,
            trade_plan_id=plan.trade_plan_id,
            symbol=plan.symbol,
            decision=decision_type,
            approved_quantity=qty,
            approved_capital=approved_cap,
            risk_amount=risk_amt,
            risk_percentage=risk_pct,
            portfolio_exposure=proj_port_exp_pct,
            sector_exposure=proj_sec_exp_pct,
            rejection_reasons=[],
            warnings=list(dict.fromkeys(warnings)),
            risk_checks=checks,
            sizing_details=sizing.to_dict(),
            evaluated_at=eval_ts,
            risk_config_version=self.config.config_version,
            risk_config_hash=cfg_hash,
            explanation=(
                f"{decision_type.value}: {qty} shares of {plan.symbol} @ ₹{plan.entry_price:.2f} "
                f"(Capital ₹{approved_cap:,.2f}, Risk ₹{risk_amt:,.2f} / {risk_pct:.2f}% equity)."
            ),
        )

