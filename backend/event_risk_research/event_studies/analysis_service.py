"""
Empirical Event Impact Research Engine for PS-08A (Phase 4).
Computes category, sentiment polarity, importance-bucket, market-regime, and
non-overlapping vs overlapping abnormal returns with seeded bootstrap CIs,
sign-flip permutation tests, Cohen's d, and Benjamini-Hochberg FDR multiple-testing correction.
"""

import math
import random
import statistics
import uuid
from datetime import datetime, timezone
from typing import Dict, List, Optional

from backend.event_risk_research.config import EventRiskResearchConfig
from backend.event_risk_research.persistence.repository import EventRiskRepository
from backend.event_risk_research.schemas import (
    EventStudyDatasetItem,
    EventStudyExperimentResult,
    EventStudyGroupMetrics,
)
from backend.news_intelligence.schemas import ResearchEventDatasetManifest


class EventImpactAnalysisService:
    """Measures empirical post-disclosure return, volatility, and volume patterns honestly."""

    def __init__(
        self,
        config: Optional[EventRiskResearchConfig] = None,
        repository: Optional[EventRiskRepository] = None,
    ):
        self.config = config or EventRiskResearchConfig()
        self.repository = repository or EventRiskRepository()

    @staticmethod
    def _benjamini_hochberg(pvals: List[Optional[float]]) -> List[Optional[float]]:
        indexed = [(i, p) for i, p in enumerate(pvals) if p is not None]
        if not indexed:
            return [None] * len(pvals)
        m = len(indexed)
        indexed.sort(key=lambda x: x[1])
        adj = [0.0] * len(pvals)
        prev_min = 1.0
        for rank_rev in range(m - 1, -1, -1):
            orig_i, p = indexed[rank_rev]
            rank = rank_rev + 1
            val = min(prev_min, (p * m) / rank)
            prev_min = val
            adj[orig_i] = round(min(1.0, val), 4)
        out: List[Optional[float]] = []
        for i in range(len(pvals)):
            out.append(adj[i] if pvals[i] is not None else None)
        return out

    def _summarize_group(
        self,
        group_name: str,
        rows: List[EventStudyDatasetItem],
        horizon: str,
        seed: int,
    ) -> EventStudyGroupMetrics:
        min_n = self.config.event_study.min_category_sample_size
        valid = [
            r for r in rows
            if r.eligible_for_study and r.horizon_abnormal_returns.get(horizon) is not None
        ]
        n = len(valid)
        syms_cnt = len({r.nse_symbol for r in valid})
        if n == 0:
            return EventStudyGroupMetrics(
                group_name=group_name,
                horizon=horizon,
                sample_size=0,
                companies_count=0,
                sufficient_sample=False,
            )

        abns = [float(r.horizon_abnormal_returns[horizon]) for r in valid]
        raws = [float(r.horizon_returns[horizon]) for r in valid if r.horizon_returns.get(horizon) is not None]
        vols = [float(r.volume_ratio_1d) for r in valid if r.volume_ratio_1d is not None]
        vol_chgs = [float(r.volatility_change_ratio) for r in valid if r.volatility_change_ratio is not None]
        maes = [float(r.mae_5d_pct) for r in valid if r.mae_5d_pct is not None]
        mfes = [float(r.mfe_5d_pct) for r in valid if r.mfe_5d_pct is not None]

        mean_ab = round(sum(abns) / n, 4)
        med_ab = round(statistics.median(abns), 4)
        std_ab = round(statistics.stdev(abns), 4) if n > 1 else 0.0
        pos_pct = round(100.0 * sum(1 for x in abns if x > 0) / n, 2)
        neg_pct = round(100.0 * sum(1 for x in abns if x < 0) / n, 2)
        cohens_d = round(mean_ab / std_ab, 4) if (n > 1 and std_ab > 0) else None

        # Seeded bootstrap 95% CI & two-sided sign-flip permutation test
        rng = random.Random(seed)
        ci_lo = ci_hi = p_perm = None
        if n >= 3:
            b_n = self.config.event_study.bootstrap_samples
            boot_means = sorted(
                sum(abns[rng.randrange(n)] for _ in range(n)) / n
                for _ in range(b_n)
            )
            ci_lo = round(boot_means[int(0.025 * (b_n - 1))], 4)
            ci_hi = round(boot_means[int(0.975 * (b_n - 1))], 4)

            obs_abs = abs(mean_ab)
            extreme = 0
            for _ in range(b_n):
                perm_mean = sum((x if rng.random() < 0.5 else -x) for x in abns) / n
                if abs(perm_mean) >= obs_abs:
                    extreme += 1
            p_perm = round((extreme + 1) / (b_n + 1), 4)

        return EventStudyGroupMetrics(
            group_name=group_name,
            horizon=horizon,
            sample_size=n,
            companies_count=syms_cnt,
            sufficient_sample=(n >= min_n),
            mean_raw_return_pct=round(sum(raws) / len(raws), 4) if raws else None,
            mean_abnormal_return_pct=mean_ab,
            median_abnormal_return_pct=med_ab,
            std_abnormal_return_pct=std_ab,
            positive_abnormal_pct=pos_pct,
            negative_abnormal_pct=neg_pct,
            mean_volume_ratio=round(sum(vols) / len(vols), 3) if vols else None,
            median_volume_ratio=round(statistics.median(vols), 3) if vols else None,
            mean_volatility_change_ratio=round(sum(vol_chgs) / len(vol_chgs), 3) if vol_chgs else None,
            mean_mae_pct=round(sum(maes) / len(maes), 4) if maes else None,
            mean_mfe_pct=round(sum(mfes) / len(mfes), 4) if mfes else None,
            ci_lower_pct=ci_lo,
            ci_upper_pct=ci_hi,
            p_value_permutation=p_perm,
            cohens_d=cohens_d,
        )

    def _apply_bh(self, groups: List[EventStudyGroupMetrics]) -> List[EventStudyGroupMetrics]:
        adjusted = self._benjamini_hochberg([g.p_value_permutation for g in groups])
        return [g.model_copy(update={"p_value_bh_adjusted": adj}) for g, adj in zip(groups, adjusted)]

    def run_event_study(
        self,
        manifest: ResearchEventDatasetManifest,
        items: List[EventStudyDatasetItem],
        horizons: Optional[List[str]] = None,
        universe_mode: str = "CURRENT_NIFTY50_BACKFILL",
        persist: bool = True,
    ) -> EventStudyExperimentResult:
        now_utc = datetime.now(timezone.utc).isoformat()
        study_id = f"ESTUDY_{uuid.uuid4().hex[:10].upper()}"
        target_h = horizons or ["1D", "3D", "5D", "10D"]
        seed = self.config.event_study.random_seed

        eligible_items = [x for x in items if x.eligible_for_study]
        clean_items = [x for x in eligible_items if x.overlapping_events_count == 0]

        cat_groups: List[EventStudyGroupMetrics] = []
        pol_groups: List[EventStudyGroupMetrics] = []
        imp_groups: List[EventStudyGroupMetrics] = []
        reg_groups: List[EventStudyGroupMetrics] = []

        cats = sorted({x.event_category for x in eligible_items})
        pols = sorted({x.sentiment_label for x in eligible_items})
        regs = sorted({x.market_regime_at_event for x in eligible_items})

        for h in target_h:
            for c in cats:
                cat_groups.append(
                    self._summarize_group(c, [x for x in eligible_items if x.event_category == c], h, seed)
                )
            for p in pols:
                pol_groups.append(
                    self._summarize_group(p, [x for x in eligible_items if x.sentiment_label == p], h, seed)
                )
            for lo, hi in self.config.event_study.importance_buckets:
                b_name = f"{int(lo)}-{int(hi)}"
                b_rows = [x for x in eligible_items if lo <= x.importance_score <= hi]
                if b_rows:
                    imp_groups.append(self._summarize_group(b_name, b_rows, h, seed))
            for r in regs:
                reg_groups.append(
                    self._summarize_group(r, [x for x in eligible_items if x.market_regime_at_event == r], h, seed)
                )

        cat_groups = self._apply_bh(cat_groups)
        pol_groups = self._apply_bh(pol_groups)
        imp_groups = self._apply_bh(imp_groups)
        reg_groups = self._apply_bh(reg_groups)

        # Clean single-event vs overlap-inclusive sensitivity summary on primary 1D & 5D
        clean_1d = self._summarize_group("CLEAN_SINGLE_EVENT", clean_items, "1D", seed)
        all_1d = self._summarize_group("ALL_OVERLAP_INCLUSIVE", eligible_items, "1D", seed)
        clean_5d = self._summarize_group("CLEAN_SINGLE_EVENT", clean_items, "5D", seed)
        all_5d = self._summarize_group("ALL_OVERLAP_INCLUSIVE", eligible_items, "5D", seed)

        lims = list(manifest.limitations)
        if len(eligible_items) < self.config.event_study.min_category_sample_size:
            lims.append(
                f"LOW_OVERALL_SAMPLE: Total eligible events ({len(eligible_items)}) < recommended minimum {self.config.event_study.min_category_sample_size}."
            )
        if len(eligible_items) > len(clean_items):
            lims.append(
                f"OVERLAPPING_EVENTS: {len(eligible_items) - len(clean_items)} event(s) fall within +/-{self.config.event_study.overlap_window_sessions} sessions of same-company announcements."
            )
        lims.append("NOTE: Market-adjusted abnormal returns reflect post-disclosure co-movement, NOT causal proof.")

        res = EventStudyExperimentResult(
            study_id=study_id,
            dataset_id=manifest.dataset_id,
            dataset_hash=manifest.dataset_hash,
            universe_mode=universe_mode,
            start_date=manifest.start_date,
            end_date=manifest.end_date,
            benchmark=self.config.event_study.benchmark,
            eligibility_status=manifest.eligibility_status,
            is_survivorship_bias_free=manifest.is_survivorship_bias_free,
            total_events_analyzed=len(eligible_items),
            non_overlapping_events_count=len(clean_items),
            category_metrics=cat_groups,
            polarity_metrics=pol_groups,
            importance_bucket_metrics=imp_groups,
            regime_metrics=reg_groups,
            clean_vs_overlap_comparison={
                "1D_clean": clean_1d.model_dump(mode="json"),
                "1D_all": all_1d.model_dump(mode="json"),
                "5D_clean": clean_5d.model_dump(mode="json"),
                "5D_all": all_5d.model_dump(mode="json"),
            },
            limitations=lims,
            created_at_utc=now_utc,
        )
        if persist:
            self.repository.save_event_study(res)
        return res

