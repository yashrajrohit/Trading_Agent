"""
Pairwise Correlation, Cluster Detection & Sector Correlation Analyzer for PS-09.
"""

from typing import Dict, List, Optional
import numpy as np

from backend.portfolio_construction.config import PortfolioConstructionConfig
from backend.portfolio_construction.schemas import (
    CorrelationAnalysisReport,
    CorrelationPairWarning,
    CovarianceMatrixResult,
    PortfolioCandidate,
)


class CorrelationAnalyzer:
    """Identifies highly correlated stock pairs, connected clusters, and sector overlap."""

    def __init__(self, config: Optional[PortfolioConstructionConfig] = None):
        self.config = config or PortfolioConstructionConfig()

    def analyze(
        self,
        cov_res: CovarianceMatrixResult,
        candidates: Optional[List[PortfolioCandidate]] = None,
    ) -> CorrelationAnalysisReport:
        syms = cov_res.symbols
        corr = np.array(cov_res.correlation_matrix, dtype=float)
        if not syms or corr.size == 0:
            return CorrelationAnalysisReport(
                estimation_date=cov_res.estimation_date,
                symbols=syms,
                warnings=list(cov_res.warnings) + ["EMPTY_CORRELATION_MATRIX"],
            )

        hi_th = self.config.risk_estimation.high_correlation_warning
        vhi_th = self.config.risk_estimation.very_high_correlation_warning
        pair_warnings: List[CorrelationPairWarning] = []
        all_off_diag: List[float] = []
        adj: Dict[int, List[int]] = {i: [] for i in range(len(syms))}

        for i in range(len(syms)):
            for j in range(i + 1, len(syms)):
                c = float(corr[i, j])
                all_off_diag.append(c)
                if c >= vhi_th:
                    pair_warnings.append(
                        CorrelationPairWarning(
                            symbol_a=syms[i],
                            symbol_b=syms[j],
                            correlation=round(c, 4),
                            severity="VERY_HIGH_CORRELATION_WARNING",
                        )
                    )
                    adj[i].append(j)
                    adj[j].append(i)
                elif c >= hi_th:
                    pair_warnings.append(
                        CorrelationPairWarning(
                            symbol_a=syms[i],
                            symbol_b=syms[j],
                            correlation=round(c, 4),
                            severity="HIGH_CORRELATION_WARNING",
                        )
                    )
                    adj[i].append(j)
                    adj[j].append(i)

        pair_warnings.sort(key=lambda x: x.correlation, reverse=True)

        # Connected components among highly correlated stocks
        visited = set()
        clusters: List[List[str]] = []
        for i in range(len(syms)):
            if i in visited or not adj[i]:
                continue
            comp = []
            stack = [i]
            while stack:
                cur = stack.pop()
                if cur in visited:
                    continue
                visited.add(cur)
                comp.append(syms[cur])
                for nxt in adj[cur]:
                    if nxt not in visited:
                        stack.append(nxt)
            if len(comp) > 1:
                clusters.append(sorted(comp))

        # Industry/sector average correlation inspection when metadata provided
        sec_warnings: List[str] = []
        if candidates:
            group_map: Dict[str, List[int]] = {}
            sym_idx = {s: idx for idx, s in enumerate(syms)}
            for cand in candidates:
                idx = sym_idx.get(cand.symbol.upper())
                if idx is None:
                    continue
                gk = cand.industry or cand.sector or "UNKNOWN"
                group_map.setdefault(gk, []).append(idx)
            for gk, idxs in group_map.items():
                if len(idxs) >= 2:
                    vals = [float(corr[a, b]) for i_a, a in enumerate(idxs) for b in idxs[i_a + 1 :]]
                    if vals:
                        avg_c = sum(vals) / len(vals)
                        if avg_c >= hi_th:
                            sec_warnings.append(f"{gk}: mean intra-group correlation={avg_c:.3f} >= {hi_th:.2f}")

        mean_pw = round(sum(all_off_diag) / len(all_off_diag), 4) if all_off_diag else None
        return CorrelationAnalysisReport(
            estimation_date=cov_res.estimation_date,
            symbols=syms,
            correlation_matrix=cov_res.correlation_matrix,
            highest_correlated_pairs=pair_warnings[:25],
            highly_correlated_clusters=clusters,
            mean_pairwise_correlation=mean_pw,
            sector_correlation_warnings=sec_warnings,
            warnings=list(cov_res.warnings),
        )

