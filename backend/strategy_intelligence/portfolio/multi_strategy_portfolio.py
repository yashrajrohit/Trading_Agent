"""
Stage 7: Multi-Strategy Portfolio Aggregation, Shared-Capital Constraints
and Deterministic Signal Conflict Resolution Engine (PS-11).
Reuses PS-09 exposure/sector preservation, PS-10 liquidity/cost models,
and StrategyService point-in-time signal inspection cleanly without trading.
"""

from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
import uuid

from backend.backtesting.execution.slippage_model import SlippageModel
from backend.backtesting.execution.transaction_cost_model import TransactionCostModel
from backend.backtesting.schemas.execution_schema import OrderSide
from backend.strategy_intelligence.adapters.platform_adapters import (
    PlatformDataAdapter,
    StrategyBacktestBundle,
)
from backend.strategy_intelligence.config import StrategyIntelligenceConfig
from backend.strategy_intelligence.enums import AllocationMethodType, SignalConflictPolicy
from backend.strategy_intelligence.schemas import (
    ConflictResolutionEvent,
    MultiStrategyPortfolioReport,
    StrategyPerformanceSnapshot,
)


class MultiStrategyPortfolioEngine:
    """Aggregates multi-strategy capital, stock exposures, conflicts, costs & capacity."""

    def __init__(
        self,
        config: Optional[StrategyIntelligenceConfig] = None,
        adapter: Optional[PlatformDataAdapter] = None,
    ):
        self.config = config or StrategyIntelligenceConfig()
        self.adapter = adapter or PlatformDataAdapter(config=self.config)
        self.cost_model = TransactionCostModel(self.adapter.ps10_service.config.transaction_cost)
        self.slippage_model = SlippageModel(self.adapter.ps10_service.config.slippage)

    def _gather_signals_snapshot(
        self,
        as_of_date: str,
        bundles: Dict[str, StrategyBacktestBundle],
        strategy_weights: Dict[str, float],
        explicit_signals: Optional[Dict[str, List[Dict[str, Any]]]] = None,
    ) -> Dict[str, List[Dict[str, Any]]]:
        """Use caller-provided signals or latest observed open/recent trade signals <= as_of_date."""
        if explicit_signals is not None:
            return explicit_signals

        out: Dict[str, List[Dict[str, Any]]] = {}
        for sid, wt in strategy_weights.items():
            if wt <= 0:
                continue
            b = bundles.get(sid)
            if not b or not b.trades:
                out[sid] = []
                continue
            # Recent trades active near decision window <= as_of_date (top 3 most recent symbols)
            recent = [t for t in b.trades if str(t.get("entry_date", ""))[:10] <= as_of_date]
            recent.sort(key=lambda x: str(x.get("entry_date", "")), reverse=True)
            seen = set()
            picks = []
            for t in recent:
                sym = str(t["symbol"]).upper()
                if sym in seen:
                    continue
                seen.add(sym)
                picks.append(
                    {
                        "symbol": sym,
                        "side": str(t.get("side", "BUY")).upper(),
                        "entry_price": float(t.get("entry_price") or 100.0),
                        "requested_capital_inr": round(wt * self.config.initial_capital_inr / 3.0, 2),
                    }
                )
                if len(picks) >= 3:
                    break
            out[sid] = picks
        return out

    def build_portfolio_view(
        self,
        as_of_date: str,
        allocation_method: AllocationMethodType,
        strategy_weights: Dict[str, float],
        snapshots: List[StrategyPerformanceSnapshot],
        bundles: Dict[str, StrategyBacktestBundle],
        conflict_policy: SignalConflictPolicy = SignalConflictPolicy.NET_COMPATIBLE_EXPOSURE,
        total_capital_inr: Optional[float] = None,
        explicit_signals: Optional[Dict[str, List[Dict[str, Any]]]] = None,
    ) -> MultiStrategyPortfolioReport:
        run_id = f"PS11PRT_{uuid.uuid4().hex[:10].upper()}"
        cap = float(total_capital_inr or self.config.initial_capital_inr)
        min_cash_frac = self.config.constraints.min_cash_reserve_pct / 100.0
        max_deployable = cap * (1.0 - min_cash_frac)

        # Normalize positive strategy weights cleanly so allocated capital <= max_deployable (no negative cash)
        clean_w = {s: max(0.0, float(v)) for s, v in strategy_weights.items()}
        w_sum = sum(clean_w.values())
        if w_sum > (1.0 - min_cash_frac) + 1e-9:
            scale = (1.0 - min_cash_frac) / w_sum
            clean_w = {s: round(v * scale, 6) for s, v in clean_w.items()}
        allocated_cap = round(sum(clean_w.values()) * cap, 2)
        cash_res = round(max(0.0, cap - allocated_cap), 2)
        strat_alloc_inr = {s: round(v * cap, 2) for s, v in sorted(clean_w.items())}

        # Family weights
        fam_w: Dict[str, float] = {}
        for s, v in clean_w.items():
            fam = self.config.strategy_families.get(s, "OTHER")
            fam_w[fam] = round(fam_w.get(fam, 0.0) + v, 6)

        sig_map = self._gather_signals_snapshot(as_of_date, bundles, clean_w, explicit_signals=explicit_signals)

        # Group signals by stock to detect overlaps & opposing BUY/SELL conflicts
        by_sym: Dict[str, List[Dict[str, Any]]] = {}
        for sid, slist in sig_map.items():
            for item in slist:
                sym = str(item["symbol"]).upper()
                by_sym.setdefault(sym, []).append(
                    {
                        "strategy_id": sid,
                        "strategy_weight": clean_w.get(sid, 0.0),
                        "side": str(item.get("side", "BUY")).upper(),
                        "entry_price": float(item.get("entry_price") or 100.0),
                        "requested_capital_inr": float(item.get("requested_capital_inr") or 0.0),
                    }
                )

        conflict_events: List[ConflictResolutionEvent] = []
        raw_sym_cap: Dict[str, float] = {}
        raw_sym_net_dir: Dict[str, float] = {}
        rejected_or_scaled = 0

        for sym, legs in sorted(by_sym.items()):
            sides = {lg["side"] for lg in legs}
            if len(legs) > 1 or len(sides) > 1:
                strat_sides = {lg["strategy_id"]: lg["side"] for lg in legs}
                if len(sides) > 1:
                    # True opposing BUY vs SELL conflict!
                    buy_cap = sum(lg["requested_capital_inr"] for lg in legs if lg["side"] == "BUY")
                    sell_cap = sum(lg["requested_capital_inr"] for lg in legs if lg["side"] == "SELL")
                    if conflict_policy == SignalConflictPolicy.NET_COMPATIBLE_EXPOSURE:
                        net_c = max(0.0, buy_cap - sell_cap)
                        act = "NETTED_LONG" if net_c > 0 else "CANCELLED_OPPOSING_SIGNALS"
                        if net_c == 0:
                            rejected_or_scaled += 1
                        raw_sym_cap[sym] = net_c
                        raw_sym_net_dir[sym] = buy_cap - sell_cap
                    elif conflict_policy == SignalConflictPolicy.PRIORITY_ALLOCATION_WEIGHTED:
                        winner = max(legs, key=lambda x: (x["strategy_weight"], x["requested_capital_inr"]))
                        net_c = winner["requested_capital_inr"] if winner["side"] == "BUY" else 0.0
                        act = f"PRIORITY_WINNER:{winner['strategy_id']}({winner['side']})"
                        rejected_or_scaled += len(legs) - 1
                        raw_sym_cap[sym] = net_c
                        raw_sym_net_dir[sym] = net_c if winner["side"] == "BUY" else -winner["requested_capital_inr"]
                    elif conflict_policy == SignalConflictPolicy.RISK_WEIGHTED_AGGREGATION:
                        net_c = max(0.0, 0.5 * (buy_cap - sell_cap))
                        act = "RISK_DAMPENED_NET"
                        rejected_or_scaled += 1
                        raw_sym_cap[sym] = net_c
                        raw_sym_net_dir[sym] = net_c
                    else:  # SUBPORTFOLIO_ISOLATION
                        net_c = buy_cap
                        act = "ISOLATED_SLEEVES_GROSS"
                        raw_sym_cap[sym] = net_c
                        raw_sym_net_dir[sym] = buy_cap - sell_cap
                    conflict_events.append(
                        ConflictResolutionEvent(
                            symbol=sym,
                            conflicting_strategies=strat_sides,
                            resolution_policy=conflict_policy,
                            resolved_action=act,
                            resolved_net_capital_inr=round(net_c, 2),
                            notes="Opposing BUY/SELL strategy signals resolved deterministically.",
                        )
                    )
                else:
                    # Overlapping aligned entries -> combine subject to capital budget
                    tot_req = sum(lg["requested_capital_inr"] for lg in legs)
                    if conflict_policy == SignalConflictPolicy.PRIORITY_ALLOCATION_WEIGHTED:
                        winner = max(legs, key=lambda x: x["strategy_weight"])
                        chosen = winner["requested_capital_inr"]
                        act = f"OVERLAP_TOP_PRIORITY:{winner['strategy_id']}"
                        rejected_or_scaled += len(legs) - 1
                    elif conflict_policy == SignalConflictPolicy.RISK_WEIGHTED_AGGREGATION:
                        chosen = min(tot_req, max(lg["requested_capital_inr"] for lg in legs) * 1.25)
                        act = "OVERLAP_RISK_CAPPED_BLEND"
                    else:
                        chosen = tot_req
                        act = "OVERLAP_AGGREGATED"
                    raw_sym_cap[sym] = chosen
                    raw_sym_net_dir[sym] = chosen if next(iter(sides)) == "BUY" else -chosen
                    conflict_events.append(
                        ConflictResolutionEvent(
                            symbol=sym,
                            conflicting_strategies=strat_sides,
                            resolution_policy=conflict_policy,
                            resolved_action=act,
                            resolved_net_capital_inr=round(chosen, 2),
                            notes="Multi-strategy overlapping stock signal handled.",
                        )
                    )
            else:
                lg = legs[0]
                c_req = lg["requested_capital_inr"]
                raw_sym_cap[sym] = c_req if lg["side"] == "BUY" else 0.0
                raw_sym_net_dir[sym] = c_req if lg["side"] == "BUY" else -c_req

        # Enforce hard shared capital ceiling (no duplicate capital or negative cash)
        tot_sym_cap = sum(raw_sym_cap.values())
        if tot_sym_cap > max_deployable and tot_sym_cap > 0:
            cap_scale = max_deployable / tot_sym_cap
            raw_sym_cap = {k: round(v * cap_scale, 2) for k, v in raw_sym_cap.items()}
            raw_sym_net_dir = {k: round(v * cap_scale, 2) for k, v in raw_sym_net_dir.items()}
            rejected_or_scaled += 1

        stock_weights = {k: round(v / cap, 6) for k, v in raw_sym_cap.items() if v > 0}
        gross_exp = round(100.0 * sum(raw_sym_cap.values()) / cap, 2)
        net_exp = round(100.0 * sum(raw_sym_net_dir.values()) / cap, 2)

        # Check Stock sector metadata honestly via DB without fabricating
        sectors = self.adapter.get_stock_sectors_map(list(stock_weights.keys()))
        miss_sec = sum(1 for k in stock_weights if not sectors.get(k))

        # Estimate portfolio execution costs & PS-10 5% ADV capacity
        est_cost = 0.0
        cap_candidates: List[float] = []
        for sym, c_amt in raw_sym_cap.items():
            if c_amt <= 0:
                continue
            liq = self.adapter.ps10_service.liquidity_analyzer.evaluate_symbol(sym, as_of_date)
            px = liq.last_close or 100.0
            sh = max(1, int(c_amt // px))
            _, _, sl, _ = self.slippage_model.apply_slippage(px, OrderSide.BUY, sh, session_volume=liq.adv_shares)
            cb = self.cost_model.calculate_costs(px, sh, OrderSide.BUY, slippage_cost=sl)
            est_cost += cb.total_transaction_cost + sl
            wt = stock_weights.get(sym, 0.0)
            if liq.adv_value_inr and liq.adv_value_inr > 0 and wt > 0:
                cap_candidates.append((liq.adv_value_inr * 0.05) / wt)

        # Combine weighted gross & net P&L from underlying strategy bundles
        gross_pnl = sum(clean_w.get(s, 0.0) * (bundles[s].gross_pnl if s in bundles else 0.0) for s in clean_w)
        net_pnl = sum(clean_w.get(s, 0.0) * (bundles[s].net_pnl if s in bundles else 0.0) for s in clean_w)

        warns: List[str] = []
        if miss_sec > 0:
            warns.append(f"STOCK_SECTOR_MISSING:{miss_sec} symbols lack sector metadata (preserved as missing).")
        if conflict_events:
            warns.append(f"SIGNAL_CONFLICTS_RESOLVED:{len(conflict_events)} multi-strategy overlaps/opposites resolved via {conflict_policy.value}.")

        return MultiStrategyPortfolioReport(
            portfolio_run_id=run_id,
            as_of_date=as_of_date,
            allocation_method=allocation_method,
            conflict_policy=conflict_policy,
            total_capital_inr=round(cap, 2),
            allocated_capital_inr=allocated_cap,
            cash_reserve_inr=cash_res,
            strategy_allocations_inr=strat_alloc_inr,
            aggregated_stock_weights=stock_weights,
            aggregated_family_weights=fam_w,
            sector_metadata_missing_count=miss_sec,
            gross_exposure_pct=gross_exp,
            net_directional_exposure_pct=net_exp,
            conflicts_detected=len(conflict_events),
            conflict_events=conflict_events,
            rejected_or_scaled_count=rejected_or_scaled,
            estimated_execution_cost_inr=round(est_cost, 2),
            estimated_turnover_pct=round(gross_exp, 2),
            portfolio_capacity_5pct_adv_inr=round(min(cap_candidates), 2) if cap_candidates else None,
            gross_pnl_inr=round(gross_pnl, 2),
            net_pnl_inr=round(net_pnl, 2),
            warnings=warns,
            config_hash=self.config.compute_hash(),
            created_at_utc=datetime.now(timezone.utc).isoformat(),
        )

