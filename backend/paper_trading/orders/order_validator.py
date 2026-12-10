"""
Deterministic Pre-Broker Order Validator for PS-03 OMS.
Validates symbol, side, type, quantity, tick size, precision, trigger/limit invariants,
account status, available buying power / sellable holdings, market session eligibility,
quote freshness, and duplicate client_order_id protection.
"""

from datetime import datetime
from typing import Optional, Set

from backend.paper_trading.config.paper_config import PaperAccountConfig
from backend.paper_trading.market.market_session_manager import MarketSessionManager
from backend.paper_trading.schemas.account_schema import PaperAccount, AccountStatus
from backend.paper_trading.schemas.fill_schema import MarketQuote, PaperPosition
from backend.paper_trading.schemas.order_schema import (
    PaperOrder,
    PaperOrderType,
    PaperOrderSide,
    PaperTimeInForce,
    OrderValidationResult,
)


class OrderValidator:
    """Validates PaperOrders before broker acceptance."""

    @staticmethod
    def validate_tick_and_precision(
        price: Optional[float],
        tick_size: float,
        decimals: int = 2,
    ) -> tuple[bool, Optional[float], Optional[str]]:
        if price is None:
            return True, None, None
        if price <= 0:
            return False, None, f"Price ({price}) must be positive."

        rounded = round(price, decimals)
        if abs(rounded - price) > 1e-6:
            return False, None, f"Price {price} exceeds max decimal precision ({decimals})."

        if tick_size > 0:
            steps = price / tick_size
            if abs(steps - round(steps)) > 1e-4:
                return False, None, f"Price {price} is not aligned to NSE tick size {tick_size}."

        return True, rounded, None

    @classmethod
    def validate_new_order(
        cls,
        order: PaperOrder,
        account: PaperAccount,
        quote: Optional[MarketQuote],
        existing_client_order_ids: Set[str],
        position: Optional[PaperPosition] = None,
        valid_symbols: Optional[Set[str]] = None,
        session_manager: Optional[MarketSessionManager] = None,
        as_of: Optional[datetime] = None,
    ) -> OrderValidationResult:
        errors = []
        warnings = []
        cfg: PaperAccountConfig = account.config
        exec_cfg = cfg.execution_config
        sess_mgr = session_manager or MarketSessionManager()

        # 1. Duplicate client_order_id check
        if order.client_order_id in existing_client_order_ids:
            errors.append(f"DUPLICATE_CLIENT_ORDER_ID: '{order.client_order_id}' already exists for account {account.account_id}.")

        # 2. Account eligibility
        if account.account_status != AccountStatus.ACTIVE:
            errors.append(f"ACCOUNT_NOT_ACTIVE: Account '{account.account_id}' status is {account.account_status.value}.")

        # 3. Symbol & Exchange validation
        if not order.symbol or not order.symbol.strip():
            errors.append("INVALID_SYMBOL: Symbol must be non-empty.")
        elif valid_symbols is not None and order.symbol not in valid_symbols:
            errors.append(f"UNKNOWN_SYMBOL: '{order.symbol}' is not in configured universe ({cfg.universe}).")

        if order.quantity <= 0:
            errors.append(f"INVALID_QUANTITY: Quantity ({order.quantity}) must be > 0.")

        # 4. Time-In-Force validation
        if order.time_in_force == PaperTimeInForce.GTC and not exec_cfg.allow_gtc_orders:
            errors.append("UNSUPPORTED_TIF: GTC orders are disabled by account execution config.")

        # 5. Market session eligibility (new execution orders blocked outside regular session if configured)
        if cfg.feed_config.require_live_session_for_regular_orders:
            if not sess_mgr.is_regular_session_open(as_of):
                phase = sess_mgr.get_session_phase(as_of).value
                errors.append(f"MARKET_SESSION_CLOSED: Regular execution orders rejected during phase '{phase}'.")

        # 6. Market data availability & freshness check
        if quote is None:
            errors.append(f"NO_MARKET_DATA: No quote available for {order.symbol}.")
        elif quote.is_stale or quote.data_quality in {"STALE", "INVALID"}:
            errors.append(
                f"STALE_OR_INVALID_DATA: Quote for {order.symbol} has quality={quote.data_quality} (is_stale={quote.is_stale})."
            )

        # 7. Order Type & Price / Tick Size Validation
        norm_limit: Optional[float] = None
        norm_trig: Optional[float] = None

        if order.order_type == PaperOrderType.MARKET:
            if order.limit_price is not None or order.trigger_price is not None:
                warnings.append("MARKET order ignores limit_price/trigger_price fields.")
        elif order.order_type == PaperOrderType.LIMIT:
            if order.limit_price is None:
                errors.append("MISSING_LIMIT_PRICE: LIMIT order requires limit_price.")
            else:
                ok, norm_limit, err = cls.validate_tick_and_precision(
                    order.limit_price, exec_cfg.default_tick_size, exec_cfg.price_precision_decimals
                )
                if not ok and err:
                    errors.append(f"INVALID_LIMIT_PRICE: {err}")
        elif order.order_type == PaperOrderType.STOP_MARKET:
            if order.trigger_price is None:
                errors.append("MISSING_TRIGGER_PRICE: STOP_MARKET order requires trigger_price.")
            else:
                ok, norm_trig, err = cls.validate_tick_and_precision(
                    order.trigger_price, exec_cfg.default_tick_size, exec_cfg.price_precision_decimals
                )
                if not ok and err:
                    errors.append(f"INVALID_TRIGGER_PRICE: {err}")
        elif order.order_type == PaperOrderType.STOP_LIMIT:
            if order.trigger_price is None or order.limit_price is None:
                errors.append("MISSING_STOP_LIMIT_PRICES: STOP_LIMIT order requires both trigger_price and limit_price.")
            else:
                ok_t, norm_trig, err_t = cls.validate_tick_and_precision(
                    order.trigger_price, exec_cfg.default_tick_size, exec_cfg.price_precision_decimals
                )
                ok_l, norm_limit, err_l = cls.validate_tick_and_precision(
                    order.limit_price, exec_cfg.default_tick_size, exec_cfg.price_precision_decimals
                )
                if not ok_t and err_t:
                    errors.append(f"INVALID_TRIGGER_PRICE: {err_t}")
                if not ok_l and err_l:
                    errors.append(f"INVALID_LIMIT_PRICE: {err_l}")
                # Logical direction validation for STOP_LIMIT
                if order.side == PaperOrderSide.SELL and order.limit_price > order.trigger_price:
                    errors.append(
                        f"INVALID_STOP_LIMIT_RELATION: SELL STOP_LIMIT limit_price ({order.limit_price}) cannot exceed trigger_price ({order.trigger_price})."
                    )
                elif order.side == PaperOrderSide.BUY and order.limit_price < order.trigger_price:
                    errors.append(
                        f"INVALID_STOP_LIMIT_RELATION: BUY STOP_LIMIT limit_price ({order.limit_price}) cannot be below trigger_price ({order.trigger_price})."
                    )

        # 8. Funds / Sellable Quantity Check (long-only NSE delivery cash equity)
        if order.side == PaperOrderSide.BUY:
            est_px = order.limit_price or (quote.last_price if quote else 0.0)
            if est_px > 0:
                est_req = round(order.quantity * est_px * (1.0 + cfg.buy_reservation_buffer_pct / 100.0), 2)
                if est_req > account.available_cash + 1e-6:
                    errors.append(
                        f"INSUFFICIENT_FUNDS: Estimated order requirement ₹{est_req:,.2f} exceeds available_cash ₹{account.available_cash:,.2f}."
                    )
        else:  # SELL - strict long-only unreserved quantity enforcement
            held_unreserved = position.unreserved_quantity if position else 0
            if order.quantity > held_unreserved:
                errors.append(
                    f"INSUFFICIENT_HOLDINGS: SELL quantity {order.quantity} exceeds unreserved position quantity {held_unreserved} (short selling disabled)."
                )

        # 9. Expiry sanity
        if order.expiry_at and order.submitted_at and order.expiry_at <= order.submitted_at:
            errors.append("INVALID_EXPIRY: Order expiry_at must be strictly later than submitted_at.")

        return OrderValidationResult(
            is_valid=(len(errors) == 0),
            errors=errors,
            warnings=warnings,
            normalized_limit_price=norm_limit,
            normalized_trigger_price=norm_trig,
        )

