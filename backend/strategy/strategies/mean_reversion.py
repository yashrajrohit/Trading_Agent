"""
Mean Reversion Strategy Plugin for PS-02 Strategy Engine.
Identifies oversold extensions near lower Bollinger Bands strictly within sideways/range regimes,
requiring reversal/stabilization confirmation and rejecting structural breakdowns.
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


class MeanReversionStrategy(BaseStrategy):
    """Long-only mean reversion strategy with strict regime and breakdown guards."""

    strategy_id = "mean_reversion"
    strategy_name = "Bollinger Mean Reversion"
    version = "1.0.0"
    supported_regimes = [MarketRegimeType.SIDEWAYS]
    required_indicators = ["sma_20", "rsi_14", "bollinger_lower", "bollinger_percent_b", "atr_14"]
    min_history_sessions = 50
    supported_setups = [SetupType.MEAN_REVERSION]
    holding_period_estimate = "3-10 trading sessions"

    def get_min_history(self, config: StrategyConfig) -> int:
        return config.mr_min_history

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
            return False, [f"MEAN_REVERSION_DISABLED_IN_REGIME:{market_context.market_regime.value}"]
        return True, []

    def generate_signal(
        self,
        candidate: WatchlistCandidate,
        market_context: MarketContext,
        config: StrategyConfig,
    ) -> StrategySignal:
        applicable, app_reasons = self.is_applicable(candidate, market_context, config)
        if not applicable:
            return self.make_no_trade_signal(candidate, market_context, app_reasons, ["PREREQUISITE_OR_REGIME_DISABLED"])

        p_df = market_context.price_history_map[candidate.symbol]
        i_df = market_context.indicator_history_map[candidate.symbol]
        last_ind = i_df.iloc[-1]
        close = self.get_reference_price(candidate, market_context)
        assert close is not None

        sma_20 = clean_numeric(last_ind.get("sma_20"))
        sma_200 = clean_numeric(last_ind.get("sma_200"))
        rsi_14 = clean_numeric(last_ind.get("rsi_14"))
        bb_lower = clean_numeric(last_ind.get("bollinger_lower"))
        bb_pct_b = clean_numeric(last_ind.get("bollinger_percent_b"))
        atr_14 = clean_numeric(last_ind.get("atr_14"))
        trend_class = str(last_ind.get("trend_classification", "UNKNOWN")).upper()
        atr_pct = (atr_14 / close) * 100.0 if (atr_14 and close > 0) else 99.0

        supporting: List[str] = []
        failed: List[str] = []

        rsi_oversold = rsi_14 <= config.mr_rsi_max
        bb_stretched = bb_pct_b <= config.mr_bb_pct_b_max
        below_sma20 = close < sma_20
        vol_ok = atr_pct <= config.mr_max_atr_pct

        # Structural breakdown guard: reject STRONG_BEARISH or falling-knife without stabilization
        not_structural_breakdown = True
        if config.mr_disallow_strong_downtrend and ("STRONG_BEARISH" in trend_class or "STRONG_DOWNTREND" in trend_class):
            not_structural_breakdown = False

        # Require stabilization evidence (green candle or RSI ticking up from prior bar) rather than extreme indicator alone
        last_open = clean_numeric(p_df["open"].iloc[-1])
        prev_rsi = clean_numeric(i_df["rsi_14"].iloc[-2]) if len(i_df) >= 2 else None
        reversal_evidence = (last_open is not None and close >= last_open) or (prev_rsi is not None and rsi_14 > prev_rsi)

        passed_cnt = 0
        if rsi_oversold:
            passed_cnt += 1
            supporting.append(f"Oversold RSI(14) at {rsi_14:.1f} <= {config.mr_rsi_max}")
        else:
            failed.append(f"RSI(14) at {rsi_14:.1f} not oversold (> {config.mr_rsi_max})")

        if bb_stretched:
            passed_cnt += 1
            supporting.append(f"Lower Bollinger Band stretch (%B={bb_pct_b:.2f} <= {config.mr_bb_pct_b_max})")
        else:
            failed.append(f"Bollinger %B ({bb_pct_b:.2f}) not stretched")

        if below_sma20:
            passed_cnt += 1
            supporting.append(f"Trading below SMA20 mean target (₹{sma_20:.2f})")
        else:
            failed.append("Close not below SMA20 mean")

        if not_structural_breakdown:
            passed_cnt += 1
            supporting.append(f"No structural breakdown flagged ({trend_class})")
        else:
            failed.append(f"Structural breakdown detected ({trend_class}); mean-reversion blocked")

        if reversal_evidence:
            passed_cnt += 1
            supporting.append("Reversal stabilization evidence observed (higher close vs open or rising RSI)")
        else:
            failed.append("No reversal stabilization confirmation yet (knife-catching risk)")

        if vol_ok:
            passed_cnt += 1
            supporting.append(f"Controlled volatility (ATR% {atr_pct:.2f}%)")
        else:
            failed.append(f"Excessive volatility (ATR% {atr_pct:.2f}%)")

        strength = (passed_cnt / 6.0) * 100.0
        indicators_snap = {
            "sma_20": sma_20,
            "sma_200": sma_200,
            "rsi_14": rsi_14,
            "bollinger_lower": bb_lower,
            "bollinger_percent_b": bb_pct_b,
            "atr_14": atr_14,
            "atr_pct": round(atr_pct, 2),
            "trend_classification": trend_class,
        }

        if not (rsi_oversold and bb_stretched and below_sma20 and vol_ok and not_structural_breakdown and reversal_evidence):
            return self.make_no_trade_signal(
                candidate,
                market_context,
                failed_conditions=failed,
                reason_codes=["MEAN_REVERSION_CONDITIONS_NOT_MET"],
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
                f"Continued breakdown below lower Bollinger Band / stop-loss",
                "Market regime shifts to BEARISH or HIGH_VOLATILITY",
            ],
            data_quality_status=candidate.data_quality_status.value,
            reason_codes=["MEAN_REVERSION_CONFIRMED"],
            is_valid=True,
        )

