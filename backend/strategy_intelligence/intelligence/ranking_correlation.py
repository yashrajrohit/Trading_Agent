"""
Stage 4: Strategy Ranking, Synchronized Correlation, Clustering, Diversification
and Point-in-Time Regime Intelligence (PS-11).
Reuses PS-09 PortfolioRiskEstimator PSD/Correlation math, compute_risk_contributions,
and PS-02 MarketRegimeDetector.
"""

from datetime import datetime, timezone
import math
from typing import Any, Dict, List, Optional, Tuple
import uuid
import numpy as np
import pandas as pd

from backend.portfolio_construction.enums import CovarianceMethod, ReturnMethod
from backend.portfolio_construction.risk.covariance import PortfolioRiskEstimator
from backend.portfolio_construction.risk.risk_contribution import compute_risk_contributions
from backend.portfolio_construction.schemas import CovarianceMatrixResult
from backend.strategy_intelligence.adapters.platform_adapters import (
    PlatformDataAdapter,
    StrategyBacktestBundle,
)
from backend.strategy_intelligence.config import StrategyIntelligenceConfig
from backend.strategy_intelligence.enums import StrategyEligibilityState
from backend.strategy_intelligence.schemas import (
    RegimeIntelligenceReport,
    RegimePerformanceRow,
    StrategyCorrelationReport,
    StrategyEligibilityEvaluation,
    StrategyPairCorrelation,
    StrategyPerformanceSnapshot,
    StrategyRankingItem,
    StrategyRankingReport,
    StrategyScoreComponent,
)


class StrategyCorrelationEngine:
    """Computes synchronized Pearson/Spearman/rolling/stressed strategy correlations & diversification."""

    def __init__(self, config: Optional[StrategyIntelligenceConfig] = None):
        self.config = config or StrategyIntelligenceConfig()

    @staticmethod
    def build_synchronized_returns_df(
        snapshots: List[StrategyPerformanceSnapshot],
        as_of_date: str,
        lookback_sessions: Optional[int] = None,
    ) -> Tuple[pd.DataFrame, List[str], List[str]]:
        """
        Align strategy return series strictly on common NSE trading sessions `<= as_of_date`.
        Zero-trade / zero-variance streams are excluded cleanly rather than impersonating zero-risk hedges.
        """
        excluded: List[str] = []
        warnings: List[str] = []
        series_map: Dict[str, pd.Series] = {}

        for snap in snapshots:
            if not snap.daily_dates or not snap.daily_returns or len(snap.daily_dates) != len(snap.daily_returns):
                excluded.append(snap.strategy_id)
                warnings.append(f"MISSING_SERIES:{snap.strategy_id}")
                continue
            s = pd.Series(snap.daily_returns, index=[str(d)[:10] for d in snap.daily_dates], dtype=float)
            s = s[s.index <= str(as_of_date)[:10]].dropna()
            if lookback_sessions:
                s = s.tail(lookback_sessions)
            if len(s) < 5 or snap.total_trades == 0 or float(s.std(ddof=1)) < 1e-12:
                excluded.append(snap.strategy_id)
                warnings.append(f"ZERO_VARIANCE_OR_INACTIVE_EXCLUDED:{snap.strategy_id}")
                continue
            series_map[snap.strategy_id] = s

        if not series_map:
            return pd.DataFrame(), excluded, warnings

        # Inner join guarantees strictly aligned timestamps (never fill missing returns with 0)
        df = pd.DataFrame(series_map).sort_index().dropna(how="any")
        if lookback_sessions and len(df) > lookback_sessions:
            df = df.tail(lookback_sessions)
        return df, sorted(excluded), warnings

    @staticmethod
    def build_strategy_covariance(
        ret_df: pd.DataFrame, estimation_date: str, lookback_sessions: int
    ) -> CovarianceMatrixResult:
        if ret_df.empty or ret_df.shape[1] == 0 or len(ret_df) < 3:
            return CovarianceMatrixResult(
                estimation_date=estimation_date,
                symbols=list(ret_df.columns) if not ret_df.empty else [],
                return_method=ReturnMethod.SIMPLE,
                covariance_method=CovarianceMethod.SAMPLE,
                lookback_sessions=lookback_sessions,
                observations_used=len(ret_df),
                is_positive_semidefinite=False,
                warnings=["INSUFFICIENT_SYNCHRONIZED_OBSERVATIONS"],
            )
        sids = list(ret_df.columns)
        cov_raw = ret_df.cov(ddof=1).values * 252.0
        cov_raw = np.nan_to_num(cov_raw, nan=0.0)
        psd_cov, was_psd = PortfolioRiskEstimator._ensure_psd(cov_raw)
        corr_mat = PortfolioRiskEstimator._cov_to_corr(psd_cov)
        ann_vol = {sids[i]: round(float(np.sqrt(max(0.0, psd_cov[i, i]))) * 100.0, 2) for i in range(len(sids))}
        return CovarianceMatrixResult(
            estimation_date=estimation_date,
            symbols=sids,
            return_method=ReturnMethod.SIMPLE,
            covariance_method=CovarianceMethod.SAMPLE,
            lookback_sessions=lookback_sessions,
            observations_used=len(ret_df),
            is_positive_semidefinite=was_psd,
            annualized_volatility_by_symbol=ann_vol,
            covariance_matrix=psd_cov.tolist(),
            correlation_matrix=corr_mat.tolist(),
            warnings=[] if was_psd else ["EIGENVALUE_PSD_CLIPPED"],
        )

    def analyze(
        self,
        snapshots: List[StrategyPerformanceSnapshot],
        as_of_date: str,
        lookback_sessions: int = 120,
        weights: Optional[Dict[str, float]] = None,
    ) -> StrategyCorrelationReport:
        corr_id = f"PS11COR_{uuid.uuid4().hex[:10].upper()}"
        ret_df, excluded, warns = self.build_synchronized_returns_df(snapshots, as_of_date, lookback_sessions)

        if ret_df.empty or ret_df.shape[1] < 2 or len(ret_df) < 5:
            return StrategyCorrelationReport(
                correlation_id=corr_id,
                as_of_date=as_of_date,
                lookback_sessions=lookback_sessions,
                strategy_ids=list(ret_df.columns) if not ret_df.empty else [],
                excluded_inactive_strategies=excluded,
                warnings=warns + ["INSUFFICIENT_ACTIVE_STRATEGIES_FOR_CORRELATION"],
                created_at_utc=datetime.now(timezone.utc).isoformat(),
            )

        sids = list(ret_df.columns)
        cov_res = self.build_strategy_covariance(ret_df, as_of_date, lookback_sessions)
        warns.extend(cov_res.warnings)

        pearson_df = ret_df.corr(method="pearson")
        spearman_df = ret_df.corr(method="spearman")

        # Equal-weight benchmark series to identify drawdown/stress sessions (bottom quartile)
        ew_series = ret_df.mean(axis=1)
        stress_thresh = float(np.percentile(ew_series.values, 25))
        stress_df = ret_df[ew_series <= stress_thresh]
        calm_df = ret_df[ew_series > stress_thresh]

        pair_details: List[StrategyPairCorrelation] = []
        adj: Dict[int, List[int]] = {i: [] for i in range(len(sids))}
        hi_th = self.config.adaptive.high_correlation_penalty_threshold
        breakdown_detected = False

        for i in range(len(sids)):
            for j in range(i + 1, len(sids)):
                sa, sb = sids[i], sids[j]
                p_val = float(pearson_df.iloc[i, j]) if not np.isnan(pearson_df.iloc[i, j]) else None
                sp_val = float(spearman_df.iloc[i, j]) if not np.isnan(spearman_df.iloc[i, j]) else None

                roll_std = None
                if len(ret_df) >= 25:
                    rc = ret_df[sa].rolling(20).corr(ret_df[sb]).dropna()
                    if len(rc) >= 2:
                        roll_std = round(float(rc.std(ddof=1)), 4)

                s_corr = None
                if len(stress_df) >= 5 and float(stress_df[sa].std(ddof=1)) > 1e-12 and float(stress_df[sb].std(ddof=1)) > 1e-12:
                    sc = stress_df[sa].corr(stress_df[sb])
                    if not np.isnan(sc):
                        s_corr = round(float(sc), 4)
                c_corr = None
                if len(calm_df) >= 5 and float(calm_df[sa].std(ddof=1)) > 1e-12 and float(calm_df[sb].std(ddof=1)) > 1e-12:
                    cc = calm_df[sa].corr(calm_df[sb])
                    if not np.isnan(cc):
                        c_corr = float(cc)

                p_warn = None
                if p_val is not None and p_val >= hi_th:
                    adj[i].append(j)
                    adj[j].append(i)
                    p_warn = f"HIGH_CORRELATION:{p_val:.2f}>={hi_th:.2f}"
                if s_corr is not None and c_corr is not None and (s_corr - c_corr) >= 0.15 and s_corr >= 0.60:
                    breakdown_detected = True
                    p_warn = (p_warn + "; " if p_warn else "") + f"STRESS_CORR_SPIKE:{c_corr:.2f}->{s_corr:.2f}"

                pair_details.append(
                    StrategyPairCorrelation(
                        strategy_a=sa,
                        strategy_b=sb,
                        pearson_corr=round(p_val, 4) if p_val is not None else None,
                        spearman_corr=round(sp_val, 4) if sp_val is not None else None,
                        rolling_corr_std=roll_std,
                        stress_corr=s_corr,
                        overlap_sessions=len(ret_df),
                        warning=p_warn,
                    )
                )

        # Connected correlation clusters
        visited = set()
        clusters: List[List[str]] = []
        for i in range(len(sids)):
            if i in visited or not adj[i]:
                continue
            stack = [i]
            comp = []
            while stack:
                node = stack.pop()
                if node in visited:
                    continue
                visited.add(node)
                comp.append(sids[node])
                stack.extend(adj[node])
            if len(comp) >= 2:
                clusters.append(sorted(comp))

        w_map = weights or {s: 1.0 / len(sids) for s in sids}
        w_vec = np.array([max(0.0, float(w_map.get(s, 0.0))) for s in sids], dtype=float)
        w_sum = float(w_vec.sum())
        w_norm = (w_vec / w_sum) if w_sum > 0 else np.ones(len(sids)) / len(sids)
        eff_n = round(float(1.0 / max(1e-12, float(np.sum(w_norm ** 2)))), 3)

        port_vol, div_ratio, rc_items, rc_warns = compute_risk_contributions(
            {sids[i]: float(w_norm[i]) for i in range(len(sids))}, cov_res
        )
        warns.extend(rc_warns)
        mrc_map = {it.symbol: it.pct_of_total_risk for it in rc_items}

        p_mat = [[(round(float(pearson_df.iloc[r, c]), 4) if not np.isnan(pearson_df.iloc[r, c]) else None) for c in range(len(sids))] for r in range(len(sids))]
        sp_mat = [[(round(float(spearman_df.iloc[r, c]), 4) if not np.isnan(spearman_df.iloc[r, c]) else None) for c in range(len(sids))] for r in range(len(sids))]

        return StrategyCorrelationReport(
            correlation_id=corr_id,
            as_of_date=as_of_date,
            lookback_sessions=lookback_sessions,
            strategy_ids=sids,
            excluded_inactive_strategies=excluded,
            pearson_matrix=p_mat,
            spearman_matrix=sp_mat,
            pair_details=pair_details,
            highly_correlated_clusters=clusters,
            effective_num_strategies=eff_n,
            diversification_ratio=div_ratio,
            portfolio_volatility_pct=port_vol,
            marginal_risk_contributions=mrc_map,
            diversification_breakdown_detected=breakdown_detected,
            warnings=warns,
            created_at_utc=datetime.now(timezone.utc).isoformat(),
        )


class StrategyRankingEngine:
    """Scores and ranks strategies transparently without fabricating missing evidence."""

    def __init__(self, config: Optional[StrategyIntelligenceConfig] = None):
        self.config = config or StrategyIntelligenceConfig()

    @staticmethod
    def _clip_norm(val: Optional[float], lo: float, hi: float) -> Optional[float]:
        if val is None or math.isnan(val):
            return None
        if hi <= lo:
            return 50.0
        scaled = 100.0 * (val - lo) / (hi - lo)
        return round(float(max(0.0, min(100.0, scaled))), 2)

    def rank_strategies(
        self,
        as_of_date: str,
        snapshots: List[StrategyPerformanceSnapshot],
        eligibilities: Dict[str, StrategyEligibilityEvaluation],
        ps07_map: Dict[str, Dict[str, Any]],
        corr_report: StrategyCorrelationReport,
    ) -> StrategyRankingReport:
        w = self.config.scoring_weights
        items: List[StrategyRankingItem] = []

        # Mean pairwise correlation penalty per active strategy
        mean_corr_by_sid: Dict[str, float] = {}
        for sid in corr_report.strategy_ids:
            vals = [
                p.pearson_corr
                for p in corr_report.pair_details
                if (p.strategy_a == sid or p.strategy_b == sid) and p.pearson_corr is not None
            ]
            if vals:
                mean_corr_by_sid[sid] = sum(vals) / len(vals)

        for snap in snapshots:
            sid = snap.strategy_id
            ev = eligibilities.get(sid)
            el_state = ev.eligibility_status if ev else StrategyEligibilityState.INSUFFICIENT_EVIDENCE
            ps07 = ps07_map.get(sid, {})
            miss_w: List[str] = []
            risk_w: List[str] = []
            cost_w: List[str] = []

            if snap.total_trades == 0:
                items.append(
                    StrategyRankingItem(
                        rank=0,
                        strategy_id=sid,
                        total_score=0.0,
                        eligibility_status=el_state,
                        confidence_classification="INSUFFICIENT",
                        missing_data_warnings=["ZERO_TRADES_EXECUTED"],
                        risk_warnings=["INACTIVE_ZERO_SIGNAL_HISTORY"],
                    )
                )
                continue

            # 1. OOS Performance (Sharpe/net) - never substitute positive on missing!
            oos_raw = snap.oos_sharpe if snap.oos_sharpe is not None else snap.sharpe_ratio
            oos_norm = self._clip_norm(oos_raw, -3.0, 2.0)

            # 2. Statistical Confidence (from PS-07)
            stat_cls = ps07.get("statistical_classifications") or []
            if not stat_cls:
                stat_norm = None
                miss_w.append("MISSING_PS07_STATISTICAL_VALIDATION")
            else:
                tag = stat_cls[-1]
                stat_norm = 80.0 if tag == "STATISTICALLY_CREDIBLE" else (45.0 if tag == "WEAK_EVIDENCE" else 15.0)

            # 3. Robustness (from PS-07)
            rob_cls = ps07.get("robustness_classifications") or []
            if not rob_cls:
                rob_norm = None
                miss_w.append("MISSING_PS07_ROBUSTNESS_TEST")
            else:
                rtag = rob_cls[-1]
                rob_norm = 85.0 if rtag == "ROBUST" else (50.0 if rtag == "MODERATE" else 15.0)

            # 4. Walk-Forward Consistency
            if snap.walk_forward_consistency_pct is not None:
                wf_norm = self._clip_norm(snap.walk_forward_consistency_pct, 0.0, 100.0)
            elif snap.persistence_score is not None:
                wf_norm = round(snap.persistence_score * 100.0, 2)
                miss_w.append("PS07_WF_MISSING_USING_ROLLING_PERSISTENCE")
            else:
                wf_norm = None
                miss_w.append("MISSING_WALK_FORWARD_CONSISTENCY")

            # 5. Execution-Cost Viability
            cs = snap.cost_sensitivity
            if cs is None:
                cost_norm = None
                miss_w.append("MISSING_COST_SENSITIVITY")
            else:
                cost_norm = self._clip_norm(cs.net_return_1x_pct, -15.0, 15.0)
                if cs.net_return_1x_pct <= 0:
                    cost_w.append(f"NEGATIVE_NET_RETURN_AFTER_COSTS:{cs.net_return_1x_pct:.2f}%")
                elif cs.cost_sensitive:
                    cost_w.append("HIGH_COST_SENSITIVITY")

            # 6. Risk Stability (Max Drawdown)
            risk_norm = self._clip_norm(-(snap.max_drawdown_pct or 0.0), -25.0, 0.0) if snap.max_drawdown_pct is not None else None
            if (snap.max_drawdown_pct or 0.0) > 10.0:
                risk_w.append(f"ELEVATED_MAX_DRAWDOWN:{snap.max_drawdown_pct:.2f}%")

            # 7. Diversification Benefit (1 - mean corr)
            mc = mean_corr_by_sid.get(sid)
            div_norm = self._clip_norm(1.0 - mc, 0.0, 1.5) if mc is not None else None
            if mc is None:
                miss_w.append("MISSING_PAIRWISE_CORRELATION")

            # 8. Capacity / Liquidity proxy (sample trades + exposure sanity)
            cap_norm = self._clip_norm(min(snap.total_trades, 100), 0.0, 100.0)
            if snap.total_trades < 30:
                risk_w.append(f"SMALL_SAMPLE_TRADES:{snap.total_trades}<30")

            # 9. Data Quality
            dq_norm = 75.0 if snap.trading_sessions >= 60 else 50.0

            factor_specs = [
                ("oos_performance", w.oos_performance, oos_raw, oos_norm),
                ("statistical_confidence", w.statistical_confidence, None, stat_norm),
                ("robustness", w.robustness, None, rob_norm),
                ("walk_forward_consistency", w.walk_forward_consistency, snap.walk_forward_consistency_pct, wf_norm),
                ("execution_cost_viability", w.execution_cost_viability, cs.net_return_1x_pct if cs else None, cost_norm),
                ("risk_stability", w.risk_stability, snap.max_drawdown_pct, risk_norm),
                ("diversification_benefit", w.diversification_benefit, mc, div_norm),
                ("capacity", w.capacity, float(snap.total_trades), cap_norm),
                ("data_quality", w.data_quality, float(snap.trading_sessions), dq_norm),
            ]
            comps: List[StrategyScoreComponent] = []
            tot_score = 0.0
            for fname, wt, raw_v, norm_v in factor_specs:
                contrib = round(wt * norm_v, 3) if norm_v is not None else 0.0
                tot_score += contrib
                comps.append(
                    StrategyScoreComponent(
                        factor=fname,
                        weight=wt,
                        raw_value=round(float(raw_v), 3) if raw_v is not None else None,
                        normalized_score=norm_v,
                        weighted_contribution=contrib,
                        is_missing=(norm_v is None),
                        note="Missing evidence (0 weight contribution; NOT substituted upward)." if norm_v is None else "",
                    )
                )

            if (snap.net_return_pct or 0.0) <= 0:
                risk_w.append(f"NEGATIVE_STRATEGY_RETURN:{snap.net_return_pct:.2f}%")

            conf = "MODERATE" if (not miss_w and snap.total_trades >= 30) else ("LOW" if snap.total_trades >= 20 else "INSUFFICIENT")
            items.append(
                StrategyRankingItem(
                    rank=0,
                    strategy_id=sid,
                    total_score=round(tot_score, 2),
                    eligibility_status=el_state,
                    confidence_classification=conf,
                    diversification_contribution=round(1.0 - mc, 3) if mc is not None else None,
                    components=comps,
                    missing_data_warnings=miss_w,
                    risk_warnings=risk_w,
                    cost_warnings=cost_w,
                )
            )

        items.sort(key=lambda x: (x.total_score, x.strategy_id), reverse=True)
        for idx, it in enumerate(items, start=1):
            it.rank = idx

        return StrategyRankingReport(
            ranking_id=f"PS11RNK_{uuid.uuid4().hex[:10].upper()}",
            as_of_date=as_of_date,
            weights_version=w.weights_version,
            rankings=items,
            config_hash=self.config.compute_hash(),
            created_at_utc=datetime.now(timezone.utc).isoformat(),
        )


class StrategyRegimeAnalyzer:
    """Evaluates point-in-time market regime and per-regime strategy performance cleanly."""

    def __init__(
        self,
        config: Optional[StrategyIntelligenceConfig] = None,
        adapter: Optional[PlatformDataAdapter] = None,
    ):
        self.config = config or StrategyIntelligenceConfig()
        self.adapter = adapter or PlatformDataAdapter(config=self.config)

    def analyze(
        self,
        as_of_date: str,
        bundles: Dict[str, StrategyBacktestBundle],
    ) -> RegimeIntelligenceReport:
        cur_regime, strength, explanation = self.adapter.detect_point_in_time_regime(as_of_date)
        rows: List[RegimePerformanceRow] = []
        reg_elig: Dict[str, List[str]] = {}
        reg_map: Dict[str, List[Tuple[str, float]]] = {}

        for sid in sorted(bundles.keys()):
            b = bundles[sid]
            for rb in b.regime_breakdowns:
                rname = str(rb.get("regime", "UNKNOWN"))
                tr_c = int(rb.get("total_trades", 0))
                net = float(rb.get("net_pnl", 0.0))
                rows.append(
                    RegimePerformanceRow(
                        strategy_id=sid,
                        regime=rname,
                        trades=tr_c,
                        win_rate_pct=rb.get("win_rate_pct"),
                        net_pnl_inr=round(net, 2),
                        expectancy_inr=rb.get("expectancy"),
                        profit_factor=rb.get("profit_factor"),
                    )
                )
                reg_map.setdefault(rname, []).append((sid, net))

        for rname, pairs in sorted(reg_map.items()):
            pos = [sid for sid, net in pairs if net > 0]
            reg_elig[rname] = pos if pos else [sid for sid, _ in pairs]

        return RegimeIntelligenceReport(
            report_id=f"PS11REG_{uuid.uuid4().hex[:10].upper()}",
            as_of_date=as_of_date,
            current_regime=cur_regime,
            regime_evidence_strength=round(strength, 3),
            regime_explanation=explanation,
            performance_by_regime=rows,
            regime_conditioned_eligibility=reg_elig,
            transition_uncertainty_notes=[
                "Regime transitions suffer delayed classification lag under moving-average/volatility indicators; avoid abrupt 0%->100% strategy rotations.",
                "StrategyConfig restricts mean_reversion outside SIDEWAYS regimes, causing 0-trade inactivity in persistent BULLISH/MIXED windows.",
            ],
            created_at_utc=datetime.now(timezone.utc).isoformat(),
        )

