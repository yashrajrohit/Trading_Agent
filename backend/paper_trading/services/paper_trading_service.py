"""
Public Service Facade for PS-03 MockBroker & Paper Trading Engine.
Provides PaperAccountService and PaperTradingService for CLI, automation scripts,
and future dashboard APIs without coupling to UI frameworks.
"""

from datetime import datetime
from typing import Dict, Any, List, Optional, Literal

from backend.paper_trading.analytics.paper_analytics import PaperAnalytics
from backend.paper_trading.broker.mock_broker import MockBroker
from backend.paper_trading.config.paper_config import PaperAccountConfig, PaperExecutionMode
from backend.paper_trading.monitoring.paper_monitor import PaperHealthMonitor
from backend.paper_trading.orchestration.paper_trading_engine import PaperTradingEngine
from backend.paper_trading.reporting.paper_report_generator import PaperReportGenerator
from backend.paper_trading.schemas.account_schema import AccountStatus, AccountType, PaperAccount
from backend.paper_trading.schemas.fill_schema import BrokerResponse, MarketQuote, PaperFill, PaperPosition, ReconciliationReport
from backend.paper_trading.schemas.order_schema import (
    OrderModificationRequest,
    PaperOrder,
    PaperOrderSide,
    PaperOrderType,
    PaperTimeInForce,
)
from backend.paper_trading.risk.paper_risk_adapter import PaperRiskAdapter
from backend.risk.risk_config import RiskConfig


class PaperAccountService:
    """Account CRUD, lifecycle state transitions, balance/position inspection & recovery."""

    def __init__(self, broker: Optional[MockBroker] = None):
        self.broker = broker or MockBroker()

    def create_account(
        self,
        name: str,
        initial_capital: float = 1_000_000.0,
        account_type: AccountType = AccountType.DEFAULT,
        risk_profile: Literal["CONSERVATIVE", "BALANCED", "AGGRESSIVE"] = "BALANCED",
        universe: Literal["NIFTY_50", "NIFTY_100"] = "NIFTY_50",
        require_live_session: bool = True,
    ) -> PaperAccount:
        r_cfg = RiskConfig.from_profile(risk_profile, starting_paper_capital=float(initial_capital))
        cfg = PaperAccountConfig(
            universe=universe,
            initial_capital=float(initial_capital),
            risk_profile=risk_profile,
            risk_config=r_cfg,
        )
        cfg.feed_config.require_live_session_for_regular_orders = require_live_session
        return self.broker.create_account(
            account_name=name,
            initial_capital=float(initial_capital),
            account_type=account_type,
            config=cfg,
        )

    def resolve_account(self, account_id_or_name: str) -> Optional[PaperAccount]:
        acc = self.broker.get_account(account_id_or_name)
        if acc:
            return acc
        by_name = self.broker.storage.load_account_by_name(account_id_or_name)
        if by_name:
            return self.broker.get_account(by_name.account_id)
        return None

    def list_accounts(self) -> List[PaperAccount]:
        return self.broker.storage.list_accounts()

    def set_status(self, account_id: str, status: AccountStatus) -> PaperAccount:
        return self.broker.set_account_status(account_id, status)

    def recover_kill_switch(self, account_id: str, reason: str = "EXPLICIT_OPERATOR_RESET") -> PaperAccount:
        acc = self.broker.get_account(account_id)
        if not acc:
            raise KeyError(f"Paper account '{account_id}' not found.")
        PaperRiskAdapter(acc).recover_kill_switch(operator_note=reason)
        self.broker.storage.save_account(acc)
        return acc


class PaperTradingService:
    """High-level orchestration, execution, monitoring, reconciliation & reporting service."""

    def __init__(
        self,
        broker: Optional[MockBroker] = None,
        engine: Optional[PaperTradingEngine] = None,
    ):
        self.broker = broker or MockBroker()
        self.engine = engine or PaperTradingEngine(broker=self.broker)
        self.accounts = PaperAccountService(broker=self.broker)
        self.monitor = PaperHealthMonitor(broker=self.broker)

    def start_trading(
        self,
        account_id: str,
        mode: PaperExecutionMode = PaperExecutionMode.SIGNAL_ONLY,
        confirm_automated: bool = False,
        refresh_feed: bool = True,
        as_of: Optional[datetime] = None,
    ) -> Dict[str, Any]:
        return self.engine.start_session(
            account_id=account_id,
            mode=mode,
            confirm_automated=confirm_automated,
            refresh_feed=refresh_feed,
            as_of=as_of,
        )

    def pause_trading(self, account_id: str) -> Dict[str, Any]:
        return self.engine.pause_session(account_id)

    def resume_trading(self, account_id: str) -> Dict[str, Any]:
        return self.engine.resume_session(account_id)

    def stop_trading(self, account_id: str) -> Dict[str, Any]:
        return self.engine.stop_session(account_id)

    def run_cycle(
        self,
        account_id: str,
        trading_date: Optional[str] = None,
        watchlist_id: Optional[str] = None,
        mode: Optional[PaperExecutionMode] = None,
        confirm_automated: bool = False,
        as_of: Optional[datetime] = None,
    ) -> Dict[str, Any]:
        return self.engine.run_strategy_cycle(
            account_id=account_id,
            trading_date=trading_date,
            watchlist_id=watchlist_id,
            mode=mode,
            confirm_automated=confirm_automated,
            as_of=as_of,
        )

    def submit_manual_order(
        self,
        account_id: str,
        symbol: str,
        side: PaperOrderSide,
        quantity: int,
        order_type: PaperOrderType = PaperOrderType.MARKET,
        limit_price: Optional[float] = None,
        trigger_price: Optional[float] = None,
        time_in_force: PaperTimeInForce = PaperTimeInForce.DAY,
        stop_loss: Optional[float] = None,
        target_price: Optional[float] = None,
        client_order_id: Optional[str] = None,
        as_of: Optional[datetime] = None,
    ) -> BrokerResponse:
        return self.engine.submit_manual_order(
            account_id=account_id,
            symbol=symbol,
            side=side,
            quantity=quantity,
            order_type=order_type,
            limit_price=limit_price,
            trigger_price=trigger_price,
            time_in_force=time_in_force,
            stop_loss=stop_loss,
            target_price=target_price,
            client_order_id=client_order_id,
            as_of=as_of,
        )

    def modify_order(
        self, account_id: str, order_id: str, modification: OrderModificationRequest
    ) -> BrokerResponse:
        return self.broker.modify_order(account_id, order_id, modification)

    def cancel_order(self, account_id: str, order_id: str, reason: str = "CANCELLED_BY_USER") -> BrokerResponse:
        return self.broker.cancel_order(account_id, order_id, reason=reason)

    def process_quotes(
        self, account_id: str, quotes: Dict[str, MarketQuote], as_of: Optional[datetime] = None
    ) -> BrokerResponse:
        return self.engine.process_market_tick(account_id, quotes, as_of=as_of)

    def reconcile(self, account_id: str) -> ReconciliationReport:
        return self.broker.reconcile_account(account_id)

    def get_performance_summary(self, account_id: str, session_date: Optional[str] = None) -> Dict[str, Any]:
        acc = self.broker.get_account(account_id)
        if not acc:
            raise KeyError(f"Paper account '{account_id}' not found.")
        return PaperAnalytics.build_comprehensive_summary(
            account=acc,
            orders=self.broker.get_order_history(account_id),
            fills=self.broker.get_trade_history(account_id),
            positions=self.broker.get_positions(account_id),
            snapshots=self.broker.storage.load_snapshots(account_id),
            signals=self.broker.storage.load_signals(account_id, limit=500),
            session_date=session_date,
        )

    def generate_daily_report(
        self,
        account_id: str,
        output_format: str = "markdown",
        save_artifact: bool = True,
        session_date: Optional[str] = None,
    ) -> str:
        summary = self.get_performance_summary(account_id, session_date=session_date)
        positions = self.broker.get_positions(account_id)
        open_orders = self.broker.get_open_orders(account_id)
        fills = self.broker.get_trade_history(account_id)

        if output_format == "json":
            content = PaperReportGenerator.to_json(summary)
            ext = "json"
        elif output_format == "csv":
            content = PaperReportGenerator.fills_to_csv(fills)
            ext = "csv"
        else:
            content = PaperReportGenerator.daily_summary_to_markdown(summary, positions, open_orders)
            ext = "md"

        if save_artifact:
            s_tag = summary["session_date"].replace("-", "")
            self.broker.storage.export_text_artifact(f"daily_report_{account_id}_{s_tag}.{ext}", content)
        return content

