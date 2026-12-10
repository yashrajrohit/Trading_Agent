"""
Read-only batched source loader for PS-06 Trade Journal Engine.
Retrieves authoritative account, order, fill, position, transaction, signal,
risk decision, broker event, PS-04 market observation, and PS-05 snapshot records
without mutating any PS-02, PS-03, PS-04, or PS-05 records.
"""

import json
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from backend.database.connection import get_db_session
from backend.database.models import (
    FinancialEventRecord,
    ForwardMarketObservationRecord,
    PaperBrokerEventRecord,
    PaperExecutionSessionRecord,
    PaperRiskDecisionRecord,
    PaperSignalRecord,
    PortfolioSnapshotRecord,
    Stock,
    StrategySignalRecord,
    TradePlanRecord,
)
from backend.market_feed.schemas.quote_schema import NormalizedQuote
from backend.paper_trading.schemas.account_schema import PaperAccount, PaperTransaction
from backend.paper_trading.schemas.fill_schema import (
    PaperFill,
    PaperPosition,
    PaperSignalRecordSchema,
)
from backend.paper_trading.schemas.order_schema import PaperOrder
from backend.paper_trading.storage.paper_trading_storage import PaperTradingStorage
from backend.utils.helpers import MARKET_TZ


@dataclass
class AccountSourceBundle:
    account: PaperAccount
    orders: List[PaperOrder]
    fills: List[PaperFill]
    positions: List[PaperPosition]
    transactions: List[PaperTransaction]
    signals: List[PaperSignalRecordSchema]
    signal_raw_by_id: Dict[str, Dict[str, Any]]
    risk_decisions_by_id: Dict[str, Dict[str, Any]]
    risk_decisions_by_plan: Dict[str, Dict[str, Any]]
    strategy_signals_by_id: Dict[str, Dict[str, Any]]
    trade_plans_by_id: Dict[str, Dict[str, Any]]
    broker_events: List[Dict[str, Any]]
    sector_map: Dict[str, str]
    execution_mode: str = "SIGNAL_ONLY"
    latest_portfolio_snapshot: Optional[Dict[str, Any]] = None
    ps04_quotes_by_symbol: Dict[str, List[NormalizedQuote]] = field(default_factory=dict)
    ps08_events_by_symbol: Dict[str, List[Dict[str, Any]]] = field(default_factory=dict)


class JournalSourceLoader:
    """Batched read-only loader spanning PS-02, PS-03, PS-04, and PS-05 tables."""

    def __init__(self, paper_storage: Optional[PaperTradingStorage] = None):
        self.storage = paper_storage or PaperTradingStorage()

    def resolve_account_id(self, account_id_or_name: Optional[str] = None) -> str:
        accounts = self.storage.list_accounts()
        if not accounts:
            raise ValueError("No paper accounts exist in PS-03 storage.")
        if account_id_or_name:
            target = account_id_or_name.strip()
            for a in accounts:
                if a.account_id == target or a.account_name == target:
                    return a.account_id
            raise ValueError(f"Paper account not found: '{account_id_or_name}'")
        for a in accounts:
            if a.account_name == "paper_nifty50_default":
                return a.account_id
        return accounts[0].account_id

    def load_account_bundle(self, account_id_or_name: Optional[str] = None) -> AccountSourceBundle:
        account_id = self.resolve_account_id(account_id_or_name)
        account = self.storage.load_account(account_id)
        if account is None:
            raise ValueError(f"Paper account '{account_id}' could not be loaded.")

        orders = self.storage.load_orders(account_id)
        fills = self.storage.load_fills(account_id)
        positions = self.storage.load_positions(account_id)
        transactions = self.storage.load_transactions(account_id)

        signals: List[PaperSignalRecordSchema] = []
        signal_raw_by_id: Dict[str, Dict[str, Any]] = {}
        risk_by_id: Dict[str, Dict[str, Any]] = {}
        risk_by_plan: Dict[str, Dict[str, Any]] = {}
        strat_sig_by_id: Dict[str, Dict[str, Any]] = {}
        trade_plans_by_id: Dict[str, Dict[str, Any]] = {}
        broker_events: List[Dict[str, Any]] = []
        sector_map: Dict[str, str] = {}
        ps04_by_sym: Dict[str, List[NormalizedQuote]] = {}
        exec_mode = "SIGNAL_ONLY"
        latest_snap: Optional[Dict[str, Any]] = None

        symbols = sorted({o.symbol for o in orders} | {f.symbol for f in fills} | {p.symbol for p in positions})

        with get_db_session() as db:
            # 1. PaperSignalRecord
            sig_rows = (
                db.query(PaperSignalRecord)
                .filter(PaperSignalRecord.account_id == account_id)
                .order_by(PaperSignalRecord.id.asc())
                .all()
            )
            sig_ids: set = set()
            plan_ids: set = set()
            for r in sig_rows:
                try:
                    raw = json.loads(r.signal_json) if r.signal_json else {}
                except Exception:
                    raw = {}
                try:
                    signals.append(PaperSignalRecordSchema.model_validate(raw))
                except Exception:
                    pass
                if r.signal_id:
                    signal_raw_by_id[r.signal_id] = raw
                    sig_ids.add(r.signal_id)
                if r.trade_plan_id:
                    plan_ids.add(r.trade_plan_id)

            for o in orders:
                if o.trade_plan_id:
                    plan_ids.add(o.trade_plan_id)

            # 2. PaperRiskDecisionRecord
            rdec_rows = (
                db.query(PaperRiskDecisionRecord)
                .filter(PaperRiskDecisionRecord.account_id == account_id)
                .order_by(PaperRiskDecisionRecord.id.asc())
                .all()
            )
            for r in rdec_rows:
                try:
                    payload = json.loads(r.decision_json) if r.decision_json else {}
                except Exception:
                    payload = {}
                payload.setdefault("risk_decision_id", r.risk_decision_id)
                payload.setdefault("trade_plan_id", r.trade_plan_id)
                payload.setdefault("signal_id", r.signal_id)
                payload.setdefault("decision", r.decision)
                payload.setdefault("approved_quantity", r.approved_quantity)
                payload.setdefault("approved_capital", r.approved_capital)
                risk_by_id[r.risk_decision_id] = payload
                if r.trade_plan_id:
                    risk_by_plan[r.trade_plan_id] = payload

            # 3. Optional PS-02 StrategySignalRecord / TradePlanRecord enrichment
            if sig_ids:
                ss_rows = (
                    db.query(StrategySignalRecord)
                    .filter(StrategySignalRecord.signal_id.in_(sorted(sig_ids)))
                    .all()
                )
                for sr in ss_rows:
                    try:
                        strat_sig_by_id[sr.signal_id] = json.loads(sr.signal_json) if sr.signal_json else {}
                    except Exception:
                        pass
            if plan_ids:
                tp_rows = (
                    db.query(TradePlanRecord)
                    .filter(TradePlanRecord.trade_plan_id.in_(sorted(plan_ids)))
                    .all()
                )
                for tr in tp_rows:
                    try:
                        trade_plans_by_id[tr.trade_plan_id] = json.loads(tr.plan_json) if tr.plan_json else {}
                    except Exception:
                        pass

            # 4. PaperBrokerEventRecord
            ev_rows = (
                db.query(PaperBrokerEventRecord)
                .filter(PaperBrokerEventRecord.account_id == account_id)
                .order_by(PaperBrokerEventRecord.timestamp.asc(), PaperBrokerEventRecord.id.asc())
                .all()
            )
            for er in ev_rows:
                try:
                    det = json.loads(er.details_json) if er.details_json else {}
                except Exception:
                    det = {}
                broker_events.append(
                    {
                        "event_id": er.event_id,
                        "event_type": er.event_type,
                        "order_id": er.order_id,
                        "symbol": er.symbol,
                        "severity": er.severity,
                        "timestamp": er.timestamp,
                        "details": det,
                    }
                )

            # 5. Latest execution mode
            sess_row = (
                db.query(PaperExecutionSessionRecord)
                .filter(PaperExecutionSessionRecord.account_id == account_id)
                .order_by(PaperExecutionSessionRecord.id.desc())
                .first()
            )
            if sess_row and sess_row.execution_mode:
                exec_mode = str(sess_row.execution_mode)

            # 6. Master Stock.sector (never guessed if NULL)
            if symbols:
                st_rows = db.query(Stock).filter(Stock.symbol.in_(symbols)).all()
                for st in st_rows:
                    if st.sector and str(st.sector).strip():
                        sector_map[st.symbol] = str(st.sector).strip()

                # 7. Batched PS-04 market observations per symbol (ordered ascending by event_timestamp for no-look-ahead bisect)
                obs_rows = (
                    db.query(ForwardMarketObservationRecord)
                    .filter(ForwardMarketObservationRecord.symbol.in_(symbols))
                    .order_by(
                        ForwardMarketObservationRecord.event_timestamp.asc(),
                        ForwardMarketObservationRecord.id.asc(),
                    )
                    .limit(max(500, len(symbols) * 50))
                    .all()
                )
                for orow in obs_rows:
                    try:
                        q = NormalizedQuote.model_validate_json(orow.observation_json)
                        ps04_by_sym.setdefault(q.symbol, []).append(q)
                    except Exception:
                        pass

            # 8. Optional latest PS-05 snapshot for portfolio cross-check only
            snap_row = (
                db.query(PortfolioSnapshotRecord)
                .filter(PortfolioSnapshotRecord.account_id == account_id)
                .order_by(PortfolioSnapshotRecord.snapshot_timestamp.desc(), PortfolioSnapshotRecord.id.desc())
                .first()
            )
            if snap_row is not None:
                latest_snap = {
                    "snapshot_id": snap_row.snapshot_id,
                    "snapshot_timestamp": snap_row.snapshot_timestamp,
                    "realized_pnl": snap_row.realized_pnl,
                    "unrealized_pnl": snap_row.unrealized_pnl,
                    "total_equity": snap_row.total_equity,
                }

            # 9. Read-only PS-08 financial events for symbols in orders/signals
            ps08_by_sym: Dict[str, List[Dict[str, Any]]] = {}
            ev_syms = sorted(symbols) if symbols else []
            if ev_syms:
                ev_rows = (
                    db.query(FinancialEventRecord)
                    .filter(FinancialEventRecord.primary_symbol.in_(ev_syms))
                    .order_by(FinancialEventRecord.available_at_utc.desc())
                    .limit(200)
                    .all()
                )
                for ev in ev_rows:
                    ej = json.loads(ev.event_json) if getattr(ev, "event_json", None) else {}
                    ps08_by_sym.setdefault(ev.primary_symbol, []).append(
                        {
                            "event_id": ev.event_id,
                            "symbol": ev.primary_symbol,
                            "event_type": ev.event_type,
                            "sentiment_label": ev.sentiment_label,
                            "sentiment_score": ev.sentiment_score,
                            "importance_level": ev.importance_level,
                            "available_at_utc": ev.available_at_utc,
                            "title": ej.get("headline") or ej.get("title") or ev.event_subtype or ev.event_type,
                        }
                    )

        return AccountSourceBundle(
            account=account,
            orders=orders,
            fills=fills,
            positions=positions,
            transactions=transactions,
            signals=signals,
            signal_raw_by_id=signal_raw_by_id,
            risk_decisions_by_id=risk_by_id,
            risk_decisions_by_plan=risk_by_plan,
            strategy_signals_by_id=strat_sig_by_id,
            trade_plans_by_id=trade_plans_by_id,
            broker_events=broker_events,
            sector_map=sector_map,
            execution_mode=exec_mode,
            latest_portfolio_snapshot=latest_snap,
            ps04_quotes_by_symbol=ps04_by_sym,
            ps08_events_by_symbol=ps08_by_sym,
        )

    @staticmethod
    def find_point_in_time_events(
        events: List[Dict[str, Any]],
        cutoff_iso: Optional[str],
        lookback_days: int = 7,
        max_items: int = 5,
    ) -> List[Dict[str, Any]]:
        """Strictly point-in-time filter returning PS-08 events with available_at_utc <= cutoff."""
        if not events:
            return []
        if not cutoff_iso:
            return []
        try:
            c_dt = datetime.fromisoformat(str(cutoff_iso).replace("Z", "+00:00"))
            if c_dt.tzinfo is None:
                c_dt = MARKET_TZ.localize(c_dt)
            c_utc = c_dt.astimezone(timezone.utc)
        except Exception:
            return []

        low_utc = c_utc - timedelta(days=lookback_days)
        eligible: List[Dict[str, Any]] = []
        for ev in events:
            av_raw = ev.get("available_at_utc")
            if not av_raw:
                continue
            try:
                e_dt = datetime.fromisoformat(str(av_raw).replace("Z", "+00:00"))
                if e_dt.tzinfo is None:
                    e_dt = e_dt.replace(tzinfo=timezone.utc)
                e_utc = e_dt.astimezone(timezone.utc)
            except Exception:
                continue
            if low_utc <= e_utc <= c_utc:
                eligible.append(ev)
        eligible.sort(key=lambda x: str(x.get("available_at_utc") or ""), reverse=True)
        return eligible[:max_items]

    @staticmethod
    def find_latest_ps04_quote_at_or_before(
        quotes: List[NormalizedQuote],
        cutoff_iso: Optional[str],
    ) -> Optional[NormalizedQuote]:
        """Strictly non-look-ahead PS-04 quote lookup: returns latest quote with event_timestamp <= cutoff."""
        if not quotes or not cutoff_iso:
            return None
        try:
            cutoff_dt = datetime.fromisoformat(cutoff_iso)
            if cutoff_dt.tzinfo is None:
                cutoff_dt = MARKET_TZ.localize(cutoff_dt)
            cutoff_dt = cutoff_dt.astimezone(MARKET_TZ)
        except Exception:
            return None

        best: Optional[NormalizedQuote] = None
        for q in quotes:
            try:
                q_dt = datetime.fromisoformat(q.event_timestamp)
                if q_dt.tzinfo is None:
                    q_dt = MARKET_TZ.localize(q_dt)
                q_dt = q_dt.astimezone(MARKET_TZ)
            except Exception:
                continue
            if q_dt <= cutoff_dt:
                best = q
            else:
                break
        return best

