"""
Slippage Analysis Engine for PS-10 (Phase 4).
Separately summarizes OBSERVED_PAPER_EXECUTION vs SIMULATED fills vs EOD_ESTIMATE
across symbol, order type, and strategy without conflating paper/backtest simulation
with live exchange microstructure execution.
"""

from datetime import datetime, timezone
import statistics
from typing import Dict, List, Optional
import uuid
import numpy as np

from backend.execution_research.config import ExecutionResearchConfig
from backend.execution_research.enums import EvidenceSourceType
from backend.execution_research.schemas import (
    NormalizedExecutionOrder,
    SlippageAnalysisReport,
    SlippageSummaryGroup,
)


class SlippageAnalyzer:
    """Computes distribution & group breakdowns of execution slippage with strict provenance."""

    def __init__(self, config: Optional[ExecutionResearchConfig] = None):
        self.config = config or ExecutionResearchConfig()

    @staticmethod
    def _summarize_group(group_key: str, orders: List[NormalizedExecutionOrder], prov: EvidenceSourceType) -> SlippageSummaryGroup:
        bps_vals: List[float] = []
        slip_inr = 0.0
        for o in orders:
            for f in o.fills:
                if f.slippage_bps is not None:
                    bps_vals.append(float(f.slippage_bps))
                slip_inr += abs(float(f.slippage_amount or 0.0))

        if not bps_vals:
            return SlippageSummaryGroup(group_key=group_key, count=len(orders), provenance=prov)

        arr = np.array(bps_vals, dtype=float)
        adv_cnt = sum(1 for x in bps_vals if x > 0)
        fav_cnt = sum(1 for x in bps_vals if x < 0)
        n = len(bps_vals)
        return SlippageSummaryGroup(
            group_key=group_key,
            count=n,
            mean_bps=round(float(np.mean(arr)), 2),
            median_bps=round(float(statistics.median(bps_vals)), 2),
            p75_bps=round(float(np.percentile(arr, 75)), 2),
            p95_bps=round(float(np.percentile(arr, 95)), 2),
            adverse_pct=round(100.0 * adv_cnt / n, 2),
            favorable_pct=round(100.0 * fav_cnt / n, 2),
            total_slippage_inr=round(slip_inr, 2),
            provenance=prov,
        )

    def analyze(
        self,
        orders: List[NormalizedExecutionOrder],
        eod_impact_bps_samples: Optional[List[float]] = None,
    ) -> SlippageAnalysisReport:
        obs_orders = [o for o in orders if o.provenance == EvidenceSourceType.OBSERVED_PAPER_EXECUTION and o.fills]
        sim_orders = [o for o in orders if o.provenance == EvidenceSourceType.SIMULATED and o.fills]

        def _mean_bps(lst: List[NormalizedExecutionOrder]) -> Optional[float]:
            vals = [float(f.slippage_bps) for o in lst for f in o.fills if f.slippage_bps is not None]
            return round(sum(vals) / len(vals), 2) if vals else None

        by_sym_map: Dict[str, List[NormalizedExecutionOrder]] = {}
        by_type_map: Dict[str, List[NormalizedExecutionOrder]] = {}
        by_strat_map: Dict[str, List[NormalizedExecutionOrder]] = {}
        for o in orders:
            if not o.fills:
                continue
            by_sym_map.setdefault(o.symbol, []).append(o)
            by_type_map.setdefault(o.order_type, []).append(o)
            by_strat_map.setdefault(o.strategy_id, []).append(o)

        def _prov_for(lst: List[NormalizedExecutionOrder]) -> EvidenceSourceType:
            provs = {o.provenance for o in lst}
            return next(iter(provs)) if len(provs) == 1 else EvidenceSourceType.SIMULATED

        by_sym = sorted(
            [self._summarize_group(k, v, _prov_for(v)) for k, v in by_sym_map.items()],
            key=lambda g: g.total_slippage_inr,
            reverse=True,
        )[:25]
        by_type = [self._summarize_group(k, v, _prov_for(v)) for k, v in sorted(by_type_map.items())]
        by_strat = [self._summarize_group(k, v, _prov_for(v)) for k, v in sorted(by_strat_map.items())]

        eod_mean = (
            round(sum(eod_impact_bps_samples) / len(eod_impact_bps_samples), 2)
            if eod_impact_bps_samples
            else None
        )

        notes = [
            "Observed paper slippage comes from MockBroker fills (deterministic SlippageConfig), NOT live NSE exchange execution.",
            "True bid-ask spread / order-book slippage is UNAVAILABLE without L1/L2 intraday market data.",
        ]
        return SlippageAnalysisReport(
            analysis_id=f"PS10SLP_{uuid.uuid4().hex[:10].upper()}",
            sample_count=sum(len(o.fills) for o in orders),
            configured_baseline_bps=float(self.config.slippage.fixed_bps),
            observed_paper_mean_bps=_mean_bps(obs_orders),
            simulated_mean_bps=_mean_bps(sim_orders),
            eod_model_mean_bps=eod_mean,
            by_symbol=by_sym,
            by_order_type=by_type,
            by_strategy=by_strat,
            notes=notes,
            created_at_utc=datetime.now(timezone.utc).isoformat(),
        )

