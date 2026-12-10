"""
Signal Attribution & Original Trade Plan Capture Service for PS-06.
Preserves historical signal, trade plan, and risk approval snapshots cleanly
without ever inventing missing strategies or overwriting original plan values.
"""

from typing import Dict, List, Optional, Tuple

from backend.paper_trading.schemas.fill_schema import PaperSignalRecordSchema
from backend.paper_trading.schemas.order_schema import PaperOrder
from backend.trade_journal.enums import AttributionStatus
from backend.trade_journal.schemas import OriginalTradePlanSnapshot, SignalAttribution
from backend.trade_journal.services.source_loader import AccountSourceBundle


class SignalAttributionService:
    """Resolves complete, partial, ambiguous, or missing signal/plan lineage."""

    @staticmethod
    def extract_attribution_and_plan(
        orders: List[PaperOrder],
        bundle: AccountSourceBundle,
    ) -> Tuple[SignalAttribution, OriginalTradePlanSnapshot]:
        notes: List[str] = []

        # Index paper_signals cleanly by order_id & trade_plan_id & signal_id
        sig_by_order: Dict[str, PaperSignalRecordSchema] = {}
        sig_by_plan: Dict[str, PaperSignalRecordSchema] = {}
        for s in bundle.signals:
            if s.order_id:
                sig_by_order[s.order_id] = s
            if s.trade_plan_id:
                sig_by_plan[s.trade_plan_id] = s

        matched_paper_sig: Optional[PaperSignalRecordSchema] = None
        for o in orders:
            if o.order_id in sig_by_order:
                matched_paper_sig = sig_by_order[o.order_id]
                break
            if o.trade_plan_id and o.trade_plan_id in sig_by_plan:
                matched_paper_sig = sig_by_plan[o.trade_plan_id]
                break

        order_strat_ids = {
            o.strategy_id.strip()
            for o in orders
            if o.strategy_id and str(o.strategy_id).strip() and str(o.strategy_id).strip().upper() != "UNKNOWN"
        }
        order_plan_ids = [o.trade_plan_id for o in orders if o.trade_plan_id]
        order_risk_ids = [o.risk_approval_id for o in orders if o.risk_approval_id]

        trade_plan_id = (
            matched_paper_sig.trade_plan_id
            if matched_paper_sig
            else (order_plan_ids[0] if order_plan_ids else None)
        )
        signal_id = matched_paper_sig.signal_id if matched_paper_sig else None
        risk_approval_id = (
            matched_paper_sig.risk_decision_id
            if matched_paper_sig
            else (order_risk_ids[0] if order_risk_ids else None)
        )

        # Lookup optional PS-02 Signal / Plan JSON + PaperRiskDecision JSON
        ps02_sig = bundle.strategy_signals_by_id.get(signal_id, {}) if signal_id else {}
        ps02_plan = bundle.trade_plans_by_id.get(trade_plan_id, {}) if trade_plan_id else {}
        risk_dec = (
            bundle.risk_decisions_by_id.get(risk_approval_id, {})
            if risk_approval_id
            else (bundle.risk_decisions_by_plan.get(trade_plan_id, {}) if trade_plan_id else {})
        )

        strategy_id: Optional[str] = (
            matched_paper_sig.strategy_id
            if matched_paper_sig and matched_paper_sig.strategy_id
            else (ps02_plan.get("strategy_id") or ps02_sig.get("strategy_id"))
        )
        if not strategy_id and len(order_strat_ids) == 1:
            strategy_id = next(iter(order_strat_ids))
        elif len(order_strat_ids) > 1:
            notes.append(f"Multiple distinct strategy_ids found across orders: {sorted(order_strat_ids)}")

        strategy_name = ps02_sig.get("strategy_name") or ps02_plan.get("strategy_name")
        strategy_version = ps02_sig.get("strategy_version") or ps02_plan.get("strategy_version")
        strategy_cfg_hash = ps02_plan.get("strategy_config_hash")
        market_regime = (
            (matched_paper_sig.market_regime if matched_paper_sig else None)
            or ps02_sig.get("market_regime")
            or ps02_plan.get("market_regime")
            or "UNKNOWN"
        )

        # Determine AttributionStatus strictly without guessing
        if len(order_strat_ids) > 1:
            att_status = AttributionStatus.AMBIGUOUS
        elif signal_id and strategy_id and trade_plan_id and risk_approval_id:
            att_status = AttributionStatus.COMPLETE
        elif strategy_id or trade_plan_id or risk_approval_id or signal_id:
            att_status = AttributionStatus.PARTIAL
            if not signal_id:
                notes.append("Original signal_id unavailable; preserved partial order/risk lineage.")
        else:
            att_status = AttributionStatus.MISSING
            notes.append("No strategy, signal, or plan metadata present; kept attribution strictly MISSING/UNKNOWN.")

        sig_att = SignalAttribution(
            attribution_status=att_status,
            signal_id=signal_id,
            strategy_id=strategy_id,
            strategy_name=strategy_name,
            strategy_version=strategy_version,
            strategy_config_hash=strategy_cfg_hash,
            watchlist_id=ps02_sig.get("watchlist_id") or ps02_plan.get("watchlist_id"),
            signal_timestamp=ps02_sig.get("signal_timestamp") or (matched_paper_sig.created_at if matched_paper_sig else None),
            signal_direction=ps02_sig.get("direction") or ps02_plan.get("direction") or "LONG",
            signal_strength=ps02_sig.get("signal_strength") or ps02_plan.get("signal_strength"),
            market_regime=market_regime,
            scanner_score=ps02_plan.get("watchlist_score"),
            supporting_indicators=dict(ps02_sig.get("supporting_indicators") or {}),
            supporting_conditions=list(ps02_sig.get("supporting_conditions") or []),
            reason_codes=list(ps02_sig.get("reason_codes") or []),
            trade_plan_id=trade_plan_id,
            risk_approval_id=risk_approval_id,
            risk_decision=risk_dec.get("decision") or (matched_paper_sig.risk_decision if matched_paper_sig else None),
            risk_amount=risk_dec.get("risk_amount"),
            risk_percentage=risk_dec.get("risk_percentage"),
            notes=notes,
        )

        # Extract immutable OriginalTradePlanSnapshot from earliest initiation source
        first_buy = next((o for o in orders if (o.side.value if hasattr(o.side, "value") else str(o.side)) == "BUY"), orders[0] if orders else None)

        planned_entry = (
            ps02_plan.get("entry_price")
            or (matched_paper_sig.entry_price if matched_paper_sig and matched_paper_sig.entry_price > 0 else None)
            or (first_buy.limit_price if first_buy and first_buy.limit_price else None)
            or (first_buy.execution_metadata.get("reference_price") if first_buy else None)
        )
        planned_stop = (
            ps02_plan.get("stop_loss")
            or (matched_paper_sig.stop_loss if matched_paper_sig and matched_paper_sig.stop_loss > 0 else None)
            or (first_buy.planned_stop_loss if first_buy else None)
        )
        planned_target = (
            ps02_plan.get("target_price")
            or (matched_paper_sig.target_price if matched_paper_sig and matched_paper_sig.target_price > 0 else None)
            or (first_buy.planned_target_price if first_buy else None)
        )
        planned_qty = (
            risk_dec.get("approved_quantity")
            or (matched_paper_sig.approved_quantity if matched_paper_sig and matched_paper_sig.approved_quantity > 0 else None)
            or ps02_plan.get("quantity")
            or (first_buy.quantity if first_buy else None)
        )

        risk_per_share: Optional[float] = None
        max_risk: Optional[float] = None
        reward: Optional[float] = None
        rr_ratio: Optional[float] = ps02_plan.get("reward_risk_ratio")

        if planned_entry is not None and planned_stop is not None and planned_entry > planned_stop > 0:
            risk_per_share = round(float(planned_entry) - float(planned_stop), 4)
            if planned_qty and planned_qty > 0:
                max_risk = round(risk_per_share * int(planned_qty), 2)
            if planned_target is not None and planned_target > planned_entry:
                rew_per_share = float(planned_target) - float(planned_entry)
                if planned_qty and planned_qty > 0:
                    reward = round(rew_per_share * int(planned_qty), 2)
                if rr_ratio is None and risk_per_share > 0:
                    rr_ratio = round(rew_per_share / risk_per_share, 2)
        elif risk_dec.get("risk_amount"):
            max_risk = float(risk_dec["risk_amount"])

        plan_snap = OriginalTradePlanSnapshot(
            planning_timestamp=ps02_plan.get("created_at") or (matched_paper_sig.created_at if matched_paper_sig else (first_buy.submitted_at if first_buy else None)),
            planned_entry=float(planned_entry) if planned_entry is not None else None,
            planned_stop=float(planned_stop) if planned_stop is not None else None,
            planned_target=float(planned_target) if planned_target is not None else None,
            planned_quantity=int(planned_qty) if planned_qty is not None else None,
            planned_position_value=(
                round(float(planned_entry) * int(planned_qty), 2)
                if planned_entry is not None and planned_qty is not None
                else None
            ),
            planned_risk_per_share=risk_per_share,
            planned_max_risk=max_risk,
            planned_reward=reward,
            planned_rr_ratio=float(rr_ratio) if rr_ratio is not None else None,
            holding_period_estimate=ps02_plan.get("holding_period_estimate"),
            trade_rationale=ps02_plan.get("trade_rationale"),
            invalidation_conditions=list(ps02_plan.get("invalidation_conditions") or []),
        )

        return sig_att, plan_snap

