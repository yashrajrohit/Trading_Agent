"""
Simulation-Only Portfolio Rebalancing Engine for PS-09 (Phase 9).
Compares current holdings against target weights, enforces deviation thresholds,
applies transaction costs + slippage + turnover cap, and never auto-sends orders to PS-03.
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
from backend.portfolio_construction.enums import RebalanceMode
from backend.portfolio_construction.schemas import (
    OptimizerResult,
    PortfolioCandidate,
    RebalanceOrderProposal,
    RebalanceResult,
)


class PortfolioRebalanceEngine:
    """Computes cost-aware, threshold-filtered rebalance trade proposals."""

    def __init__(self, config: Optional[PortfolioConstructionConfig] = None):
        self.config = config or PortfolioConstructionConfig()
        self.cost_model = TransactionCostModel(self.config.cost_liquidity.transaction_cost)
        self.slippage_model = SlippageModel(self.config.cost_liquidity.slippage)
        self.constraint_engine = PortfolioConstraintEngine(self.config)

    def plan_rebalance(
        self,
        target_opt: OptimizerResult,
        candidates: List[PortfolioCandidate],
        current_holdings: Dict[str, int],
        current_prices: Dict[str, float],
        current_cash_inr: float,
        decision_date: str,
        rebalance_mode: Optional[RebalanceMode] = None,
    ) -> RebalanceResult:
        now_utc = datetime.now(timezone.utc).isoformat()
        reb_id = f"PS9REB_{uuid.uuid4().hex[:10].upper()}"
        mode = rebalance_mode or self.config.rebalance.mode
        reb_cfg = self.config.rebalance
        holdings = {k.upper(): int(v) for k, v in current_holdings.items() if v != 0}
        prices = {k.upper(): float(v) for k, v in current_prices.items()}
        cand_map = {c.symbol.upper(): c for c in candidates}

        held_val = sum(qty * prices.get(sym, 0.0) for sym, qty in holdings.items())
        total_equity = round(current_cash_inr + held_val, 2)
        if total_equity <= 0:
            val_rep = self.constraint_engine.validate({}, candidates)
            return RebalanceResult(
                rebalance_id=reb_id,
                decision_date=decision_date,
                rebalance_mode=mode,
                should_rebalance=False,
                current_equity_inr=0.0,
                current_cash_inr=current_cash_inr,
                post_rebalance_cash_inr=current_cash_inr,
                constraint_validation=val_rep,
                explanation="Non-positive equity; rebalance aborted.",
                created_at_utc=now_utc,
            )

        all_syms = sorted(set(holdings.keys()) | set(target_opt.weights.keys()))
        cur_w = {s: (holdings.get(s, 0) * prices.get(s, 0.0)) / total_equity for s in all_syms}
        tgt_w = {s: target_opt.weights.get(s, 0.0) for s in all_syms}

        proposals: List[RebalanceOrderProposal] = []
        raw_buys_val = 0.0
        raw_sells_val = 0.0
        triggered_cnt = 0
        warns: List[str] = []

        # Step 1: Identify threshold-qualifying deviations
        for sym in all_syms:
            px = prices.get(sym)
            if not px or px <= 0:
                warns.append(f"MISSING_CURRENT_PRICE:{sym}")
                continue
            cw = cur_w[sym]
            tw = tgt_w[sym]
            abs_diff_pct = abs(tw - cw) * 100.0
            rel_diff_pct = (abs(tw - cw) / cw * 100.0) if cw > 1e-6 else (100.0 if tw > 0 else 0.0)

            exceeds_thresh = (
                mode in {RebalanceMode.INITIAL_CONSTRUCTION, RebalanceMode.MANUAL_RESEARCH}
                or (tw == 0.0 and holdings.get(sym, 0) > 0)
                or (abs_diff_pct >= reb_cfg.abs_weight_deviation_pct and rel_diff_pct >= reb_cfg.rel_weight_deviation_pct)
            )

            desired_shares = int(math.floor((total_equity * tw) / px))
            cur_shares = holdings.get(sym, 0)
            delta = desired_shares - cur_shares
            notional = abs(delta) * px

            if not exceeds_thresh or delta == 0 or notional < reb_cfg.min_trade_notional_inr:
                proposals.append(
                    RebalanceOrderProposal(
                        symbol=sym,
                        action="SKIP_BELOW_THRESHOLD" if delta != 0 else "HOLD",
                        current_shares=cur_shares,
                        target_shares=cur_shares,
                        delta_shares=0,
                        current_weight_pct=round(cw * 100.0, 2),
                        target_weight_pct=round(tw * 100.0, 2),
                        weight_diff_pct=round((tw - cw) * 100.0, 2),
                        trade_value_inr=0.0,
                        reason=f"Within tolerance (|dw|={abs_diff_pct:.2f}%, notional=₹{notional:.0f}).",
                    )
                )
                continue

            triggered_cnt += 1
            if delta > 0:
                raw_buys_val += notional
            else:
                raw_sells_val += notional
            proposals.append(
                RebalanceOrderProposal(
                    symbol=sym,
                    action="BUY" if delta > 0 else "SELL",
                    current_shares=cur_shares,
                    target_shares=desired_shares,
                    delta_shares=delta,
                    current_weight_pct=round(cw * 100.0, 2),
                    target_weight_pct=round(tw * 100.0, 2),
                    weight_diff_pct=round((tw - cw) * 100.0, 2),
                    trade_value_inr=round(notional, 2),
                    reason=f"Deviation {abs_diff_pct:.2f}% triggered rebalance.",
                )
            )

        # Step 2: Enforce max turnover cap cleanly (one-way turnover <= max_turnover_pct) unless initial construction
        gross_traded = raw_buys_val + raw_sells_val
        one_way_turnover_pct = (0.5 * gross_traded / total_equity) * 100.0
        max_to = reb_cfg.max_turnover_pct
        if mode != RebalanceMode.INITIAL_CONSTRUCTION and one_way_turnover_pct > max_to + 1e-6 and gross_traded > 0:
            scale = max_to / one_way_turnover_pct
            warns.append(f"TURNOVER_CAPPED: {one_way_turnover_pct:.2f}% -> {max_to:.2f}% (scale={scale:.3f})")
            for p in proposals:
                if p.delta_shares != 0:
                    scaled_d = int(math.floor(abs(p.delta_shares) * scale)) * (1 if p.delta_shares > 0 else -1)
                    p.delta_shares = scaled_d
                    p.target_shares = p.current_shares + scaled_d
                    p.trade_value_inr = round(abs(scaled_d) * prices[p.symbol], 2)
                    if scaled_d == 0:
                        p.action = "HOLD"

            # Prevent turnover scaling from leaving > max_holdings active positions via new entries
            max_hold = self.config.constraints.max_holdings
            active_cnt = sum(1 for p in proposals if p.target_shares > 0)
            if active_cnt > max_hold:
                new_buys = sorted(
                    [p for p in proposals if p.current_shares == 0 and p.delta_shares > 0],
                    key=lambda x: (x.target_weight_pct, x.symbol),
                )
                for nb in new_buys:
                    if active_cnt <= max_hold:
                        break
                    nb.delta_shares = 0
                    nb.target_shares = 0
                    nb.trade_value_inr = 0.0
                    nb.action = "HOLD"
                    nb.reason += " (Skipped to respect max_holdings under turnover cap)"
                    active_cnt -= 1

        # Step 3: Compute costs, slippage, and verify post-rebalance cash >= 0 & min reserve
        min_cash_inr = total_equity * (self.config.constraints.min_cash_reserve_pct / 100.0)
        est_cash = current_cash_inr
        total_costs = 0.0
        total_slip = 0.0
        final_w_map: Dict[str, float] = {}

        # Execute sells first so freed cash funds buys cleanly
        for p in sorted(proposals, key=lambda x: (0 if x.delta_shares < 0 else 1, x.symbol)):
            px = prices.get(p.symbol, 0.0)
            c = cand_map.get(p.symbol)
            adv = c.adv_shares_20d if c else None
            if p.delta_shares < 0 and px > 0:
                q = abs(p.delta_shares)
                _, _, sl, _ = self.slippage_model.apply_slippage(px, OrderSide.SELL, q, session_volume=adv)
                cb = self.cost_model.calculate_costs(px, q, OrderSide.SELL, slippage_cost=sl)
                p.estimated_transaction_cost_inr = cb.total_transaction_cost
                p.estimated_slippage_inr = sl
                est_cash += (q * px - cb.total_transaction_cost - sl)
                total_costs += cb.total_transaction_cost
                total_slip += sl
            elif p.delta_shares > 0 and px > 0:
                q = p.delta_shares
                _, _, sl, _ = self.slippage_model.apply_slippage(px, OrderSide.BUY, q, session_volume=adv)
                cb = self.cost_model.calculate_costs(px, q, OrderSide.BUY, slippage_cost=sl)
                needed = q * px + cb.total_transaction_cost + sl
                if est_cash - needed < min_cash_inr - 1e-6:
                    avail = max(0.0, est_cash - min_cash_inr)
                    q = max(0, int(math.floor(avail / (px * 1.003))))
                    p.delta_shares = q
                    p.target_shares = p.current_shares + q
                    p.trade_value_inr = round(q * px, 2)
                    if q == 0:
                        p.action = "HOLD"
                        p.reason += " (Insufficient cash above reserve)"
                    else:
                        _, _, sl, _ = self.slippage_model.apply_slippage(px, OrderSide.BUY, q, session_volume=adv)
                        cb = self.cost_model.calculate_costs(px, q, OrderSide.BUY, slippage_cost=sl)
                if p.delta_shares > 0:
                    p.estimated_transaction_cost_inr = cb.total_transaction_cost
                    p.estimated_slippage_inr = sl
                    est_cash -= (p.delta_shares * px + cb.total_transaction_cost + sl)
                    total_costs += cb.total_transaction_cost
                    total_slip += sl

            final_shares = p.target_shares
            if final_shares > 0 and px > 0:
                final_w_map[p.symbol] = round((final_shares * px) / total_equity, 6)

        final_gross = sum(p.trade_value_inr for p in proposals if p.delta_shares != 0)
        final_to_pct = round((0.5 * final_gross / total_equity) * 100.0, 2)
        val_rep = self.constraint_engine.validate(final_w_map, candidates, current_weights=cur_w if mode != RebalanceMode.INITIAL_CONSTRUCTION else None)
        should_reb = any(p.delta_shares != 0 for p in proposals) and val_rep.is_feasible

        return RebalanceResult(
            rebalance_id=reb_id,
            decision_date=decision_date,
            rebalance_mode=mode,
            should_rebalance=should_reb,
            current_equity_inr=total_equity,
            current_cash_inr=round(current_cash_inr, 2),
            post_rebalance_cash_inr=round(est_cash, 2),
            estimated_turnover_pct=final_to_pct,
            estimated_total_costs_inr=round(total_costs, 2),
            estimated_total_slippage_inr=round(total_slip, 2),
            order_proposals=proposals,
            constraint_validation=val_rep,
            explanation=(
                f"Rebalance ({mode.value}): {sum(1 for p in proposals if p.delta_shares != 0)} trades proposed, "
                f"turnover={final_to_pct:.2f}%, costs=₹{total_costs:.2f}, post_cash=₹{est_cash:,.2f}."
            ),
            paper_execution_performed=False,
            warnings=warns,
            config_hash=self.config.compute_hash(),
            created_at_utc=now_utc,
        )
