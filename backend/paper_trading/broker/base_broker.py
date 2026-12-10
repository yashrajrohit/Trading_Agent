"""
Abstract Simulated/Pluggable Broker Interface for PS-03.
Allows replacing MockBroker with another adapter in the future without altering
StrategyService, RiskService, or TradingOrchestrator.
"""

from abc import ABC, abstractmethod
from datetime import datetime
from typing import Dict, List, Optional

from backend.paper_trading.config.paper_config import PaperAccountConfig
from backend.paper_trading.schemas.account_schema import AccountType, PaperAccount
from backend.paper_trading.schemas.fill_schema import (
    BrokerResponse,
    MarketQuote,
    PaperFill,
    PaperPosition,
    ReconciliationReport,
)
from backend.paper_trading.schemas.order_schema import (
    OrderModificationRequest,
    PaperOrder,
)


class BaseBroker(ABC):
    """Unified broker boundary for PS-03 Paper Trading Engine."""

    @abstractmethod
    def create_account(
        self,
        account_name: str,
        initial_capital: float = 1_000_000.0,
        account_type: AccountType = AccountType.DEFAULT,
        config: Optional[PaperAccountConfig] = None,
    ) -> PaperAccount:
        pass

    @abstractmethod
    def get_account(self, account_id: str) -> Optional[PaperAccount]:
        pass

    @abstractmethod
    def get_balance(self, account_id: str) -> Dict[str, float]:
        pass

    @abstractmethod
    def get_positions(self, account_id: str) -> List[PaperPosition]:
        pass

    @abstractmethod
    def get_open_orders(self, account_id: str) -> List[PaperOrder]:
        pass

    @abstractmethod
    def submit_order(
        self,
        order: PaperOrder,
        as_of: Optional[datetime] = None,
    ) -> BrokerResponse:
        pass

    @abstractmethod
    def modify_order(
        self,
        account_id: str,
        order_id: str,
        modification: OrderModificationRequest,
        as_of: Optional[datetime] = None,
    ) -> BrokerResponse:
        pass

    @abstractmethod
    def cancel_order(
        self,
        account_id: str,
        order_id: str,
        reason: str = "CANCELLED_BY_USER",
        as_of: Optional[datetime] = None,
    ) -> BrokerResponse:
        pass

    @abstractmethod
    def get_order_status(self, account_id: str, order_id: str) -> Optional[PaperOrder]:
        pass

    @abstractmethod
    def get_order_history(self, account_id: str) -> List[PaperOrder]:
        pass

    @abstractmethod
    def get_trade_history(self, account_id: str) -> List[PaperFill]:
        pass

    @abstractmethod
    def process_market_update(
        self,
        account_id: str,
        quotes: Dict[str, MarketQuote],
        as_of: Optional[datetime] = None,
        market_regime: str = "UNKNOWN",
    ) -> BrokerResponse:
        pass

    @abstractmethod
    def reconcile_account(self, account_id: str, as_of: Optional[datetime] = None) -> ReconciliationReport:
        pass

