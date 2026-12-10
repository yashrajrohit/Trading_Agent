"""
Watchlist Ranking and Selection Engine for PS-02 Pre-Market Watchlist Builder.
Performs multi-tier deterministic sorting and enforces configurable selection limits
including minimum score, allowed setups, sector caps, and setup concentration caps.
"""

from typing import List, Tuple, Dict, Optional
from backend.utils.helpers import clean_numeric
from backend.watchlist.watchlist_config import WatchlistConfig
from backend.watchlist.schemas.watchlist_schema import (
    WatchlistCandidate,
    RejectedCandidate,
    RejectionReason,
    SetupType,
)


class WatchlistSelector:
    """Deterministic ranker and constrained selector for daily watchlist candidates."""

    def __init__(self, config: Optional[WatchlistConfig] = None):
        self.config = config or WatchlistConfig()

    def select(
        self,
        eligible_candidates: List[WatchlistCandidate],
    ) -> Tuple[List[WatchlistCandidate], List[RejectedCandidate]]:
        """
        Rank eligible candidates deterministically and apply selection rules.
        Returns (selected_watchlist, selection_rejected_candidates).
        """
        if not eligible_candidates:
            return [], []

        allowed_setups = set(self.config.allowed_setups)

        def _sort_key(c: WatchlistCandidate):
            setup_ok = 1 if (c.setup.setup_type != SetupType.NO_SETUP and c.setup.setup_type.value in allowed_setups) else 0
            rs_20 = clean_numeric(c.relative_strength_metrics.get("rs_20d"))
            rs_key = rs_20 if rs_20 is not None else -9999.0
            liq = clean_numeric(c.liquidity_metrics.get("avg_traded_value_cr")) or 0.0
            return (
                -setup_ok,
                -c.score,
                -rs_key,
                -liq,
                c.symbol,
            )

        sorted_candidates = sorted(eligible_candidates, key=_sort_key)

        selected: List[WatchlistCandidate] = []
        rejected: List[RejectedCandidate] = []
        sector_counts: Dict[str, int] = {}
        setup_counts: Dict[str, int] = {}

        for cand in sorted_candidates:
            reasons: List[RejectionReason] = []
            details: List[str] = []

            # 1. Score gate
            if cand.score < self.config.min_candidate_score:
                reasons.append(RejectionReason.BELOW_MIN_SCORE)
                details.append(f"Score {cand.score:.1f} below minimum threshold {self.config.min_candidate_score:.1f}")

            # 2. Setup gate
            s_type_val = cand.setup.setup_type.value
            if s_type_val not in allowed_setups:
                reasons.append(RejectionReason.DISALLOWED_SETUP)
                details.append(f"Setup '{s_type_val}' not in allowed setups {sorted(allowed_setups)}")

            # 3. Sector cap (only applied when sector metadata is known)
            sec_key = cand.sector.strip() if cand.sector and cand.sector.strip() else None
            if not reasons and sec_key and self.config.max_stocks_per_sector is not None:
                if sector_counts.get(sec_key, 0) >= self.config.max_stocks_per_sector:
                    reasons.append(RejectionReason.SECTOR_CAP_REACHED)
                    details.append(f"Sector cap ({self.config.max_stocks_per_sector}) reached for '{sec_key}'")

            # 4. Setup concentration cap
            if not reasons and self.config.max_stocks_per_setup is not None:
                if setup_counts.get(s_type_val, 0) >= self.config.max_stocks_per_setup:
                    reasons.append(RejectionReason.SETUP_CAP_REACHED)
                    details.append(f"Setup cap ({self.config.max_stocks_per_setup}) reached for '{s_type_val}'")

            # 5. Max watchlist size cap
            if not reasons and len(selected) >= self.config.max_watchlist_size:
                reasons.append(RejectionReason.WATCHLIST_FULL)
                details.append(f"Watchlist max size ({self.config.max_watchlist_size}) reached")

            if reasons:
                rejected.append(
                    RejectedCandidate(
                        symbol=cand.symbol,
                        company_name=cand.company_name,
                        rejection_reasons=reasons,
                        rejection_details=details,
                        data_quality_status=cand.data_quality_status,
                        available_metrics={
                            "score": cand.score,
                            "setup_type": s_type_val,
                            "rs_20d": cand.relative_strength_metrics.get("rs_20d"),
                            "sector": cand.sector,
                        },
                    )
                )
            else:
                assigned_rank = len(selected) + 1
                selected_cand = cand.model_copy(update={"rank": assigned_rank})
                selected.append(selected_cand)
                if sec_key:
                    sector_counts[sec_key] = sector_counts.get(sec_key, 0) + 1
                setup_counts[s_type_val] = setup_counts.get(s_type_val, 0) + 1

        return selected, rejected

