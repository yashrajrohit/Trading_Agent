"""
Capital Allocation, Whole-Share Sizing, Liquidity & Transaction Cost Engine (PS-09 Phases 7-8).
Reuses PS-02 TransactionCostModel and SlippageModel directly.
Separates Capital Allocation Risk (notional exposure) from Stop-Loss Risk (stop distance x shares).
Enforces integer share quantities and guarantees cash_reserve >= 0 after all estimated costs.
"""

from datetime import datetime, timezone
import math
from typing import Dict, List, Optional
import uuid

from backend.backtesting.execution.slippage_model import SlippageModel
from backend.backtesting.execution.transaction_cost_model import TransactionCostModel
from backend.backtesting.schemas.execution_schema import OrderSide
from backend.portfolio_construction.config import PortfolioConstructionConfig
from backend.portfolio_construction.constraints.portfolio_constraints import PortfolioConstraintEngine
from backend.portfolio_construction.risk.risk_contribution import build_portfolio_risk_report
from backend.portfolio_construction.schemas import (
    CapitalAllocationPlan,
    CovarianceMatrixResult,
    OptimizerResult,
    PortfolioCandidate,
    PositionAllocation,
)
from backend.risk.risk_service import RiskService
from backend.risk.schemas.risk_schema import PortfolioState, RiskDecisionType
from backend.strategy.schemas.signal_schema import TradeDirection
from backend.strategy.schemas.trade_plan_schema import PlanStatus, TradePlan


class CapitalAllocator:
    """Translates target weights into whole-share integer NSE equity allocations."""

    def __init__(
        self,
        config: Optional[PortfolioConstructionConfig] = None,
        risk_service: Optional[RiskService] = None,
    ):
        self.config = config or PortfolioConstructionConfig()
        self.cost_model = TransactionCostModel(self.config.cost_liquidity.transaction_cost)
        self.slippage_model = SlippageModel(self.config.cost_liquidity.slippage)
        self.constraint_engine = PortfolioConstraintEngine(self.config)
        self.risk_service = risk_service

    def allocate(
        self,
        opt_result: OptimizerResult,
        candidates: List[PortfolioCandidate],
        decision_date: str,
        available_capital: Optional[float] = None,
        current_holdings: Optional[Dict[str, int]] = None,
        cov_res: Optional[CovarianceMatrixResult] = None,
    ) -> CapitalAllocationPlan:
        now_utc = datetime.now(timezone.utc).isoformat()
        run_id = f"PCALLOC_{uuid.uuid4().hex[:10].upper()}"
        holdings = {k.upper(): int(v) for k, v in (current_holdings or {}).items()}
        cand_map = {c.symbol.upper(): c for c in candidates}

        starting_cash = float(available_capital if available_capital is not None else self.config.initial_capital)
        current_val_total = 0.0
        for sym, qty in holdings.items():
            if qty > 0 and sym in cand_map and cand_map[sym].entry_price:
                current_val_total += qty * float(cand_map[sym].entry_price)
        total_equity = round(starting_cash + current_val_total, 2)

        min_cash_inr = total_equity * (self.config.constraints.min_cash_reserve_pct / 100.0)
        allocatable_budget = max(0.0, starting_cash + current_val_total - min_cash_inr)
        max_part_rate = self.config.cost_liquidity.max_volume_participation_pct / 100.0

        # Order deterministically by highest weight then symbol
        ordered_weights = sorted(opt_result.weights.items(), key=lambda x: (-x[1], x[0]))
        remaining_cash = starting_cash
        allocs: List[PositionAllocation] = []
        trimmed: List[str] = []
        warns: List[str] = list(opt_result.warnings)
        event_notes: List[str] = []

        rc_pct_map = {r.symbol: r.pct_of_total_risk for r in opt_result.risk_contributions}
        total_costs = 0.0
        total_slip = 0.0
        total_stop_risk = 0.0

        for sym, target_w in ordered_weights:
            c = cand_map.get(sym.upper())
            if c is None or c.entry_price is None or c.entry_price <= 0:
                trimmed.append(f"{sym}:INVALID_OR_MISSING_PRICE")
                continue

            entry_px = float(c.entry_price)
            target_amt = round(total_equity * target_w, 2)
            cur_qty = holdings.get(sym.upper(), 0)
            cur_val = round(cur_qty * entry_px, 2)

            # Conservative floor integer shares from target amount
            raw_target_shares = int(math.floor(target_amt / entry_px))
            delta_qty = raw_target_shares - cur_qty

            # Liquidity participation check when ADV available
            part_pct = None
            days_complete = None
            liq_ok = True
            if c.adv_shares_20d and c.adv_shares_20d > 0 and abs(delta_qty) > 0:
                max_single_day_shares = max(1, int(math.floor(c.adv_shares_20d * max_part_rate)))
                part_pct = round(100.0 * abs(delta_qty) / c.adv_shares_20d, 4)
                days_complete = round(abs(delta_qty) / max_single_day_shares, 2)
                if abs(delta_qty) > max_single_day_shares:
                    liq_ok = False
                    trimmed.append(
                        f"{sym}:LIQUIDITY_TRIMMED delta={delta_qty}->max_1d={max_single_day_shares} (ADV={c.adv_shares_20d:.0f})"
                    )
                    delta_qty = max_single_day_shares if delta_qty > 0 else -max_single_day_shares
                    raw_target_shares = cur_qty + delta_qty
            elif abs(delta_qty) > 0 and self.config.cost_liquidity.require_volume_for_liquidity_score:
                warns.append(f"ADV_UNAVAILABLE:{sym}")

            # Optional RiskService stop-loss / trade-level validation guard (never bypass!)
            risk_dec_str = "APPROVED"
            if self.risk_service is not None and delta_qty > 0 and c.stop_loss is not None and c.target_price is not None:
                tp = TradePlan(
                    trade_plan_id=c.source_ref_id or c.candidate_id,
                    signal_id=c.signal_id,
                    watchlist_id="PS09",
                    symbol=c.symbol,
                    sector=c.sector,
                    sector_is_missing=c.sector_is_missing,
                    strategy_id=c.strategy_id,
                    strategy_name=c.strategy_id,
                    strategy_version="v1.0",
                    direction=TradeDirection.LONG,
                    reference_price=entry_px,
                    entry_price=entry_px,
                    stop_loss=float(c.stop_loss),
                    target_price=float(c.target_price),
                    quantity=delta_qty,
                    risk_per_share=max(0.01, entry_px - float(c.stop_loss)),
                    potential_reward_per_share=max(0.0, float(c.target_price) - entry_px),
                    reward_risk_ratio=c.reward_risk_ratio or 1.5,
                    market_regime=c.market_regime,
                    signal_strength=c.signal_strength or 50.0,
                    confidence=c.confidence or 0.5,
                    created_at=c.decision_timestamp_utc,
                    trading_date=decision_date,
                    strategy_config_hash="ps09",
                    plan_status=PlanStatus.VALID,
                )
                port_state = PortfolioState(
                    account_equity=total_equity,
                    available_capital=remaining_cash,
                    invested_capital=round(total_equity - remaining_cash, 2),
                    open_positions=[],
                    trading_date=decision_date,
                )
                rdec = self.risk_service.evaluate_single_plan(tp, portfolio=port_state)
                if rdec.decision == RiskDecisionType.REJECTED:
                    risk_dec_str = "REJECTED"
                    trimmed.append(f"{sym}:RISK_SERVICE_REJECTED ({','.join(r.value for r in rdec.rejection_reasons)})")
                    continue
                if rdec.approved_quantity > 0 and delta_qty > rdec.approved_quantity:
                    risk_dec_str = "APPROVED_WITH_RESTRICTIONS"
                    trimmed.append(f"{sym}:RISK_CAPPED {delta_qty}->{rdec.approved_quantity}")
                    delta_qty = rdec.approved_quantity
                    raw_target_shares = cur_qty + delta_qty

            # Cost & slippage estimation (cash never drops below min_cash_reserve_pct or 0!)
            est_cost = 0.0
            est_slip = 0.0
            if delta_qty > 0:
                side = OrderSide.BUY
                _, _, est_slip, _ = self.slippage_model.apply_slippage(entry_px, side, delta_qty, session_volume=c.adv_shares_20d)
                cb = self.cost_model.calculate_costs(entry_px, delta_qty, side, slippage_cost=est_slip)
                est_cost = cb.total_transaction_cost
                gross_buy = delta_qty * entry_px
                cash_floor = min_cash_inr
                if remaining_cash - (gross_buy + est_cost + est_slip) < cash_floor - 1e-6:
                    avail_for_buy = max(0.0, remaining_cash - cash_floor)
                    # Conservative headroom ratio for statutory charges (~0.25%)
                    affordable_shares = int(math.floor(avail_for_buy / (entry_px * 1.003)))
                    if affordable_shares < delta_qty:
                        trimmed.append(f"{sym}:CASH_FLOOR_RESIZED {delta_qty}->{affordable_shares}")
                        delta_qty = max(0, affordable_shares)
                        raw_target_shares = cur_qty + delta_qty
                        _, _, est_slip, _ = self.slippage_model.apply_slippage(entry_px, side, delta_qty, session_volume=c.adv_shares_20d)
                        cb = self.cost_model.calculate_costs(entry_px, delta_qty, side, slippage_cost=est_slip)
                        est_cost = cb.total_transaction_cost
                remaining_cash = round(remaining_cash - (delta_qty * entry_px + est_cost + est_slip), 2)
            elif delta_qty < 0:
                side = OrderSide.SELL
                sell_qty = abs(delta_qty)
                _, _, est_slip, _ = self.slippage_model.apply_slippage(entry_px, side, sell_qty, session_volume=c.adv_shares_20d)
                cb = self.cost_model.calculate_costs(entry_px, sell_qty, side, slippage_cost=est_slip)
                est_cost = cb.total_transaction_cost
                remaining_cash = round(remaining_cash + (sell_qty * entry_px - est_cost - est_slip), 2)

            if raw_target_shares <= 0:
                continue

            alloc_cap = round(raw_target_shares * entry_px, 2)
            act_w = round(alloc_cap / total_equity, 6) if total_equity > 0 else 0.0
            stop_risk = 0.0
            if c.stop_loss is not None and c.stop_loss < entry_px:
                stop_risk = round(raw_target_shares * (entry_px - float(c.stop_loss)), 2)

            total_costs = round(total_costs + est_cost, 2)
            total_slip = round(total_slip + est_slip, 2)
            total_stop_risk = round(total_stop_risk + stop_risk, 2)
            if c.event_risk_status != "NOT_EVALUATED":
                event_notes.append(f"{c.symbol}: {c.event_risk_status} (policy={c.event_risk_policy_id}, events={len(c.event_risk_event_ids)})")

            allocs.append(
                PositionAllocation(
                    symbol=c.symbol,
                    strategy_id=c.strategy_id,
                    consolidated_strategy_ids=c.consolidated_strategy_ids or [c.strategy_id],
                    sector=c.sector,
                    sector_is_missing=c.sector_is_missing,
                    industry=c.industry,
                    target_weight=round(target_w, 6),
                    target_amount_inr=target_amt,
                    current_shares=cur_qty,
                    current_value_inr=cur_val,
                    entry_price=entry_px,
                    stop_loss=c.stop_loss,
                    target_shares=raw_target_shares,
                    delta_shares=delta_qty,
                    allocated_capital_inr=alloc_cap,
                    actual_weight=act_w,
                    estimated_transaction_cost_inr=round(est_cost, 2),
                    estimated_slippage_inr=round(est_slip, 2),
                    stop_loss_risk_inr=stop_risk,
                    stop_loss_risk_pct_capital=round(100.0 * stop_risk / total_equity, 4) if total_equity > 0 else 0.0,
                    adv_participation_pct=part_pct,
                    estimated_days_to_complete=days_complete,
                    liquidity_eligible=liq_ok,
                    risk_engine_decision=risk_dec_str,
                    risk_contribution_pct=rc_pct_map.get(c.symbol.upper(), 0.0),
                    rationale=f"{opt_result.optimizer_name.value} w={target_w*100:.2f}% -> {raw_target_shares} sh @ ₹{entry_px:.2f} (SL risk=₹{stop_risk:.2f})",
                )
            )

        invested_inr = round(sum(a.allocated_capital_inr for a in allocs), 2)
        actual_w_map = {a.symbol: a.actual_weight for a in allocs}
        final_val = self.constraint_engine.validate(actual_w_map, candidates, cov_res=cov_res)
        port_risk = (
            build_portfolio_risk_report(actual_w_map, cov_res, candidates)
            if cov_res and actual_w_map
            else None
        )
        cash_pct = round(100.0 * remaining_cash / total_equity, 2) if total_equity > 0 else 100.0

        return CapitalAllocationPlan(
            allocation_run_id=run_id,
            decision_date=decision_date,
            operating_mode=self.config.operating_mode,
            optimizer_used=opt_result.optimizer_name,
            solver_status=opt_result.solver_status,
            fallback_used=opt_result.fallback_used,
            total_capital_inr=total_equity,
            starting_cash_inr=round(starting_cash, 2),
            invested_capital_inr=invested_inr,
            cash_reserve_inr=round(remaining_cash, 2),
            cash_reserve_pct=cash_pct,
            total_estimated_costs_inr=total_costs,
            total_estimated_slippage_inr=total_slip,
            total_stop_loss_risk_inr=total_stop_risk,
            allocations=allocs,
            rejected_or_trimmed=trimmed,
            constraint_validation=final_val,
            portfolio_risk=port_risk,
            event_risk_notes=event_notes,
            warnings=list(dict.fromkeys(warns)),
            config_hash=self.config.compute_hash(),
            dataset_hash=cov_res.dataset_hash if cov_res else "",
            created_at_utc=now_utc,
        )

