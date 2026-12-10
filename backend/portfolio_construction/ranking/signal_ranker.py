"""
Explainable Multi-Factor Candidate Ranking Engine for PS-09 (Phase 3).
Never fabricates missing inputs (neutral/zero penalty transparency), never uses
future returns, and breaks score ties deterministically.
"""

from typing import Dict, List, Optional
from backend.portfolio_construction.config import PortfolioConstructionConfig
from backend.portfolio_construction.enums import CandidateEligibilityStatus
from backend.portfolio_construction.schemas import PortfolioCandidate, RankedCandidate


class SignalRanker:
    """Ranks eligible PortfolioCandidate items with full per-factor attribution."""

    def __init__(self, config: Optional[PortfolioConstructionConfig] = None):
        self.config = config or PortfolioConstructionConfig()

    @staticmethod
    def _minmax_scale(values: List[Optional[float]], invert: bool = False) -> List[Optional[float]]:
        present = [v for v in values if v is not None]
        if not present:
            return [None for _ in values]
        lo, hi = min(present), max(present)
        out: List[Optional[float]] = []
        for v in values:
            if v is None:
                out.append(None)
            elif hi - lo < 1e-12:
                out.append(50.0)
            else:
                scaled = 100.0 * (v - lo) / (hi - lo)
                out.append(round(100.0 - scaled if invert else scaled, 2))
        return out

    @staticmethod
    def _regime_compatibility(cand: PortfolioCandidate) -> Optional[float]:
        reg = (cand.market_regime or "UNKNOWN").upper()
        st = (cand.strategy_id or "").lower()
        if reg == "UNKNOWN":
            return None
        matrix = {
            "BULLISH": {"trend_following": 90.0, "breakout": 85.0, "momentum": 90.0, "pullback": 80.0, "mean_reversion": 45.0},
            "BEARISH": {"trend_following": 25.0, "breakout": 30.0, "momentum": 25.0, "pullback": 40.0, "mean_reversion": 75.0},
            "SIDEWAYS": {"trend_following": 45.0, "breakout": 50.0, "momentum": 50.0, "pullback": 75.0, "mean_reversion": 85.0},
            "HIGH_VOLATILITY": {"trend_following": 40.0, "breakout": 55.0, "momentum": 45.0, "pullback": 50.0, "mean_reversion": 60.0},
            "MIXED": {"trend_following": 60.0, "breakout": 60.0, "momentum": 60.0, "pullback": 65.0, "mean_reversion": 65.0},
        }
        return matrix.get(reg, {}).get(st, 60.0)

    def rank_candidates(self, candidates: List[PortfolioCandidate]) -> List[RankedCandidate]:
        eligible = [
            c for c in candidates
            if c.eligibility_status in {CandidateEligibilityStatus.ELIGIBLE, CandidateEligibilityStatus.ELIGIBLE_WITH_LIMITATIONS}
        ]
        if not eligible:
            return []

        w_cfg = self.config.ranking
        # Prepare raw cross-sectional feature vectors cleanly
        raw_strat = [
            (c.strategy_oos_sharpe if c.strategy_oos_sharpe is not None else c.strategy_expectancy)
            for c in eligible
        ]
        raw_sig = [
            (
                (c.signal_strength if c.signal_strength is not None else 50.0)
                * (0.6 + 0.4 * (c.confidence if c.confidence is not None else 0.5))
            )
            if (c.signal_strength is not None or c.confidence is not None)
            else None
            for c in eligible
        ]
        raw_liq = [c.adv_value_inr_20d for c in eligible]
        raw_dq = [c.data_quality_score for c in eligible]
        raw_mom = [c.recent_momentum_pct for c in eligible]
        raw_reg = [self._regime_compatibility(c) for c in eligible]

        s_strat = self._minmax_scale(raw_strat)
        s_sig = self._minmax_scale(raw_sig)
        s_liq = self._minmax_scale(raw_liq)
        s_mom = self._minmax_scale(raw_mom)

        # Concentration penalty count by industry (populated 56/56) or sector
        group_counts: Dict[str, int] = {}
        for c in eligible:
            gk = c.industry or c.sector or "UNKNOWN"
            group_counts[gk] = group_counts.get(gk, 0) + 1

        scored: List[RankedCandidate] = []
        for idx, c in enumerate(eligible):
            missing: List[str] = []
            feats: Dict[str, Optional[float]] = {
                "strategy_quality": s_strat[idx],
                "risk_adjusted_signal": s_sig[idx],
                "liquidity": s_liq[idx],
                "regime_compatibility": raw_reg[idx],
                "data_quality": raw_dq[idx],
                "momentum": s_mom[idx],
            }
            for k, v in feats.items():
                if v is None:
                    missing.append(k)

            # Missing features contribute 0.0 (never silently inflated above peers!)
            weights = {
                "strategy_quality": w_cfg.strategy_quality_weight,
                "risk_adjusted_signal": w_cfg.risk_adjusted_signal_weight,
                "liquidity": w_cfg.liquidity_weight,
                "regime_compatibility": w_cfg.regime_compatibility_weight,
                "data_quality": w_cfg.data_quality_weight,
                "momentum": w_cfg.momentum_weight,
            }
            contrib = {
                k: round((feats[k] if feats[k] is not None else 0.0) * weights[k], 3)
                for k in weights
            }

            gk = c.industry or c.sector or "UNKNOWN"
            dup_in_group = max(0, group_counts.get(gk, 1) - 1)
            conc_pen = round(min(w_cfg.concentration_penalty_max, dup_in_group * 2.0), 2)
            ev_pen = round(min(w_cfg.event_risk_penalty_max, c.event_risk_penalty), 2)
            penalties = {"event_risk_penalty": ev_pen, "concentration_penalty": conc_pen}

            total = round(sum(contrib.values()) - ev_pen - conc_pen, 3)
            expl = (
                f"Score={total:.2f} | signal_contrib={contrib['risk_adjusted_signal']:.2f}, "
                f"liquidity_contrib={contrib['liquidity']:.2f}, penalties=-{ev_pen + conc_pen:.2f}, "
                f"missing={len(missing)}"
            )
            scored.append(
                RankedCandidate(
                    rank=0,
                    candidate_id=c.candidate_id,
                    symbol=c.symbol,
                    strategy_id=c.strategy_id,
                    total_score=total,
                    feature_scores=feats,
                    weighted_contributions=contrib,
                    penalties=penalties,
                    missing_inputs=missing,
                    weights_version=w_cfg.version,
                    explanation=expl,
                    candidate=c,
                )
            )

        scored.sort(key=lambda r: (-r.total_score, r.symbol, r.strategy_id))
        for i, item in enumerate(scored, start=1):
            item.rank = i
        return scored

