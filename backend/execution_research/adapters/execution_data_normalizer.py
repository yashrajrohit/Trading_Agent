"""
Execution Data Normalization & Quality Audit Engine (PS-10 Phase 2).
Strictly read-only against PS-03 MockBroker (`PaperTradingStorage`), PS-06 `TradeJournalService` /
`ExecutionAnalyticsService`, and PS-02 `BacktestOrderRecord` / `BacktestFillRecord`.
Never modifies source records or labels simulated records as observed paper execution.
"""

from datetime import datetime, timezone
import json
from typing import Any, Dict, List, Optional, Tuple
import uuid

from backend.database.connection import get_db_session
from backend.database.models import BacktestFillRecord, BacktestOrderRecord
from backend.execution_research.enums import EvidenceSourceType, ExecutionDataQualityStatus
from backend.execution_research.schemas import (
    ExecutionDataQualityReport,
    NormalizedExecutionOrder,
    NormalizedFillRecord,
)
from backend.paper_trading.schemas.order_schema import PaperOrderStatus, VALID_ORDER_TRANSITIONS
from backend.paper_trading.storage.paper_trading_storage import PaperTradingStorage
from backend.trade_journal.services.execution_analytics_service import ExecutionAnalyticsService
from backend.trade_journal.services.trade_journal_service import TradeJournalService
from backend.utils.helpers import MARKET_TZ


def _normalize_ts(ts: Optional[str]) -> Tuple[Optional[str], Optional[str]]:
    if not ts:
        return None, None
    try:
        dt = datetime.fromisoformat(str(ts))
        if dt.tzinfo is None:
            dt = MARKET_TZ.localize(dt)
        ist_iso = dt.astimezone(MARKET_TZ).isoformat()
        utc_iso = dt.astimezone(timezone.utc).isoformat()
        return ist_iso, utc_iso
    except Exception:
        return None, None


class ExecutionDataNormalizer:
    """Normalizes PS-03 paper records & PS-02 backtest records into unified PS-10 schemas."""

    def __init__(
        self,
        paper_storage: Optional[PaperTradingStorage] = None,
        journal_service: Optional[TradeJournalService] = None,
    ):
        self.paper_storage = paper_storage or PaperTradingStorage()
        self.journal_service = journal_service or TradeJournalService(paper_storage=self.paper_storage)
        self.ps06_exec_analytics: ExecutionAnalyticsService = self.journal_service.execution_service

    def normalize_ps03_account(
        self, account_id_or_name: str = "paper_nifty50_default"
    ) -> Tuple[List[NormalizedExecutionOrder], Dict[str, Any], Dict[str, int]]:
        acc = (
            self.paper_storage.load_account_by_name(account_id_or_name)
            or self.paper_storage.load_account(account_id_or_name)
        )
        counters = {"duplicate_fills": 0, "qty_mismatch": 0, "bad_transitions": 0, "missing_ref": 0}
        ps06_metrics: Dict[str, Any] = {}
        if not acc:
            return [], ps06_metrics, counters

        orders = self.paper_storage.load_orders(acc.account_id)
        fills = self.paper_storage.load_fills(acc.account_id)
        events = self.paper_storage.load_broker_events(acc.account_id)

        # Reuse PS-06 TradeDiscovery + ExecutionAnalytics when episodes/orders exist
        try:
            eps = self.journal_service.discover_trades(acc.account_id)
            bundle = self.journal_service.source_loader.load_account_bundle(acc.account_id)
            if eps:
                ps06_list = [self.ps06_exec_analytics.analyze_episode(ep, bundle) for ep in eps]
                ps06_metrics = {
                    "episodes_analyzed": len(ps06_list),
                    "total_slippage_cost": round(sum(x.total_slippage_cost for x in ps06_list), 2),
                    "total_costs_inr": round(sum(x.total_costs.total_transaction_cost for x in ps06_list), 2),
                }
        except Exception:
            ps06_metrics = {}

        fills_by_order: Dict[str, List[NormalizedFillRecord]] = {}
        seen_fill_ids = set()
        for f in fills:
            if f.fill_id in seen_fill_ids:
                counters["duplicate_fills"] += 1
                continue
            seen_fill_ids.add(f.fill_id)
            ist_f, utc_f = _normalize_ts(f.fill_timestamp)
            cb = f.cost_breakdown
            nf = NormalizedFillRecord(
                fill_id=f.fill_id,
                order_id=f.order_id,
                symbol=f.symbol,
                side=f.side.value if hasattr(f.side, "value") else str(f.side),
                quantity=int(f.quantity),
                reference_price=float(f.reference_price) if f.reference_price else None,
                fill_price=float(f.fill_price),
                slippage_bps=float(f.slippage_bps),
                slippage_amount=float(f.slippage_amount),
                transaction_cost=float(cb.total_transaction_cost) if cb else 0.0,
                brokerage=float(cb.brokerage) if cb else 0.0,
                stt=float(cb.stt) if cb else 0.0,
                exchange_charges=float(cb.exchange_charges) if cb else 0.0,
                sebi_charges=float(cb.sebi_charges) if cb else 0.0,
                stamp_duty=float(cb.stamp_duty) if cb else 0.0,
                gst=float(cb.gst) if cb else 0.0,
                fill_timestamp_ist=ist_f,
                fill_timestamp_utc=utc_f,
                market_source=f.market_source,
                provenance=EvidenceSourceType.OBSERVED_PAPER_EXECUTION,
            )
            fills_by_order.setdefault(f.order_id, []).append(nf)

        out: List[NormalizedExecutionOrder] = []
        for o in orders:
            o_fills = fills_by_order.get(o.order_id, [])
            issues: List[str] = []
            sum_fill_qty = sum(f.quantity for f in o_fills)
            if o.filled_quantity != sum_fill_qty:
                issues.append(f"QTY_MISMATCH:order_filled={o.filled_quantity} vs fills_sum={sum_fill_qty}")
                counters["qty_mismatch"] += 1
            if o.quantity <= 0 or o.filled_quantity < 0 or o.filled_quantity > o.quantity:
                issues.append("INVALID_ORDER_QUANTITIES")
            if o.filled_quantity > 0 and not any(f.reference_price for f in o_fills):
                issues.append("MISSING_EXECUTION_REFERENCE")
                counters["missing_ref"] += 1
            if o.order_status in {PaperOrderStatus.FILLED, PaperOrderStatus.PARTIALLY_FILLED} and not o.submitted_at:
                issues.append("MISSING_SUBMISSION_TIMESTAMP")

            # Check terminal/lifecycle sanity against PS-03 state machine if invalid status
            try:
                _ = PaperOrderStatus(o.order_status)
            except Exception:
                issues.append(f"UNKNOWN_ORDER_STATUS:{o.order_status}")
                counters["bad_transitions"] += 1

            ist_cr, _ = _normalize_ts(getattr(o, "created_at", None) or o.submitted_at)
            ist_sub, _ = _normalize_ts(o.submitted_at)
            ist_ff, _ = _normalize_ts(o.first_fill_at or (o_fills[0].fill_timestamp_ist if o_fills else None))
            ist_lf, _ = _normalize_ts(o_fills[-1].fill_timestamp_ist if o_fills else None)
            ist_comp, _ = _normalize_ts(o.completed_at)
            canc_raw = getattr(o, "cancelled_at", None)
            if not canc_raw and o.order_status == PaperOrderStatus.CANCELLED:
                canc_raw = o.completed_at
            ist_canc, _ = _normalize_ts(canc_raw)

            # Simulated latency check (only PS-03 acceptance->eligibility diff when recorded)
            sim_lat = None
            elig_raw = getattr(o, "eligible_at", None) or getattr(o, "eligible_for_fill_at", None)
            if o.accepted_at and elig_raw:
                try:
                    t1 = datetime.fromisoformat(o.accepted_at)
                    t2 = datetime.fromisoformat(elig_raw)
                    sim_lat = round(max(0.0, (t2 - t1).total_seconds() * 1000.0), 2)
                except Exception:
                    sim_lat = None

            q_stat = ExecutionDataQualityStatus.VALID
            if any(x.startswith("INVALID") or x.startswith("UNKNOWN") for x in issues):
                q_stat = ExecutionDataQualityStatus.INVALID
            elif any(x.startswith("QTY_MISMATCH") for x in issues):
                q_stat = ExecutionDataQualityStatus.INCOMPLETE
            elif issues:
                q_stat = ExecutionDataQualityStatus.VALID_WITH_LIMITATIONS

            tot_tx = round(sum(f.transaction_cost for f in o_fills), 2)
            tot_sl = round(sum(abs(f.slippage_amount or 0.0) for f in o_fills), 2)
            meta_ref = o.execution_metadata.get("reference_price") if isinstance(getattr(o, "execution_metadata", None), dict) else None
            ref_px = o_fills[0].reference_price if o_fills else getattr(o, "reference_price", meta_ref)

            out.append(
                NormalizedExecutionOrder(
                    order_id=o.order_id,
                    parent_order_id=getattr(o, "parent_order_id", None),
                    trade_id=o.trade_plan_id,
                    account_id=o.account_id,
                    symbol=o.symbol,
                    side=o.side.value if hasattr(o.side, "value") else str(o.side),
                    order_type=o.order_type.value if hasattr(o.order_type, "value") else str(o.order_type),
                    requested_quantity=int(o.quantity),
                    filled_quantity=int(o.filled_quantity),
                    remaining_quantity=int(o.remaining_quantity),
                    average_fill_price=float(o.average_fill_price) if o.average_fill_price else None,
                    reference_price=float(ref_px) if ref_px else None,
                    order_status=o.order_status.value if hasattr(o.order_status, "value") else str(o.order_status),
                    strategy_id=o.strategy_id or "UNKNOWN",
                    created_at_ist=ist_cr,
                    submitted_at_ist=ist_sub,
                    first_fill_at_ist=ist_ff,
                    last_fill_at_ist=ist_lf,
                    completed_at_ist=ist_comp,
                    cancelled_at_ist=ist_canc,
                    simulated_latency_ms=sim_lat,
                    total_transaction_cost=tot_tx,
                    total_slippage_cost=tot_sl,
                    fills=o_fills,
                    provenance=EvidenceSourceType.OBSERVED_PAPER_EXECUTION,
                    quality_status=q_stat,
                    quality_issues=issues,
                )
            )
        return out, ps06_metrics, counters

    def load_simulated_backtest_orders(
        self, backtest_id: Optional[str] = None, limit: int = 1000
    ) -> List[NormalizedExecutionOrder]:
        """Load persisted PS-02 simulated orders & fills strictly tagged as SIMULATED."""
        with get_db_session() as db:
            oq = db.query(BacktestOrderRecord)
            if backtest_id:
                oq = oq.filter(BacktestOrderRecord.backtest_id == backtest_id)
            orders = oq.limit(limit).all()
            if not orders:
                return []
            bt_ids = list({o.backtest_id for o in orders})
            raw_oids = list({o.order_id.removeprefix(f"{o.backtest_id}_") for o in orders} | {o.order_id for o in orders})
            fills_rows = (
                db.query(BacktestFillRecord)
                .filter(BacktestFillRecord.backtest_id.in_(bt_ids), BacktestFillRecord.order_id.in_(raw_oids))
                .all()
            )

            fills_map: Dict[tuple[str, str], List[NormalizedFillRecord]] = {}
            for fr in fills_rows:
                payload = {}
                try:
                    payload = json.loads(fr.fill_json)
                except Exception:
                    payload = {}
                cb = payload.get("cost_breakdown", {}) or {}
                ref_p = payload.get("reference_price")
                slip_bps = None
                if ref_p and float(ref_p) > 0:
                    sign = 1.0 if fr.side.upper() == "BUY" else -1.0
                    slip_bps = round(sign * (fr.fill_price - float(ref_p)) / float(ref_p) * 10000.0, 2)
                ist_f, utc_f = _normalize_ts(fr.fill_timestamp)
                nf = NormalizedFillRecord(
                    fill_id=fr.fill_id,
                    order_id=fr.order_id,
                    symbol=fr.symbol,
                    side=fr.side,
                    quantity=int(fr.quantity),
                    reference_price=float(ref_p) if ref_p else None,
                    fill_price=float(fr.fill_price),
                    slippage_bps=slip_bps,
                    slippage_amount=float(fr.slippage),
                    transaction_cost=float(fr.transaction_cost),
                    brokerage=float(cb.get("brokerage", 0.0)),
                    stt=float(cb.get("stt", 0.0)),
                    exchange_charges=float(cb.get("exchange_charges", 0.0)),
                    sebi_charges=float(cb.get("sebi_charges", 0.0)),
                    stamp_duty=float(cb.get("stamp_duty", 0.0)),
                    gst=float(cb.get("gst", 0.0)),
                    fill_timestamp_ist=ist_f,
                    fill_timestamp_utc=utc_f,
                    market_source="PS02_EOD_OHLCV",
                    provenance=EvidenceSourceType.SIMULATED,
                )
                fills_map.setdefault((fr.backtest_id, fr.order_id), []).append(nf)

            out: List[NormalizedExecutionOrder] = []
            for o in orders:
                meta = {}
                try:
                    meta = json.loads(o.order_json)
                except Exception:
                    meta = {}
                raw_oid = meta.get("order_id") or o.order_id.removeprefix(f"{o.backtest_id}_")
                o_fills = fills_map.get((o.backtest_id, raw_oid), []) or fills_map.get((o.backtest_id, o.order_id), [])
                ist_sub, _ = _normalize_ts(o.submitted_at)
                ref_p = o_fills[0].reference_price if o_fills else None
                tot_tx = round(sum(f.transaction_cost for f in o_fills), 2)
                tot_sl = round(sum(abs(f.slippage_amount or 0.0) for f in o_fills), 2)
                out.append(
                    NormalizedExecutionOrder(
                        order_id=o.order_id,
                        trade_id=o.trade_plan_id,
                        account_id=o.backtest_id,
                        symbol=o.symbol,
                        side=o.side,
                        order_type=o.order_type,
                        requested_quantity=int(o.quantity),
                        filled_quantity=int(o.filled_quantity),
                        remaining_quantity=int(max(0, o.quantity - o.filled_quantity)),
                        average_fill_price=float(o.average_fill_price) if o.average_fill_price else None,
                        reference_price=float(ref_p) if ref_p else None,
                        order_status=o.order_status,
                        strategy_id=meta.get("strategy_id", "UNKNOWN"),
                        submitted_at_ist=ist_sub,
                        first_fill_at_ist=o_fills[0].fill_timestamp_ist if o_fills else None,
                        last_fill_at_ist=o_fills[-1].fill_timestamp_ist if o_fills else None,
                        total_transaction_cost=tot_tx,
                        total_slippage_cost=tot_sl,
                        fills=o_fills,
                        provenance=EvidenceSourceType.SIMULATED,
                        quality_status=ExecutionDataQualityStatus.VALID_WITH_LIMITATIONS,
                        quality_issues=["DAILY_OHLCV_SIMULATION_ONLY"],
                    )
                )
            return out

    def audit_execution_data(
        self,
        account_id_or_name: str = "paper_nifty50_default",
        include_simulated_backtests: bool = True,
        backtest_limit: int = 500,
    ) -> Tuple[List[NormalizedExecutionOrder], ExecutionDataQualityReport, Dict[str, Any]]:
        ps03_orders, ps06_metrics, counters = self.normalize_ps03_account(account_id_or_name)
        bt_orders = self.load_simulated_backtest_orders(limit=backtest_limit) if include_simulated_backtests else []
        all_orders = ps03_orders + bt_orders
        total_fills = sum(len(o.fills) for o in all_orders)

        notes: List[str] = [
            "L1 bid/ask spreads, L2 order-book depth, tick-by-tick prints & true intraday VWAP/TWAP are UNAVAILABLE."
        ]
        if not ps03_orders:
            notes.append(
                f"PS-03 paper account '{account_id_or_name}' has 0 orders (SIGNAL_ONLY mode); simulated PS-02 records analyzed separately under SIMULATED provenance."
            )

        rep = ExecutionDataQualityReport(
            audit_id=f"PS10DQ_{uuid.uuid4().hex[:10].upper()}",
            source_scope=f"ps03={account_id_or_name}+ps02_sim={include_simulated_backtests}",
            total_orders_inspected=len(all_orders),
            total_fills_inspected=total_fills,
            observed_paper_orders_count=len(ps03_orders),
            simulated_backtest_orders_count=len(bt_orders),
            valid_count=sum(1 for o in all_orders if o.quality_status == ExecutionDataQualityStatus.VALID),
            valid_with_limitations_count=sum(1 for o in all_orders if o.quality_status == ExecutionDataQualityStatus.VALID_WITH_LIMITATIONS),
            incomplete_count=sum(1 for o in all_orders if o.quality_status == ExecutionDataQualityStatus.INCOMPLETE),
            invalid_count=sum(1 for o in all_orders if o.quality_status == ExecutionDataQualityStatus.INVALID),
            duplicate_fills_detected=counters["duplicate_fills"],
            quantity_mismatches_detected=counters["qty_mismatch"],
            invalid_transitions_detected=counters["bad_transitions"],
            missing_reference_count=counters["missing_ref"],
            missing_l1_l2_microstructure=True,
            notes=notes,
            created_at_utc=datetime.now(timezone.utc).isoformat(),
        )
        return all_orders, rep, ps06_metrics
