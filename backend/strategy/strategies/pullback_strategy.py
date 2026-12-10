"""
Pullback Strategy Plugin for PS-02 Strategy Engine.
Identifies controlled retracements toward key moving average support (EMA20/SMA20)
inside an intact structural uptrend (Close > SMA50 and SMA20 > SMA50),
distinguishing constructive pullbacks from distributional breakdowns.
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


class PullbackStrategy(BaseStrategy):
    """Long-only uptrend pullback strategy."""

    strategy_id = "pullback"
    strategy_name = "Uptrend Support Pullback"
    version = "1.0.0"
    supported_regimes = [
        MarketRegimeType.BULLISH,
        MarketRegimeType.SIDEWAYS,
        MarketRegimeType.MIXED,
        MarketRegimeType.HIGH_VOLATILITY,
    ]
    required_indicators = ["sma_20", "sma_50", "ema_20", "rsi_14", "atr_14", "relative_volume"]
    min_history_sessions = 60
    supported_setups = [SetupType.PULLBACK, SetupType.TREND_CONTINUATION]
    holding_period_estimate = "5-15 trading sessions"

    def get_min_history(self, config: StrategyConfig) -> int:
        return config.pullback_min_history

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

        sma_20 = clean_numeric(last_ind.get("sma_20"))
        sma_50 = clean_numeric(last_ind.get("sma_50"))
        ema_20 = clean_numeric(last_ind.get("ema_20"))
        rsi_14 = clean_numeric(last_ind.get("rsi_14"))
        atr_14 = clean_numeric(last_ind.get("atr_14"))
        rvol = clean_numeric(last_ind.get("relative_volume"))

        ref_ma = ema_20 if ema_20 is not None else sma_20
        ma_dist_pct = abs((close / ref_ma) - 1.0) * 100.0 if (ref_ma and ref_ma > 0) else 99.0

        supporting: List[str] = []
        failed: List[str] = []

        trend_intact = (close > sma_50) and (sma_20 > sma_50)
        near_ma = ma_dist_pct <= config.pullback_ma_proximity_pct
        rsi_cooled = config.pullback_rsi_low <= rsi_14 <= config.pullback_rsi_high
        no_heavy_dist = rvol <= config.pullback_max_rvol

        # Check stabilization: either green session (close >= open) or RSI recovering / holding >= prior bar
        last_open = clean_numeric(p_df["open"].iloc[-1])
        prev_rsi = clean_numeric(i_df["rsi_14"].iloc[-2]) if len(i_df) >= 2 else None
        stabilizing = (last_open is not None and close >= last_open) or (prev_rsi is not None and rsi_14 >= prev_rsi)

        passed_cnt = 0
        if trend_intact:
            passed_cnt += 1
            supporting.append(f"Primary uptrend intact: Close (₹{close:.2f}) > SMA50 (₹{sma_50:.2f}), SMA20 > SMA50")
        else:
            failed.append("Structural uptrend NOT intact (breakdown risk)")

        if near_ma:
            passed_cnt += 1
            supporting.append(f"Controlled pullback within {ma_dist_pct:.2f}% of 20-period MA (₹{ref_ma:.2f})")
        else:
            failed.append(f"Price distance {ma_dist_pct:.2f}% from MA exceeds {config.pullback_ma_proximity_pct}%")

        if rsi_cooled:
            passed_cnt += 1
            supporting.append(f"RSI(14) cooled constructively to {rsi_14:.1f} in [{config.pullback_rsi_low}, {config.pullback_rsi_high}]")
        else:
            failed.append(f"RSI(14) at {rsi_14:.1f} outside pullback band [{config.pullback_rsi_low}, {config.pullback_rsi_high}]")

        if no_heavy_dist:
            passed_cnt += 1
            supporting.append(f"No heavy distribution volume during pullback (RVOL {rvol:.2f}x <= {config.pullback_max_rvol}x)")
        else:
            failed.append(f"Elevated RVOL ({rvol:.2f}x) raises distribution risk")

        if stabilizing:
            passed_cnt += 1
            supporting.append("Short-term price/RSI stabilization observed")
        else:
            failed.append("Awaiting stabilization / reversal confirmation")

        strength = (passed_cnt / 5.0) * 100.0
        indicators_snap = {
            "ref_ma": round(ref_ma, 2) if ref_ma else None,
            "ma_dist_pct": round(ma_dist_pct, 2),
            "sma_20": sma_20,
            "sma_50": sma_50,
            "rsi_14": rsi_14,
            "atr_14": atr_14,
            "relative_volume": rvol,
        }

        if not (trend_intact and near_ma and rsi_cooled and no_heavy_dist):
            return self.make_no_trade_signal(
                candidate,
                market_context,
                failed_conditions=failed,
                reason_codes=["PULLBACK_CRITERIA_NOT_MET"],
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
            confidence=round(passed_cnt / 5.0, 2),
            market_regime=market_context.market_regime.value,
            supporting_indicators=indicators_snap,
            supporting_conditions=supporting,
            failed_conditions=failed,
            invalidation_conditions=[
                f"Breakdown close below SMA50 (₹{sma_50:.2f})",
                "Stop-loss level breach",
            ],
            data_quality_status=candidate.data_quality_status.value,
            reason_codes=["PULLBACK_CONFIRMED"],
            is_valid=True,
        )

