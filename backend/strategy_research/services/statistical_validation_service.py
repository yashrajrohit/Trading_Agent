"""
Statistical Validation Engine for PS-07 Strategy Research.
Computes trade-level expectancy intervals using both seeded IID Bootstrap and
dependence-aware Circular Block Bootstrap, binomial Wilson uncertainty intervals,
multiple-testing bias disclosure, and honest classification labels.
"""

import math
import statistics
import uuid
from typing import List, Optional, Tuple

from backend.strategy_research.config import StrategyResearchConfig
from backend.strategy_research.enums import StatisticalClassification
from backend.strategy_research.repositories.research_repository import ResearchRepository
from backend.strategy_research.schemas import StatisticalValidationResult
from backend.strategy_research.utils.hashing import deterministic_rng
from backend.utils.helpers import get_current_ist_time


class StatisticalValidationService:
    """Evaluates statistical uncertainty and overfitting risk without overclaiming significance."""

    def __init__(
        self,
        config: Optional[StrategyResearchConfig] = None,
        repository: Optional[ResearchRepository] = None,
    ):
        self.config = config or StrategyResearchConfig()
        self.repository = repository or ResearchRepository()

    @staticmethod
    def _wilson_ci(wins: int, n: int, z: float = 1.96) -> Tuple[Optional[float], Optional[float]]:
        if n <= 0:
            return None, None
        p = wins / n
        denom = 1.0 + (z * z) / n
        center = (p + (z * z) / (2.0 * n)) / denom
        half = (z * math.sqrt((p * (1.0 - p) + (z * z) / (4.0 * n)) / n)) / denom
        return round(max(0.0, center - half) * 100.0, 2), round(min(1.0, center + half) * 100.0, 2)

    @staticmethod
    def _percentile(sorted_vals: List[float], q: float) -> float:
        if not sorted_vals:
            return 0.0
        idx = q * (len(sorted_vals) - 1)
        lo = int(math.floor(idx))
        hi = min(len(sorted_vals) - 1, lo + 1)
        frac = idx - lo
        return sorted_vals[lo] * (1.0 - frac) + sorted_vals[hi] * frac

    def validate_trade_pnls(
        self,
        experiment_id: str,
        run_id: str,
        strategy_id: str,
        trade_pnls: List[float],
        candidates_tested: int = 1,
        strategy_versions_evaluated: int = 1,
        is_out_of_sample: bool = False,
        seed: Optional[int] = None,
        persist: bool = True,
    ) -> StatisticalValidationResult:
        cfg = self.config.statistical_validation
        b_seed = seed if seed is not None else self.config.experiments.default_random_seed
        b_samples = cfg.bootstrap_samples
        alpha = 1.0 - cfg.confidence_level
        n = len(trade_pnls)
        val_id = f"STAT_{uuid.uuid4().hex[:10].upper()}"
        warnings: List[str] = []

        if n == 0:
            res = StatisticalValidationResult(
                validation_id=val_id,
                experiment_id=experiment_id,
                run_id=run_id,
                strategy_id=strategy_id,
                classification=StatisticalClassification.INSUFFICIENT_SAMPLE,
                sample_trades=0,
                confidence_level=cfg.confidence_level,
                bootstrap_samples=b_samples,
                bootstrap_seed=b_seed,
                candidates_tested_in_search=candidates_tested,
                strategy_versions_evaluated=strategy_versions_evaluated,
                deflated_sharpe_note="Zero trades; statistical validation undefined.",
                warnings=["Zero completed trades supplied."],
            )
            if persist:
                self.repository.save_statistical_validation(res, get_current_ist_time().isoformat())
            return res

        mean_pnl = round(sum(trade_pnls) / n, 2)
        median_pnl = round(statistics.median(trade_pnls), 2)
        std_pnl = round(statistics.stdev(trade_pnls), 2) if n > 1 else 0.0
        wins = sum(1 for x in trade_pnls if x > 0)
        wr_lo, wr_hi = self._wilson_ci(wins, n)

        # Seeded IID Bootstrap + Dependence-Aware Circular Block Bootstrap
        rng = deterministic_rng(b_seed)
        iid_means: List[float] = []
        blk_means: List[float] = []
        blk_len = min(cfg.block_size, n)
        num_blocks = max(1, math.ceil(n / blk_len))

        for _ in range(b_samples):
            # IID draw
            sample_iid = [trade_pnls[rng.randrange(n)] for _ in range(n)]
            iid_means.append(sum(sample_iid) / n)

            # Circular block draw preserving sequential autocorrelation/regime clustering
            sample_blk: List[float] = []
            for _ in range(num_blocks):
                start_i = rng.randrange(n)
                for offset in range(blk_len):
                    sample_blk.append(trade_pnls[(start_i + offset) % n])
                    if len(sample_blk) >= n:
                        break
                if len(sample_blk) >= n:
                    break
            blk_means.append(sum(sample_blk) / n)

        iid_means.sort()
        blk_means.sort()
        ci_lo = round(self._percentile(iid_means, alpha / 2.0), 2)
        ci_hi = round(self._percentile(iid_means, 1.0 - alpha / 2.0), 2)
        blk_lo = round(self._percentile(blk_means, alpha / 2.0), 2)
        blk_hi = round(self._percentile(blk_means, 1.0 - alpha / 2.0), 2)

        if n < cfg.minimum_trade_count:
            warnings.append(f"Sample size n={n} < minimum recommended threshold {cfg.minimum_trade_count}.")
        if candidates_tested > 1:
            warnings.append(
                f"Multiple testing exposure: {candidates_tested} candidate sets searched; "
                "unadjusted p-values/CIs understate false discovery probability."
            )
        if blk_lo <= 0 < ci_lo:
            warnings.append("Dependence caution: IID CI excluded zero while circular block CI crossed zero.")

        dsr_note = (
            f"Multiple-testing penalty noted (M={candidates_tested} candidates across "
            f"{strategy_versions_evaluated} version(s)); Deflated Sharpe requires >=30 independent return periods."
            if n < 30
            else f"Evaluated across M={candidates_tested} candidates and block_size={blk_len} to account for trade dependence."
        )

        # Conservative classification
        if n < cfg.minimum_trade_count:
            if mean_pnl < 0:
                cls = StatisticalClassification.NEGATIVE_EXPECTANCY
            else:
                cls = StatisticalClassification.INSUFFICIENT_SAMPLE
        elif mean_pnl <= 0:
            cls = StatisticalClassification.NEGATIVE_EXPECTANCY
        elif is_out_of_sample and blk_lo > 0:
            cls = StatisticalClassification.OOS_EVIDENCE_SUPPORTED
        elif ci_lo > 0 and blk_lo <= 0:
            cls = StatisticalClassification.REQUIRES_MORE_VALIDATION
        elif ci_hi > 0:
            cls = StatisticalClassification.POSITIVE_BUT_UNCERTAIN
        else:
            cls = StatisticalClassification.INCONCLUSIVE

        res = StatisticalValidationResult(
            validation_id=val_id,
            experiment_id=experiment_id,
            run_id=run_id,
            strategy_id=strategy_id,
            classification=cls,
            sample_trades=n,
            mean_expectancy_inr=mean_pnl,
            median_expectancy_inr=median_pnl,
            std_trade_pnl_inr=std_pnl,
            confidence_level=cfg.confidence_level,
            bootstrap_samples=b_samples,
            bootstrap_seed=b_seed,
            ci_lower_mean_pnl_inr=ci_lo,
            ci_upper_mean_pnl_inr=ci_hi,
            block_ci_lower_mean_pnl_inr=blk_lo,
            block_ci_upper_mean_pnl_inr=blk_hi,
            win_rate_ci_lower_pct=wr_lo,
            win_rate_ci_upper_pct=wr_hi,
            candidates_tested_in_search=candidates_tested,
            strategy_versions_evaluated=strategy_versions_evaluated,
            deflated_sharpe_note=dsr_note,
            warnings=warnings,
        )
        if persist:
            self.repository.save_statistical_validation(res, get_current_ist_time().isoformat())
        return res

