"""
Trend Following Strategy Plugin for PS-02 Strategy Engine.
Identifies equities in sustained multi-timeframe uptrends with momentum and
benchmark-relative strength confirmation.
"""

from typing import List, Tuple, Dict, Any
from backend.utils.helpers import clean_numeric
from backend.watchlist.schemas.watchlist_schema import (
    WatchlistCandidate,
    MarketRegimeType,
    SetupType,
)
from backend.strategy.strategy_config import StrategyConfig
from backend.strategy.strategies.base_strategy import BaseStrategy
from backend.strategy.schemas.signal_schema import StrategySignal, SignalType, TradeDirection
from backend.strategy.schemas.strategy_schema import MarketContext


class TrendFollowingStrategy(BaseStrategy):
    """Long-only multi-timeframe trend following strategy."""

    strategy_id = "trend_following"
    strategy_name = "Multi-Timeframe Trend Following"
    version = "1.0.0"
    supported_regimes = [MarketRegimeType.BULLISH, MarketRegimeType.HIGH_VOLATILITY]
    required_indicators = ["sma_20", "sma_50", "rsi_14", "atr_14"]
    min_history_sessions = 200
    supported_setups = [SetupType.TREND_CONTINUATION, SetupType.BREAKOUT, SetupType.PULLBACK]
    holding_period_estimate = "10-25 trading sessions"

    def get_min_history(self, config: StrategyConfig) -> int:
        return config.trend_min_history

    def is_applicable(
        self,
        candidate: WatchlistCandidate,
        market_context: MarketContext,
        config: StrategyConfig,
    ) -> Tuple[bool, List[str]]:
        ok, reasons = self.check_prerequisites(candidate, market_context, config)
        if not ok:
            return False, reasons
        if market_context.market_regime not in self.supported_regimes:
            return False, [f"REGIME_UNSUITABLE:{market_context.market_regime.value}"]
        return True, []

    def generate_signal(
        self,
        candidate: WatchlistCandidate,
        market_context: MarketContext,
        config: StrategyConfig,
    ) -> StrategySignal:
        applicable, app_reasons = self.is_applicable(candidate, market_context, config)
        if not applicable:
            return self.make_no_trade_signal(candidate, market_context, app_reasons, ["PREREQUISITE_FAILED"])

        i_df = market_context.indicator_history_map[candidate.symbol]
        last_ind = i_df.iloc[-1]
        close = self.get_reference_price(candidate, market_context)
        assert close is not None

        sma_20 = clean_numeric(last_ind.get("sma_20"))
        sma_50 = clean_numeric(last_ind.get("sma_50"))
        sma_200 = clean_numeric(last_ind.get("sma_200"))
        rsi_14 = clean_numeric(last_ind.get("rsi_14"))
        atr_14 = clean_numeric(last_ind.get("atr_14"))
        rvol = clean_numeric(last_ind.get("relative_volume"))
        rs_20d = clean_numeric(candidate.relative_strength_metrics.get("rs_20d")) or clean_numeric(last_ind.get("relative_strength_20d"))
        turnover_cr = clean_numeric(candidate.liquidity_metrics.get("avg_traded_value_cr"))

        supporting: List[str] = []
        failed: List[str] = []
        reason_codes: List[str] = []

        # Core structural trend conditions
        c_gt_50 = (close > sma_50) if sma_50 is not None else False
        s20_gt_50 = (sma_20 > sma_50) if (sma_20 is not None and sma_50 is not None) else False
        c_gt_20 = (close > sma_20) if sma_20 is not None else False
        c_gt_200 = (close > sma_200) if sma_200 is not None else None
        rsi_ok = (config.trend_rsi_min <= rsi_14 <= config.trend_rsi_max) if rsi_14 is not None else False
        rs_ok = (rs_20d is not None and rs_20d >= config.trend_min_rs20d)
        liq_ok = (turnover_cr is None or turnover_cr >= config.trend_min_turnover_cr)

        conditions_passed = 0
        total_conditions = 6

        if c_gt_50:
            conditions_passed += 1
            supporting.append(f"Close (₹{close:.2f}) > SMA50 (₹{sma_50:.2f})")
        else:
            failed.append(f"Close (₹{close:.2f}) <= SMA50 (₹{sma_50:.2f})")

        if s20_gt_50:
            conditions_passed += 1
            supporting.append(f"SMA20 (₹{sma_20:.2f}) > SMA50 (₹{sma_50:.2f})")
        else:
            failed.append("SMA20 <= SMA50")

        if c_gt_20:
            conditions_passed += 1
            supporting.append(f"Close > SMA20 (₹{sma_20:.2f})")
        else:
            failed.append("Close <= SMA20")

        if c_gt_200 is True:
            conditions_passed += 1
            supporting.append(f"Close > SMA200 (₹{sma_200:.2f})")
        elif c_gt_200 is False:
            failed.append(f"Close <= SMA200 (₹{sma_200:.2f})")
        else:
            total_conditions -= 1

        if rsi_ok:
            conditions_passed += 1
            supporting.append(f"RSI(14) in bullish band ({rsi_14:.1f} in [{config.trend_rsi_min}, {config.trend_rsi_max}])")
        else:
            failed.append(f"RSI(14) {rsi_14} outside [{config.trend_rsi_min}, {config.trend_rsi_max}]")

        if rs_ok:
            conditions_passed += 1
            supporting.append(f"Outperforming benchmark (RS 20d: {rs_20d:+.2f}%)")
        else:
            failed.append(f"Relative strength {rs_20d} < {config.trend_min_rs20d}%")

        if not liq_ok:
            failed.append(f"Turnover ₹{turnover_cr} Cr < ₹{config.trend_min_turnover_cr} Cr")

        # Mandatory structural gates: close > sma_50, sma_20 > sma_50, liquidity, and min condition count
        strength = (conditions_passed / max(1, total_conditions)) * 100.0
        indicators_snap = {
            "sma_20": sma_20,
            "sma_50": sma_50,
            "sma_200": sma_200,
            "rsi_14": rsi_14,
            "atr_14": atr_14,
            "rs_20d": rs_20d,
            "relative_volume": rvol,
        }

        if not (c_gt_50 and s20_gt_50 and liq_ok and conditions_passed >= config.trend_min_conditions_met):
            reason_codes.append("TREND_CONDITIONS_NOT_MET")
            return self.make_no_trade_signal(
                candidate,
                market_context,
                failed_conditions=failed,
                reason_codes=reason_codes,
                supporting_conditions=supporting,
                supporting_indicators=indicators_snap,
                signal_strength=strength,
            )

        reason_codes.append("TREND_FOLLOWING_CONFIRMED")
        confidence = round(conditions_passed / max(1, total_conditions), 2)
        invalidation = [
            f"Daily close below SMA50 (₹{sma_50:.2f})",
            f"Bearish cross SMA20 below SMA50",
        ]

        return StrategySignal(
            signal_id=self.build_signal_id(market_context.trading_date, candidate.symbol, self.strategy_id),
            watchlist_id=market_context.watchlist_id,
            symbol=candidate.symbol,
            strategy_id=self.strategy_id,
            strategy_name=self.strategy_name,
            strategy_version=self.version,
            signal_type=SignalType.LONG_ENTRY,
            direction=TradeDirection.LONG,
            signal_timestamp=f"{market_context.cutoff_date}T15:30:00+05:30",
            evaluation_date=market_context.trading_date,
            reference_price=round(close, 2),
            signal_strength=round(strength, 2),
            confidence=confidence,
            market_regime=market_context.market_regime.value,
            supporting_indicators=indicators_snap,
            supporting_conditions=supporting,
            failed_conditions=failed,
            invalidation_conditions=invalidation,
            data_quality_status=candidate.data_quality_status.value,
            reason_codes=reason_codes,
            is_valid=True,
        )

