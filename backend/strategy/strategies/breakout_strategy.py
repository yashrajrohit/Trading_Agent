"""
Breakout Strategy Plugin for PS-02 Strategy Engine.
Identifies confirmed daily-close upward breakouts above prior rolling N-day resistance
with volume expansion and ATR-controlled extension limits. Strictly prevents look-ahead bias.
"""

from typing import List, Tuple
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


class BreakoutStrategy(BaseStrategy):
    """Long-only confirmed resistance breakout strategy on daily bars."""

    strategy_id = "breakout"
    strategy_name = "Volume-Confirmed Range Breakout"
    version = "1.0.0"
    supported_regimes = [MarketRegimeType.BULLISH, MarketRegimeType.SIDEWAYS]
    required_indicators = ["sma_50", "atr_14", "relative_volume"]
    min_history_sessions = 50
    supported_setups = [SetupType.BREAKOUT, SetupType.TREND_CONTINUATION]
    holding_period_estimate = "5-20 trading sessions"

    def get_min_history(self, config: StrategyConfig) -> int:
        return config.breakout_min_history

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

        p_df = market_context.price_history_map[candidate.symbol]
        i_df = market_context.indicator_history_map[candidate.symbol]
        last_ind = i_df.iloc[-1]
        close = self.get_reference_price(candidate, market_context)
        assert close is not None

        lookback = min(config.breakout_lookback, max(5, len(p_df) - 1))
        # Strict no-look-ahead prior resistance: excludes latest bar itself
        prior_window = p_df.iloc[-(lookback + 1):-1]
        prior_resistance = clean_numeric(prior_window["high"].max()) if not prior_window.empty else None
        prior_low = clean_numeric(prior_window["low"].min()) if not prior_window.empty else None

        sma_50 = clean_numeric(last_ind.get("sma_50"))
        atr_14 = clean_numeric(last_ind.get("atr_14"))
        rvol = clean_numeric(last_ind.get("relative_volume"))
        rs_20d = clean_numeric(candidate.relative_strength_metrics.get("rs_20d")) or clean_numeric(last_ind.get("relative_strength_20d"))
        atr_pct = (atr_14 / close) * 100.0 if (atr_14 and close > 0) else 99.0

        if prior_resistance is None or prior_resistance <= 0:
            return self.make_no_trade_signal(
                candidate, market_context, ["RESISTANCE_UNAVAILABLE"], ["INVALID_RESISTANCE"]
            )

        ext_pct = ((close / prior_resistance) - 1.0) * 100.0
        supporting: List[str] = []
        failed: List[str] = []

        # Daily close must hold above prior resistance (avoids failed intraday spike wicks)
        close_above_res = close > prior_resistance
        not_overextended = ext_pct <= config.breakout_max_extension_pct
        vol_ok = rvol >= config.breakout_min_rvol
        trend_ok = close > sma_50
        atr_ok = atr_pct <= config.breakout_max_atr_pct
        rs_ok = (rs_20d is not None and rs_20d > 0.0)

        passed_cnt = 0
        if close_above_res:
            passed_cnt += 1
            supporting.append(f"Daily close ₹{close:.2f} confirmed above {lookback}d prior resistance ₹{prior_resistance:.2f} (+{ext_pct:.2f}%)")
        else:
            failed.append(f"Close ₹{close:.2f} did not clear {lookback}d resistance ₹{prior_resistance:.2f}")

        if not_overextended:
            passed_cnt += 1
            supporting.append(f"Breakout extension (+{ext_pct:.2f}%) within limit (<= {config.breakout_max_extension_pct}%)")
        else:
            failed.append(f"Overextended vertical breakout (+{ext_pct:.2f}% > {config.breakout_max_extension_pct}%)")

        if vol_ok:
            passed_cnt += 1
            supporting.append(f"Volume expansion RVOL {rvol:.2f}x >= {config.breakout_min_rvol}x")
        else:
            failed.append(f"Insufficient breakout volume (RVOL {rvol:.2f}x < {config.breakout_min_rvol}x)")

        if trend_ok:
            passed_cnt += 1
            supporting.append(f"Close above SMA50 (₹{sma_50:.2f})")
        else:
            failed.append(f"Close below SMA50 (₹{sma_50:.2f})")

        if atr_ok:
            passed_cnt += 1
            supporting.append(f"Controlled volatility (ATR% {atr_pct:.2f}%)")
        else:
            failed.append(f"Excessive volatility (ATR% {atr_pct:.2f}%)")

        if rs_ok:
            passed_cnt += 1
            supporting.append(f"Positive relative strength ({rs_20d:+.2f}%)")

        strength = min(100.0, (passed_cnt / 6.0) * 100.0)
        indicators_snap = {
            "prior_resistance": round(prior_resistance, 2),
            "prior_range_low": round(prior_low, 2) if prior_low else None,
            "extension_pct": round(ext_pct, 2),
            "sma_50": sma_50,
            "atr_14": atr_14,
            "atr_pct": round(atr_pct, 2),
            "relative_volume": rvol,
            "rs_20d": rs_20d,
        }

        if not (close_above_res and not_overextended and vol_ok and trend_ok and atr_ok):
            return self.make_no_trade_signal(
                candidate,
                market_context,
                failed_conditions=failed,
                reason_codes=["BREAKOUT_NOT_CONFIRMED"],
                supporting_conditions=supporting,
                supporting_indicators=indicators_snap,
                signal_strength=strength,
            )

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
            confidence=round(passed_cnt / 6.0, 2),
            market_regime=market_context.market_regime.value,
            supporting_indicators=indicators_snap,
            supporting_conditions=supporting,
            failed_conditions=failed,
            invalidation_conditions=[
                f"Failed breakout close back inside range below ₹{prior_resistance:.2f}",
                "Stop-loss breach",
            ],
            data_quality_status=candidate.data_quality_status.value,
            reason_codes=["BREAKOUT_CONFIRMED"],
            is_valid=True,
        )

