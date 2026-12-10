"""
Momentum Strategy Plugin for PS-02 Strategy Engine.
Identifies equities exhibiting multi-horizon momentum acceleration confirmed by
MACD, ROC, benchmark-relative strength, volume participation, and controlled volatility.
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


class MomentumStrategy(BaseStrategy):
    """Long-only multi-factor momentum strategy."""

    strategy_id = "momentum"
    strategy_name = "Confirmed Momentum Strategy"
    version = "1.0.0"
    supported_regimes = [MarketRegimeType.BULLISH, MarketRegimeType.MIXED, MarketRegimeType.HIGH_VOLATILITY]
    required_indicators = ["rsi_14", "macd", "macd_signal", "macd_histogram", "roc_10", "roc_20", "atr_14", "relative_volume"]
    min_history_sessions = 50
    supported_setups = [SetupType.TREND_CONTINUATION, SetupType.BREAKOUT]
    holding_period_estimate = "5-15 trading sessions"

    def get_min_history(self, config: StrategyConfig) -> int:
        return config.mom_min_history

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

        rsi_14 = clean_numeric(last_ind.get("rsi_14"))
        macd = clean_numeric(last_ind.get("macd"))
        macd_sig = clean_numeric(last_ind.get("macd_signal"))
        macd_hist = clean_numeric(last_ind.get("macd_histogram"))
        roc_10 = clean_numeric(last_ind.get("roc_10"))
        roc_20 = clean_numeric(last_ind.get("roc_20"))
        atr_14 = clean_numeric(last_ind.get("atr_14"))
        rvol = clean_numeric(last_ind.get("relative_volume"))
        rs_20d = clean_numeric(candidate.relative_strength_metrics.get("rs_20d")) or clean_numeric(last_ind.get("relative_strength_20d"))
        atr_pct = (atr_14 / close) * 100.0 if (atr_14 and close > 0) else 99.0

        supporting: List[str] = []
        failed: List[str] = []

        rsi_ok = config.mom_rsi_min <= rsi_14 <= config.mom_rsi_max
        macd_ok = (macd > macd_sig) and (macd_hist > 0)
        roc_ok = (roc_10 >= config.mom_min_roc10) and (roc_20 >= config.mom_min_roc20)
        vol_ok = rvol >= config.mom_min_rvol
        atr_ok = atr_pct <= config.mom_max_atr_pct
        rs_ok = (rs_20d is not None and rs_20d > 0.0)

        passed_cnt = 0
        if rsi_ok:
            passed_cnt += 1
            supporting.append(f"RSI(14) at {rsi_14:.1f} within controlled momentum zone [{config.mom_rsi_min}, {config.mom_rsi_max}]")
        else:
            failed.append(f"RSI(14) at {rsi_14:.1f} outside [{config.mom_rsi_min}, {config.mom_rsi_max}]")

        if macd_ok:
            passed_cnt += 1
            supporting.append(f"Bullish MACD ({macd:.2f} > signal {macd_sig:.2f}, hist +{macd_hist:.2f})")
        else:
            failed.append(f"MACD not in confirmed bullish acceleration")

        if roc_ok:
            passed_cnt += 1
            supporting.append(f"Positive multi-window velocity (ROC10 +{roc_10:.1f}%, ROC20 +{roc_20:.1f}%)")
        else:
            failed.append(f"ROC velocity insufficient (ROC10={roc_10:.1f}%, ROC20={roc_20:.1f}%)")

        if vol_ok:
            passed_cnt += 1
            supporting.append(f"Volume confirmation (RVOL {rvol:.2f}x >= {config.mom_min_rvol}x)")
        else:
            failed.append(f"Weak volume confirmation (RVOL {rvol:.2f}x < {config.mom_min_rvol}x)")

        if atr_ok:
            passed_cnt += 1
            supporting.append(f"Controlled volatility (ATR% {atr_pct:.2f}% <= {config.mom_max_atr_pct}%)")
        else:
            failed.append(f"Excessive volatility (ATR% {atr_pct:.2f}% > {config.mom_max_atr_pct}%)")

        if rs_ok:
            passed_cnt += 1
            supporting.append(f"Positive relative strength vs benchmark ({rs_20d:+.2f}%)")
        else:
            failed.append(f"Non-positive relative strength ({rs_20d})")

        strength = (passed_cnt / 6.0) * 100.0
        indicators_snap = {
            "rsi_14": rsi_14,
            "macd": macd,
            "macd_signal": macd_sig,
            "macd_histogram": macd_hist,
            "roc_10": roc_10,
            "roc_20": roc_20,
            "atr_14": atr_14,
            "atr_pct": round(atr_pct, 2),
            "relative_volume": rvol,
            "rs_20d": rs_20d,
        }

        # Do not buy just because RSI is high: require MACD, ROC, Vol, and controlled ATR
        if not (rsi_ok and macd_ok and roc_ok and vol_ok and atr_ok):
            return self.make_no_trade_signal(
                candidate,
                market_context,
                failed_conditions=failed,
                reason_codes=["MOMENTUM_CONFIRMATION_FAILED"],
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
                "MACD histogram flips negative / bearish crossover",
                f"Momentum stall with close below prior low or 1.5x ATR stop",
            ],
            data_quality_status=candidate.data_quality_status.value,
            reason_codes=["MOMENTUM_SIGNAL_CONFIRMED"],
            is_valid=True,
        )

