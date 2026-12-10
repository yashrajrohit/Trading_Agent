"""
Base Strategy Interface for PS-02 Strategy Engine.
All independent strategy plugins inherit from BaseStrategy and register with StrategyRegistry.
"""

from abc import ABC, abstractmethod
from typing import List, Dict, Any, Optional, Tuple
import pandas as pd

from backend.utils.helpers import clean_numeric, get_current_ist_time
from backend.watchlist.schemas.watchlist_schema import (
    WatchlistCandidate,
    DataQualityStatus,
    MarketRegimeType,
    SetupType,
)
from backend.strategy.strategy_config import StrategyConfig
from backend.strategy.schemas.signal_schema import StrategySignal, SignalType, TradeDirection
from backend.strategy.schemas.strategy_schema import MarketContext


class BaseStrategy(ABC):
    """Abstract base class for independent quantitative strategy plugins."""

    strategy_id: str = "base"
    strategy_name: str = "Base Strategy"
    version: str = "1.0.0"
    supported_regimes: List[MarketRegimeType] = []
    required_indicators: List[str] = []
    min_history_sessions: int = 50
    supported_setups: List[SetupType] = []
    holding_period_estimate: str = "5-15 trading sessions"

    def get_min_history(self, config: StrategyConfig) -> int:
        return self.min_history_sessions

    def check_prerequisites(
        self,
        candidate: WatchlistCandidate,
        market_context: MarketContext,
        config: StrategyConfig,
    ) -> Tuple[bool, List[str]]:
        """
        Verify common prerequisites before running strategy-specific logic:
        - Data quality is not INVALID
        - Market regime not UNKNOWN or stale
        - Required history depth exists
        - Required indicators are present and finite
        """
        reasons: List[str] = []

        if candidate.data_quality_status == DataQualityStatus.INVALID:
            reasons.append("DATA_QUALITY_INVALID")

        if market_context.is_data_stale:
            reasons.append("STALE_MARKET_DATA")

        p_df = market_context.price_history_map.get(candidate.symbol)
        i_df = market_context.indicator_history_map.get(candidate.symbol)

        min_hist = self.get_min_history(config)
        if p_df is None or p_df.empty or len(p_df) < min_hist:
            obs = len(p_df) if p_df is not None else 0
            reasons.append(f"INSUFFICIENT_HISTORY ({obs} < {min_hist})")

        if i_df is None or i_df.empty:
            reasons.append("MISSING_INDICATOR_SERIES")
        else:
            last_ind = i_df.iloc[-1]
            for ind_col in self.required_indicators:
                if ind_col not in i_df.columns or clean_numeric(last_ind.get(ind_col)) is None:
                    reasons.append(f"MISSING_REQUIRED_INDICATOR:{ind_col}")

        ref_price = self.get_reference_price(candidate, market_context)
        if ref_price is None or ref_price <= 0:
            reasons.append("INVALID_REFERENCE_PRICE")

        return len(reasons) == 0, reasons

    @staticmethod
    def get_reference_price(candidate: WatchlistCandidate, market_context: MarketContext) -> Optional[float]:
        """Retrieve point-in-time reference close price cleanly."""
        p_df = market_context.price_history_map.get(candidate.symbol)
        if p_df is not None and not p_df.empty:
            return clean_numeric(p_df["close"].iloc[-1])
        return clean_numeric(candidate.market_metrics.get("close"))

    @staticmethod
    def build_signal_id(trading_date: str, symbol: str, strategy_id: str) -> str:
        """Deterministic signal identifier per date, symbol, and strategy."""
        sym_clean = symbol.replace(".NS", "").replace("^", "")
        return f"SIG_{trading_date.replace('-', '')}_{sym_clean}_{strategy_id.upper()}"

    @abstractmethod
    def is_applicable(
        self,
        candidate: WatchlistCandidate,
        market_context: MarketContext,
        config: StrategyConfig,
    ) -> Tuple[bool, List[str]]:
        """Check whether this strategy is structurally applicable to candidate and regime."""
        pass

    @abstractmethod
    def generate_signal(
        self,
        candidate: WatchlistCandidate,
        market_context: MarketContext,
        config: StrategyConfig,
    ) -> StrategySignal:
        """Evaluate entry rules and emit LONG_ENTRY or NO_TRADE StrategySignal."""
        pass

    def validate_signal(
        self,
        signal: StrategySignal,
        candidate: WatchlistCandidate,
        market_context: MarketContext,
        config: StrategyConfig,
    ) -> Tuple[bool, List[str]]:
        """Validate signal invariants (strength, finite price, non-stale data, supporting conditions)."""
        errors: List[str] = []

        if signal.signal_type == SignalType.NO_TRADE:
            return False, ["SIGNAL_IS_NO_TRADE"]

        if signal.reference_price is None or signal.reference_price <= 0:
            errors.append("INVALID_REFERENCE_PRICE")

        if signal.signal_strength < config.min_signal_strength:
            errors.append(
                f"SIGNAL_STRENGTH_BELOW_MIN ({signal.signal_strength:.1f} < {config.min_signal_strength:.1f})"
            )

        if not signal.supporting_conditions:
            errors.append("MISSING_SUPPORTING_CONDITIONS")

        if not signal.invalidation_conditions:
            errors.append("MISSING_INVALIDATION_CONDITIONS")

        if candidate.data_quality_status == DataQualityStatus.INVALID:
            errors.append("CANDIDATE_DATA_INVALID")

        return len(errors) == 0, errors

    def make_no_trade_signal(
        self,
        candidate: WatchlistCandidate,
        market_context: MarketContext,
        failed_conditions: List[str],
        reason_codes: List[str],
        supporting_conditions: Optional[List[str]] = None,
        supporting_indicators: Optional[Dict[str, Any]] = None,
        signal_strength: float = 0.0,
    ) -> StrategySignal:
        """Helper to construct an explicit NO_TRADE signal with audit reasons."""
        return StrategySignal(
            signal_id=self.build_signal_id(market_context.trading_date, candidate.symbol, self.strategy_id),
            watchlist_id=market_context.watchlist_id,
            symbol=candidate.symbol,
            strategy_id=self.strategy_id,
            strategy_name=self.strategy_name,
            strategy_version=self.version,
            signal_type=SignalType.NO_TRADE,
            direction=TradeDirection.NONE,
            signal_timestamp=f"{market_context.cutoff_date}T15:30:00+05:30",
            evaluation_date=market_context.trading_date,
            reference_price=self.get_reference_price(candidate, market_context),
            signal_strength=round(max(0.0, min(100.0, signal_strength)), 2),
            confidence=0.0,
            market_regime=market_context.market_regime.value,
            supporting_indicators=supporting_indicators or {},
            supporting_conditions=supporting_conditions or [],
            failed_conditions=failed_conditions,
            invalidation_conditions=[],
            data_quality_status=candidate.data_quality_status.value,
            reason_codes=reason_codes,
            is_valid=False,
            validation_errors=failed_conditions,
        )

