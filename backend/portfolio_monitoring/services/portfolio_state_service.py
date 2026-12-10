"""
Read-only PS-03 Paper Account, Positions, Orders, Fills, and Master Metadata observer.
PS-03 remains the sole accounting authority; this module NEVER modifies PS-03 records.
"""

from dataclasses import dataclass
from typing import Dict, List, Optional

from backend.database.connection import get_db_session
from backend.database.models import PaperExecutionSessionRecord, PaperSignalRecord, Stock
from backend.paper_trading.schemas.account_schema import PaperAccount, PaperTransaction
from backend.paper_trading.schemas.fill_schema import PaperFill, PaperPosition
from backend.paper_trading.schemas.order_schema import ACTIVE_OPEN_ORDER_STATUSES, PaperOrder, PaperOrderSide
from backend.paper_trading.storage.paper_trading_storage import PaperTradingStorage
from backend.portfolio_monitoring.schemas import PortfolioStateView
from backend.utils.helpers import get_current_ist_time
from backend.utils.logger import get_logger

logger = get_logger("portfolio_state_service")


@dataclass
class ObservedAccountBundle:
    """Complete immutable snapshot of PS-03 storage state for a single paper account."""

    state: PortfolioStateView
    account: PaperAccount
    positions: List[PaperPosition]
    open_orders: List[PaperOrder]
    all_orders: List[PaperOrder]
    fills: List[PaperFill]
    transactions: List[PaperTransaction]
    reserved_cash_by_order: Dict[str, float]
    sector_map: Dict[str, str]
    stop_target_map: Dict[str, Dict[str, Optional[float]]]


class PortfolioStateService:
    """Read-only observer reading authoritative accounting state from PS-03 storage."""

    def __init__(self, storage: Optional[PaperTradingStorage] = None):
        self.storage = storage or PaperTradingStorage()

    def resolve_account_id(self, account_id_or_name: Optional[str] = None) -> str:
        """Resolve account_id from ID, name (`paper_nifty50_default`), or default account."""
        accounts = self.storage.list_accounts()
        if not accounts:
            raise ValueError("No paper accounts exist in PS-03 storage.")

        if account_id_or_name:
            target = account_id_or_name.strip()
            for acc in accounts:
                if acc.account_id == target or acc.account_name == target:
                    return acc.account_id
            raise ValueError(f"Paper account not found: '{account_id_or_name}'")

        for acc in accounts:
            if acc.account_name == "paper_nifty50_default":
                return acc.account_id
        return accounts[0].account_id

    @staticmethod
    def _load_sector_map(symbols: List[str]) -> Dict[str, str]:
        """Batch-load Stock.sector metadata from master table without inventing fallbacks."""
        if not symbols:
            return {}
        unique_syms = sorted(set(symbols))
        result: Dict[str, str] = {}
        try:
            with get_db_session() as db:
                rows = db.query(Stock).filter(Stock.symbol.in_(unique_syms)).all()
                for r in rows:
                    if r.sector and str(r.sector).strip():
                        result[r.symbol] = str(r.sector).strip()
        except Exception as exc:
            logger.warning(f"Failed batched sector lookup (defaulting missing to UNKNOWN): {exc}")
        return result

    @staticmethod
    def _load_latest_stop_target_map(account_id: str, symbols: List[str]) -> Dict[str, Dict[str, Optional[float]]]:
        """Batch-load most recent persisted stop_loss / target_price metadata if available."""
        if not symbols:
            return {}
        result: Dict[str, Dict[str, Optional[float]]] = {}
        try:
            with get_db_session() as db:
                rows = (
                    db.query(PaperSignalRecord)
                    .filter(
                        PaperSignalRecord.account_id == account_id,
                        PaperSignalRecord.symbol.in_(sorted(set(symbols))),
                    )
                    .order_by(PaperSignalRecord.id.desc())
                    .limit(500)
                    .all()
                )
                import json

                for r in rows:
                    if r.symbol in result:
                        continue
                    try:
                        payload = json.loads(r.signal_json) if r.signal_json else {}
                    except Exception:
                        payload = {}
                    sl = payload.get("stop_loss")
                    tp = payload.get("target_price")
                    if sl is not None or tp is not None:
                        result[r.symbol] = {
                            "stop_loss": float(sl) if sl is not None else None,
                            "target_price": float(tp) if tp is not None else None,
                        }
        except Exception as exc:
            logger.debug(f"No stop/target metadata loaded: {exc}")
        return result

    @staticmethod
    def _load_execution_mode(account_id: str) -> str:
        try:
            with get_db_session() as db:
                sess = (
                    db.query(PaperExecutionSessionRecord)
                    .filter(PaperExecutionSessionRecord.account_id == account_id)
                    .order_by(PaperExecutionSessionRecord.id.desc())
                    .first()
                )
                if sess is not None and sess.execution_mode:
                    return str(sess.execution_mode)
        except Exception as exc:
            logger.debug(f"Could not load latest session execution_mode (defaulting to SIGNAL_ONLY): {exc}")
        return "SIGNAL_ONLY"

    def observe_account(self, account_id_or_name: Optional[str] = None, observed_at: Optional[str] = None) -> ObservedAccountBundle:
        """Load complete read-only PS-03 account state without triggering mutations."""
        account_id = self.resolve_account_id(account_id_or_name)
        account = self.storage.load_account(account_id)
        if account is None:
            raise ValueError(f"Paper account '{account_id}' could not be loaded.")

        all_positions = self.storage.load_positions(account_id)
        positions = [p for p in all_positions if int(p.net_quantity) != 0]
        all_orders = self.storage.load_orders(account_id)
        open_orders = [o for o in all_orders if o.order_status in ACTIVE_OPEN_ORDER_STATUSES]
        fills = self.storage.load_fills(account_id)
        transactions = self.storage.load_transactions(account_id)

        buy_open = sum(1 for o in open_orders if (o.side.value if hasattr(o.side, "value") else str(o.side)) == PaperOrderSide.BUY.value)
        sell_open = sum(1 for o in open_orders if (o.side.value if hasattr(o.side, "value") else str(o.side)) == PaperOrderSide.SELL.value)

        res_info = self.storage.compute_active_reservations_from_orders(account_id, all_orders, account.config)
        reserved_cash_by_order: Dict[str, float] = dict(res_info.get("reserved_cash", {}))

        symbols = [p.symbol for p in positions]
        sector_map = self._load_sector_map(symbols)
        stop_target_map = self._load_latest_stop_target_map(account_id, symbols)
        now_iso = observed_at or get_current_ist_time().isoformat()

        view = PortfolioStateView(
            account_id=account.account_id,
            account_name=account.account_name,
            account_type=account.account_type.value if hasattr(account.account_type, "value") else str(account.account_type),
            account_status=account.account_status.value if hasattr(account.account_status, "value") else str(account.account_status),
            execution_mode=self._load_execution_mode(account.account_id),
            initial_capital=float(account.initial_capital),
            current_cash=float(account.current_cash),
            available_cash=float(account.available_cash),
            reserved_cash=float(account.reserved_cash),
            deployed_capital=float(account.deployed_capital),
            ps03_realized_pnl=float(account.realized_pnl),
            ps03_unrealized_pnl=float(account.unrealized_pnl),
            ps03_total_equity=float(account.total_equity),
            buying_power=float(account.buying_power),
            kill_switch_state=account.kill_switch_state.value if hasattr(account.kill_switch_state, "value") else str(account.kill_switch_state),
            kill_switch_reason=account.kill_switch_reason,
            open_positions_count=len(positions),
            open_orders_count=len(open_orders),
            open_buy_orders_count=buy_open,
            open_sell_orders_count=sell_open,
            reserved_sell_quantity_total=sum(int(p.reserved_sell_quantity or 0) for p in positions),
            total_fills_count=len(fills),
            total_transactions_count=len(transactions),
            observed_at=now_iso,
        )

        return ObservedAccountBundle(
            state=view,
            account=account,
            positions=positions,
            open_orders=open_orders,
            all_orders=all_orders,
            fills=fills,
            transactions=transactions,
            reserved_cash_by_order=reserved_cash_by_order,
            sector_map=sector_map,
            stop_target_map=stop_target_map,
        )
