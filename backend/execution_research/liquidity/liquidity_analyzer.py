"""
Historical Point-in-Time Liquidity, Participation & Capacity Analyzer (PS-10 Phase 5).
Strictly slices OHLCV bars to `date <= as_of_date` so future volume/volatility
can never leak into historical execution difficulty estimates.
"""

from datetime import datetime, timezone
import math
import statistics
from typing import Dict, List, Optional
import uuid
import numpy as np
import pandas as pd

from backend.data_engine.data_service import MarketDataService
from backend.execution_research.config import ExecutionResearchConfig
from backend.execution_research.enums import EvidenceSourceType, LiquidityTier
from backend.execution_research.schemas import (
    LiquidityAnalysisReport,
    SymbolLiquidityMetrics,
)


class LiquidityAnalyzer:
    """Evaluates ADV, median volume, liquidity tiers, participation & 1D/5D capacity."""

    def __init__(
        self,
        config: Optional[ExecutionResearchConfig] = None,
        market_data_service: Optional[MarketDataService] = None,
    ):
        self.config = config or ExecutionResearchConfig()
        self.mds = market_data_service or MarketDataService(active_universe=self.config.universe)

    def _classify_tier(self, adv_inr: Optional[float]) -> LiquidityTier:
        if adv_inr is None or adv_inr <= 0:
            return LiquidityTier.INSUFFICIENT_DATA
        lcfg = self.config.liquidity
        if adv_inr >= lcfg.high_liquidity_adv_inr:
            return LiquidityTier.HIGH_LIQUIDITY
        if adv_inr >= lcfg.moderate_liquidity_adv_inr:
            return LiquidityTier.MODERATE_LIQUIDITY
        if adv_inr >= lcfg.low_liquidity_adv_inr:
            return LiquidityTier.LOW_LIQUIDITY
        return LiquidityTier.ILLIQUID

    def evaluate_symbol(
        self,
        symbol: str,
        as_of_date: str,
        price_df: Optional[pd.DataFrame] = None,
        order_notional_inr: float = 100_000.0,
    ) -> SymbolLiquidityMetrics:
        lcfg = self.config.liquidity
        df = price_df if price_df is not None else self.mds.get_historical_prices(symbol)
        warns: List[str] = []
        if df is None or df.empty or "date" not in df.columns or "close" not in df.columns:
            return SymbolLiquidityMetrics(
                symbol=symbol,
                as_of_date=as_of_date,
                liquidity_tier=LiquidityTier.INSUFFICIENT_DATA,
                provenance=EvidenceSourceType.UNAVAILABLE,
                warnings=["MISSING_OHLCV_HISTORY"],
            )

        # Strict point-in-time cutoff: NEVER look ahead past as_of_date
        sub = df[df["date"].astype(str).str[:10] <= as_of_date].sort_values("date").tail(lcfg.adv_lookback_sessions)
        if sub.empty:
            return SymbolLiquidityMetrics(
                symbol=symbol,
                as_of_date=as_of_date,
                liquidity_tier=LiquidityTier.INSUFFICIENT_DATA,
                provenance=EvidenceSourceType.UNAVAILABLE,
                warnings=["NO_OBSERVATIONS_ON_OR_BEFORE_DATE"],
            )

        closes = pd.to_numeric(sub["close"], errors="coerce").dropna()
        if closes.empty or float(closes.iloc[-1]) <= 0:
            return SymbolLiquidityMetrics(
                symbol=symbol,
                as_of_date=as_of_date,
                liquidity_tier=LiquidityTier.INSUFFICIENT_DATA,
                provenance=EvidenceSourceType.UNAVAILABLE,
                warnings=["INVALID_CLOSE_PRICE"],
            )
        last_close = float(closes.iloc[-1])

        if "volume" not in sub.columns:
            return SymbolLiquidityMetrics(
                symbol=symbol,
                as_of_date=as_of_date,
                observations_used=len(sub),
                last_close=round(last_close, 2),
                liquidity_tier=LiquidityTier.INSUFFICIENT_DATA,
                provenance=EvidenceSourceType.UNAVAILABLE,
                warnings=["MISSING_VOLUME_COLUMN"],
            )

        vols = pd.to_numeric(sub["volume"], errors="coerce").dropna()
        pos_vols = [float(v) for v in vols.tolist() if v > 0]
        if not pos_vols:
            return SymbolLiquidityMetrics(
                symbol=symbol,
                as_of_date=as_of_date,
                observations_used=len(sub),
                last_close=round(last_close, 2),
                adv_shares=0.0,
                median_daily_volume=0.0,
                adv_value_inr=0.0,
                liquidity_tier=LiquidityTier.INSUFFICIENT_DATA,
                provenance=EvidenceSourceType.EOD_ESTIMATE,
                warnings=["ZERO_TRADED_VOLUME_IN_WINDOW"],
            )

        adv_sh = sum(pos_vols) / len(pos_vols)
        med_vol = statistics.median(pos_vols)
        paired_vals = [
            float(v) * float(c)
            for v, c in zip(pd.to_numeric(sub["volume"], errors="coerce"), pd.to_numeric(sub["close"], errors="coerce"))
            if not math.isnan(v) and not math.isnan(c) and v > 0 and c > 0
        ]
        adv_val = sum(paired_vals) / len(paired_vals) if paired_vals else adv_sh * last_close
        med_val = statistics.median(paired_vals) if paired_vals else med_vol * last_close
        vol_cv = round(float(np.std(pos_vols, ddof=1) / adv_sh), 4) if (len(pos_vols) > 1 and adv_sh > 0) else 0.0

        rets = closes.pct_change().dropna()
        ann_vol = round(float(rets.std(ddof=1) * math.sqrt(252.0) * 100.0), 4) if len(rets) >= 5 else None

        tier = self._classify_tier(adv_val)
        cap_pct = lcfg.default_safe_participation_pct / 100.0
        cap_1d = round(adv_val * cap_pct, 2)
        cap_5d = round(cap_1d * 5.0, 2)

        scenarios: Dict[str, Dict[str, float]] = {}
        req_shares = order_notional_inr / last_close
        for p in lcfg.participation_scenarios_pct:
            rate = p / 100.0
            max_day_sh = adv_sh * rate
            days = round(req_shares / max_day_sh, 3) if max_day_sh > 0 else 999.0
            scenarios[f"{p:g}pct_ADV"] = {
                "max_daily_shares": round(max_day_sh, 1),
                "max_daily_inr": round(adv_val * rate, 2),
                "days_to_execute_sample_order": days,
            }

        if len(pos_vols) < max(5, lcfg.adv_lookback_sessions // 2):
            warns.append(f"SHORT_LIQUIDITY_HISTORY:{len(pos_vols)}_SESSIONS")

        return SymbolLiquidityMetrics(
            symbol=symbol,
            as_of_date=as_of_date,
            observations_used=len(pos_vols),
            last_close=round(last_close, 2),
            adv_shares=round(adv_sh, 2),
            median_daily_volume=round(med_vol, 2),
            adv_value_inr=round(adv_val, 2),
            median_daily_value_inr=round(med_val, 2),
            volume_volatility_cv=vol_cv,
            annualized_price_vol_pct=ann_vol,
            liquidity_tier=tier,
            max_1d_capacity_inr_at_cap=cap_1d,
            max_5d_capacity_inr_at_cap=cap_5d,
            participation_scenarios=scenarios,
            provenance=EvidenceSourceType.EOD_ESTIMATE,
            warnings=warns,
        )

    def analyze_universe(
        self,
        as_of_date: str,
        symbols: Optional[List[str]] = None,
        price_map: Optional[Dict[str, pd.DataFrame]] = None,
    ) -> LiquidityAnalysisReport:
        target_syms = sorted(symbols or self.mds.get_active_symbols())
        pm = price_map or (self.mds.get_multiple_historical_prices(target_syms) if target_syms else {})
        items = [
            self.evaluate_symbol(s, as_of_date, price_df=pm.get(s))
            for s in target_syms
        ]
        tier_counts: Dict[str, int] = {}
        for it in items:
            k = it.liquidity_tier.value
            tier_counts[k] = tier_counts.get(k, 0) + 1

        return LiquidityAnalysisReport(
            analysis_id=f"PS10LIQ_{uuid.uuid4().hex[:10].upper()}",
            as_of_date=as_of_date,
            lookback_sessions=self.config.liquidity.adv_lookback_sessions,
            safe_participation_cap_pct=self.config.liquidity.default_safe_participation_pct,
            symbols_evaluated=len(items),
            tier_counts=tier_counts,
            items=items,
            warnings=[
                "Liquidity tiers use configurable NSE cash research thresholds (>=50Cr HIGH, >=10Cr MODERATE, >=2Cr LOW) on EOD volume."
            ],
            created_at_utc=datetime.now(timezone.utc).isoformat(),
        )

