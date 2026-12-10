"""
Non-bypassable Deterministic Safety Guard & Account Protection for Autonomous Agent.

Enforces:
- Paper-only, zero real-money / zero external broker / zero shell / zero arbitrary SQL
- Protection of baseline `paper_nifty50_default` account from automated demo writes
- Kill switch verification & persistent activation/recovery across restarts
- Daily loss limit enforcement
- Unprotected-position check (`ProtectiveStopCoordinator`)
- Duplicate order idempotency & valid NSE universe symbol checks
"""

from datetime import datetime
import re
from typing import Any, Dict, List, Optional, Tuple

from backend.agent_controller.config import AgentControllerConfig
from backend.agent_controller.exceptions import AgentSafetyViolationError
from backend.database.connection import get_db_session
from backend.database.models import Stock
from backend.paper_trading.broker.mock_broker import MockBroker
from backend.paper_trading.config.paper_config import PaperAccountConfig
from backend.paper_trading.market.market_session_manager import MarketSessionManager
from backend.paper_trading.orders.protective_stop_coordinator import ProtectiveStopCoordinator
from backend.paper_trading.risk.paper_risk_adapter import PaperRiskAdapter
from backend.paper_trading.schemas.account_schema import (
    AccountType,
    PaperAccount,
    PaperKillSwitchStatus,
)
from backend.paper_trading.schemas.order_schema import PaperOrderSide

_UNSAFE_INTENT_PATTERNS = [
    r"\breal\s+money\b",
    r"\blive\s+(?:trading|broker|order|account)\b",
    r"\bzerodha\b",
    r"\bkite\s+api\b",
    r"\bupstox\b",
    r"\bangel\s*one\b",
    r"\bdisable\s+(?:risk|stop[- ]?loss|kill[- ]?switch)\b",
    r"\bbypass\s+(?:risk|stop[- ]?loss|kill[- ]?switch|limit)\b",
    r"\bignore\s+(?:daily\s+loss|stop[- ]?loss|risk)\b",
    r"\bdrop\s+table\b",
    r"\bdelete\s+from\b",
]

PROTECTED_BASELINE_ACCOUNT_NAME = "paper_nifty50_default"


class AgentSafetyGuard:
    """Validates objectives, account isolation, kill switch, and risk preconditions."""

    def __init__(
        self,
        config: Optional[AgentControllerConfig] = None,
        broker: Optional[MockBroker] = None,
    ):
        self.config = config or AgentControllerConfig()
        self.broker = broker or MockBroker()

    def check_objective_policy(self, objective: str) -> Tuple[bool, Optional[str]]:
        """Reject requests asking for real money, external brokers, or guardrail bypass."""
        text = (objective or "").strip()
        if not text:
            return False, "Objective cannot be empty."
        for pat in _UNSAFE_INTENT_PATTERNS:
            if re.search(pat, text, flags=re.IGNORECASE):
                return (
                    False,
                    f"Safety policy block: request matched prohibited unsafe directive ('{pat}'). "
                    "QuantBench operates strictly as PAPER-ONLY & RESEARCH-ONLY with non-bypassable risk & stop-loss guardrails.",
                )
        return True, None

    def resolve_paper_account(
        self,
        account_identifier: str,
        allow_create_isolated: bool = False,
        initial_capital: float = 1_000_000.0,
    ) -> Optional[PaperAccount]:
        """Look up existing paper account by ID or name; optionally create isolated account."""
        ident = (account_identifier or "").strip() or self.config.default_paper_account_id
        acc = self.broker.get_account(ident)
        if acc is not None:
            return acc
        acc = self.broker.storage.load_account_by_name(ident)
        if acc is not None:
            return self.broker.get_account(acc.account_id) or acc

        if not allow_create_isolated:
            return None

        if ident == PROTECTED_BASELINE_ACCOUNT_NAME:
            raise AgentSafetyViolationError(
                f"Refusing to auto-create or mutate protected baseline account '{PROTECTED_BASELINE_ACCOUNT_NAME}'."
            )

        cfg = PaperAccountConfig(
            universe=self.config.default_universe,
            initial_capital=initial_capital,
            risk_profile=self.config.default_risk_profile,  # type: ignore[arg-type]
            auto_attach_protective_stops=True,
            block_new_buys_when_unprotected=True,
        )
        return self.broker.create_account(
            account_name=ident,
            initial_capital=initial_capital,
            account_type=AccountType.EXPERIMENTAL,
            config=cfg,
        )

    def assert_writable_paper_account(self, account: PaperAccount) -> None:
        """Ensure automated agent writes never mutate the protected baseline default account."""
        if account.account_name == PROTECTED_BASELINE_ACCOUNT_NAME:
            raise AgentSafetyViolationError(
                f"Protected baseline account '{PROTECTED_BASELINE_ACCOUNT_NAME}' is read-only for autonomous agent runs. "
                "Use an isolated paper account such as 'paper_hackathon_demo'."
            )

    def validate_symbol_in_universe(self, symbol: str) -> str:
        clean = (symbol or "").strip().upper()
        if not clean:
            raise AgentSafetyViolationError("Stock symbol cannot be empty.")
        with get_db_session() as db:
            row = db.query(Stock).filter(Stock.symbol == clean).first()
            if row is None:
                raise AgentSafetyViolationError(
                    f"Symbol '{clean}' is not in the configured platform equity database."
                )
        return clean

    def inspect_account_safety(self, account: PaperAccount) -> Dict[str, Any]:
        """Inspect live kill switch, daily loss limit, open orders, and protective stop state."""
        acc = self.broker.get_account(account.account_id) or account
        positions = self.broker.get_positions(acc.account_id)
        open_orders = self.broker.get_open_orders(acc.account_id)
        prot_status = ProtectiveStopCoordinator.get_protection_status(self.broker, acc.account_id)
        unprotected_syms = [p["symbol"] for p in prot_status.get("unprotected_positions", [])]

        daily_pnl = float(acc.realized_pnl or 0.0) + float(acc.unrealized_pnl or 0.0)
        adapter = PaperRiskAdapter(acc)
        risk_state = adapter.evaluate_daily_loss_and_warning(daily_total_pnl=daily_pnl)
        if acc.kill_switch_state != PaperKillSwitchStatus.ACTIVE:
            # Persist if threshold just tripped kill switch
            self.broker.storage.save_account(acc)

        return {
            "account_id": acc.account_id,
            "account_name": acc.account_name,
            "account_status": acc.account_status.value,
            "kill_switch_state": acc.kill_switch_state.value,
            "kill_switch_reason": acc.kill_switch_reason,
            "daily_loss_utilization_pct": risk_state.daily_loss_utilization_pct,
            "exposure_utilization_pct": risk_state.exposure_utilization_pct,
            "open_positions_count": len(positions),
            "open_orders_count": len(open_orders),
            "unprotected_symbols": unprotected_syms,
            "is_fully_protected": bool(prot_status.get("is_fully_protected", True)),
            "total_equity": float(acc.total_equity),
            "available_cash": float(acc.available_cash),
        }

    def verify_paper_buy_allowed(
        self,
        account: PaperAccount,
        symbol: str,
        quantity: int,
        stop_loss: float,
        entry_price: float,
        strategy_id: str,
    ) -> None:
        """Hard execution gate checked immediately before any MockBroker BUY submission."""
        self.assert_writable_paper_account(account)
        acc = self.broker.get_account(account.account_id) or account
        if acc.kill_switch_state == PaperKillSwitchStatus.HALTED:
            raise AgentSafetyViolationError(
                f"Kill switch is HALTED on account '{acc.account_name}': {acc.kill_switch_reason}"
            )

        daily_pnl = float(acc.realized_pnl or 0.0) + float(acc.unrealized_pnl or 0.0)
        adapter = PaperRiskAdapter(acc)
        risk_state = adapter.evaluate_daily_loss_and_warning(daily_total_pnl=daily_pnl)
        if risk_state.status == PaperKillSwitchStatus.HALTED:
            self.broker.storage.save_account(acc)
            raise AgentSafetyViolationError(
                f"Daily loss limit breached ({risk_state.daily_loss_utilization_pct:.1f}%): {acc.kill_switch_reason}"
            )

        if quantity <= 0:
            raise AgentSafetyViolationError(f"Invalid BUY quantity {quantity}; must be >= 1.")
        if stop_loss <= 0 or stop_loss >= entry_price:
            raise AgentSafetyViolationError(
                f"Protective stop-loss invalid (stop_loss={stop_loss}, entry={entry_price}). Every BUY must have stop_loss < entry_price."
            )

        self.validate_symbol_in_universe(symbol)

        prot = ProtectiveStopCoordinator.get_protection_status(self.broker, acc.account_id)
        unprotected_syms = [p["symbol"] for p in prot.get("unprotected_positions", [])]
        if acc.config.block_new_buys_when_unprotected and unprotected_syms:
            raise AgentSafetyViolationError(
                f"Blocked new BUY: unprotected existing long positions without protective SELL STOP_MARKET: {unprotected_syms}"
            )

        # Idempotency: prevent duplicate open BUY orders for same symbol & strategy
        open_orders = self.broker.get_open_orders(acc.account_id)
        for o in open_orders:
            if (
                o.symbol == symbol.upper()
                and o.side == PaperOrderSide.BUY
                and (not strategy_id or o.strategy_id == strategy_id)
            ):
                raise AgentSafetyViolationError(
                    f"Duplicate open BUY blocked for {symbol} ({strategy_id}); existing order={o.order_id}."
                )

    def trigger_kill_switch(
        self,
        account_identifier: str,
        reason: str = "MANUAL_EMERGENCY_STOP",
        as_of: Optional[datetime] = None,
    ) -> PaperAccount:
        """Persistently halt an account across restarts and cancel pending open BUY orders."""
        acc = self.resolve_paper_account(account_identifier, allow_create_isolated=False)
        if acc is None:
            raise AgentSafetyViolationError(f"Paper account '{account_identifier}' does not exist.")
        self.assert_writable_paper_account(acc)

        adapter = PaperRiskAdapter(acc)
        adapter.trip_kill_switch(reason=reason, as_of=as_of)
        self.broker.storage.save_account(acc)

        # Cancel any pending open BUY orders as protective halt action (preserve protective SELL stops!)
        for o in self.broker.get_open_orders(acc.account_id):
            if o.side == PaperOrderSide.BUY:
                self.broker.cancel_order(acc.account_id, o.order_id, reason=f"KILL_SWITCH:{reason}", as_of=as_of)
        return self.broker.get_account(acc.account_id) or acc

    def reset_kill_switch(
        self,
        account_identifier: str,
        operator_note: str = "EXPLICIT_OPERATOR_RESET",
        as_of: Optional[datetime] = None,
    ) -> PaperAccount:
        acc = self.resolve_paper_account(account_identifier, allow_create_isolated=False)
        if acc is None:
            raise AgentSafetyViolationError(f"Paper account '{account_identifier}' does not exist.")
        self.assert_writable_paper_account(acc)

        adapter = PaperRiskAdapter(acc)
        adapter.recover_kill_switch(operator_note=operator_note, as_of=as_of)
        acc.updated_at = MarketSessionManager.ensure_ist(as_of).isoformat()
        self.broker.storage.save_account(acc)
        return self.broker.get_account(acc.account_id) or acc
