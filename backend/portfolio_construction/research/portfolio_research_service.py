"""
Isolated Portfolio Research, Chronological Walk-Forward, Holdout & Robustness Engine (PS-09 Phase 10).
Compares Equal Weight, Volatility-Adjusted, Risk Parity, Mean Variance, Maximum Diversification,
and Constrained Risk Budgeting under identical dates, candidates, capital, costs & constraints.
Never fabricates alpha; never mutates PS-02 backtest_runs or PS-03 paper accounts.
"""

from datetime import datetime, timezone
import math
from typing import Dict, List, Optional, Tuple
import uuid
import numpy as np
import pandas as pd

from backend.backtesting.data.historical_calendar import HistoricalCalendar
from backend.backtesting.data.historical_universe import HistoricalUniverseProvider
from backend.data_engine.data_service import MarketDataService
from backend.portfolio_construction.candidates.candidate_adapter import CandidateAdapter
from backend.portfolio_construction.candidates.candidate_aggregator import CandidateAggregator
from backend.portfolio_construction.config import PortfolioConstructionConfig
from backend.portfolio_construction.enums import (
    CandidateEligibilityStatus,
    CandidateSourceType,
    CovarianceMethod,
    OptimizerType,
    RebalanceMode,
)
from backend.portfolio_construction.hashing import canonical_hash
from backend.portfolio_construction.optimization.optimizer_registry import OptimizerRegistry
from backend.portfolio_construction.ranking.signal_ranker import SignalRanker
from backend.portfolio_construction.rebalancing.rebalance_engine import PortfolioRebalanceEngine
from backend.portfolio_construction.risk.covariance import PortfolioRiskEstimator
from backend.portfolio_construction.schemas import (
    PortfolioCandidate,
    PortfolioResearchComparison,
    PortfolioResearchFoldResult,
    PortfolioResearchMetrics,
    PortfolioRobustnessResult,
    PortfolioRobustnessScenario,
    PortfolioWalkForwardResult,
)
from backend.strategy_research.services.walk_forward_service import WalkForwardResearchService


ALL_ALLOCATORS: List[OptimizerType] = [
    OptimizerType.EQUAL_WEIGHT,
    OptimizerType.VOLATILITY_ADJUSTED,
    OptimizerType.RISK_PARITY,
    OptimizerType.MEAN_VARIANCE,
    OptimizerType.MAXIMUM_DIVERSIFICATION,
    OptimizerType.CONSTRAINED_RISK_BUDGETING,
]


class PortfolioResearchService:
    """Runs leak-free multi-allocator comparisons, chronological walk-forward & robustness tests."""

    def __init__(
        self,
        config: Optional[PortfolioConstructionConfig] = None,
        market_data_service: Optional[MarketDataService] = None,
    ):
        self.config = config or PortfolioConstructionConfig()
        self.mds = market_data_service or MarketDataService(active_universe=self.config.universe)
        self.adapter = CandidateAdapter(market_data_service=self.mds)

    def _preload_universe_data(
        self,
        start_date: str,
        end_date: str,
        symbols: Optional[List[str]] = None,
    ) -> Tuple[List[str], Dict[str, pd.DataFrame], pd.DataFrame, List[str], bool]:
        pit = HistoricalUniverseProvider(universe=self.config.universe, market_data_service=self.mds)
        if symbols:
            cand_syms = sorted({s.strip().upper() for s in symbols})
        else:
            cand_syms = sorted(set(pit.get_all_candidate_symbols_for_range(start_date, end_date)))
            if not cand_syms:
                cand_syms = sorted(self.mds.get_active_symbols())

        bench_df = self.mds.get_benchmark_data()
        price_map = self.mds.get_multiple_historical_prices(cand_syms) if cand_syms else {}
        trading_dates = HistoricalCalendar.build_trading_dates(start_date, end_date, benchmark_df=bench_df, price_map=price_map)
        return cand_syms, price_map, bench_df, trading_dates, pit.is_survivorship_bias_free

    @staticmethod
    def _build_point_in_time_candidates(
        symbols: List[str],
        decision_date: str,
        price_map: Dict[str, pd.DataFrame],
        adapter: CandidateAdapter,
    ) -> List[PortfolioCandidate]:
        """Build point-in-time momentum/trend trade proposals strictly using prices <= decision_date."""
        cands: List[PortfolioCandidate] = []
        for sym in symbols:
            df = price_map.get(sym)
            if df is None or df.empty:
                continue
            sub = df[df["date"].astype(str).str[:10] <= decision_date].sort_values("date")
            if len(sub) < 25:
                continue
            close = float(sub["close"].iloc[-1])
            ma20 = float(pd.to_numeric(sub["close"].tail(20), errors="coerce").mean())
            if close <= 0 or math.isnan(ma20):
                continue
            ret20 = (close / float(sub["close"].iloc[-21]) - 1.0) * 100.0 if float(sub["close"].iloc[-21]) > 0 else 0.0
            stop = round(close * 0.95, 2)
            target = round(close * 1.10, 2)
            meta = adapter._enrich_metadata(sym)
            cands.append(
                PortfolioCandidate(
                    candidate_id=f"RES_{sym.replace('.NS', '')}_{decision_date}",
                    symbol=sym,
                    nse_symbol=meta["nse_symbol"] or sym.replace(".NS", ""),
                    strategy_id="ps09_pit_universe_screen",
                    signal_id=f"RSIG_{sym.replace('.NS', '')}_{decision_date}",
                    decision_date=decision_date,
                    decision_timestamp_utc=f"{decision_date}T10:30:00+00:00",
                    source_type=CandidateSourceType.STRATEGY_RESEARCH,
                    source_ref_id=f"PS09_PIT_{decision_date}",
                    direction="LONG",
                    entry_price=close,
                    stop_loss=stop,
                    target_price=target,
                    signal_strength=round(min(100.0, max(10.0, 50.0 + ret20 * 2.0)), 2),
                    confidence=round(min(0.95, max(0.35, 0.55 + ret20 / 50.0)), 4),
                    reward_risk_ratio=2.0,
                    trade_risk_per_share=round(close - stop, 4),
                    sector=meta["sector"],
                    sector_is_missing=(meta["sector"] is None),
                    industry=meta["industry"],
                    industry_is_missing=(meta["industry"] is None),
                    recent_momentum_pct=round(ret20, 4),
                    market_regime="BULLISH" if close >= ma20 else "MIXED",
                    data_quality_score=90.0,
                    data_latest_date=str(sub["date"].iloc[-1])[:10],
                    consolidated_strategy_ids=["ps09_pit_universe_screen"],
                    consolidated_signal_ids=[f"RSIG_{sym.replace('.NS', '')}_{decision_date}"],
                )
            )
        return cands

    @staticmethod
    def _trailing_expected_returns(
        symbols: List[str],
        estimation_date: str,
        price_map: Dict[str, pd.DataFrame],
        lookback_sessions: int = 60,
    ) -> Dict[str, float]:
        """Point-in-time annualized sample mean returns strictly <= estimation_date (never future!)."""
        mu: Dict[str, float] = {}
        for s in symbols:
            df = price_map.get(s)
            if df is None or df.empty:
                continue
            sub = df[df["date"].astype(str).str[:10] <= estimation_date].sort_values("date").tail(lookback_sessions + 1)
            if len(sub) < 10:
                continue
            rets = pd.to_numeric(sub["close"], errors="coerce").pct_change().dropna()
            if not rets.empty:
                mu[s] = round(float(rets.mean()) * 252.0, 6)
        return mu

    def _simulate_single_allocator(
        self,
        optimizer_type: OptimizerType,
        cfg: PortfolioConstructionConfig,
        symbols: List[str],
        price_map: Dict[str, pd.DataFrame],
        bench_df: pd.DataFrame,
        trading_dates: List[str],
        rebalance_frequency_sessions: int = 20,
    ) -> PortfolioResearchMetrics:
        if len(trading_dates) < 2:
            return PortfolioResearchMetrics(optimizer_name=optimizer_type)

        risk_est = PortfolioRiskEstimator(config=cfg, market_data_service=self.mds)
        agg = CandidateAggregator(config=cfg, market_data_service=self.mds)
        ranker = SignalRanker(config=cfg)
        opt_reg = OptimizerRegistry(config=cfg)
        reb_eng = PortfolioRebalanceEngine(config=cfg)

        cash = float(cfg.initial_capital)
        holdings: Dict[str, int] = {}
        equity_curve: List[float] = []
        turnovers: List[float] = []
        cash_pcts: List[float] = []
        holding_counts: List[int] = []
        max_sec_conc: List[float] = []
        max_ind_conc: List[float] = []
        drs: List[float] = []
        tot_costs = 0.0
        tot_slip = 0.0
        rebal_cnt = 0
        fb_cnt = 0
        inf_cnt = 0

        # Pre-index close/open price lookup cleanly
        px_lookup: Dict[str, Dict[str, Tuple[float, float]]] = {}
        for s, df in price_map.items():
            if df is None or df.empty:
                continue
            d_col = df["date"].astype(str).str[:10]
            o_col = pd.to_numeric(df.get("open", df["close"]), errors="coerce")
            c_col = pd.to_numeric(df["close"], errors="coerce")
            px_lookup[s] = {dt: (float(ov) if not math.isnan(ov) else float(cv), float(cv)) for dt, ov, cv in zip(d_col, o_col, c_col) if not math.isnan(cv)}

        for idx, cur_dt in enumerate(trading_dates):
            # Mark-to-market at session close
            port_val = sum(qty * px_lookup.get(s, {}).get(cur_dt, (0.0, 0.0))[1] for s, qty in holdings.items())
            cur_eq = cash + port_val
            equity_curve.append(cur_eq)
            if cur_eq > 0:
                cash_pcts.append(100.0 * cash / cur_eq)
            holding_counts.append(sum(1 for q in holdings.values() if q > 0))

            # Scheduled rebalance executed cleanly using ONLY data <= cur_dt; fills on next session open!
            if idx % rebalance_frequency_sessions == 0 and idx + 1 < len(trading_dates):
                next_dt = trading_dates[idx + 1]
                raw_cands = self._build_point_in_time_candidates(symbols, cur_dt, price_map, self.adapter)
                ag_rep = agg.aggregate(raw_cands, decision_date=cur_dt, price_map=price_map)
                elig = [
                    c for c in ag_rep.candidates
                    if c.eligibility_status in {CandidateEligibilityStatus.ELIGIBLE, CandidateEligibilityStatus.ELIGIBLE_WITH_LIMITATIONS}
                ]
                ranked = ranker.rank_candidates(elig)
                top_cands = [r.candidate for r in ranked[: max(cfg.constraints.max_holdings, 12)]]

                if not top_cands:
                    continue

                cov_res = risk_est.estimate_covariance(
                    [c.symbol for c in top_cands], estimation_date=cur_dt, price_map=price_map
                )
                mu_map = (
                    self._trailing_expected_returns([c.symbol for c in top_cands], cur_dt, price_map, cfg.risk_estimation.lookback_sessions)
                    if optimizer_type == OptimizerType.MEAN_VARIANCE
                    else None
                )
                opt_res = opt_reg.run_optimizer(optimizer_type, top_cands, cov_res=cov_res, expected_returns=mu_map)
                if opt_res.fallback_used:
                    fb_cnt += 1
                if not opt_res.constraint_validation.is_feasible:
                    inf_cnt += 1
                    continue
                if opt_res.diversification_ratio is not None:
                    drs.append(opt_res.diversification_ratio)

                # Compute next-session open fill prices strictly on next_dt
                exec_prices: Dict[str, float] = {}
                for s in set(holdings.keys()) | set(opt_res.weights.keys()):
                    pair = px_lookup.get(s, {}).get(next_dt) or px_lookup.get(s, {}).get(cur_dt)
                    if pair and pair[0] > 0:
                        exec_prices[s] = pair[0]

                reb_res = reb_eng.plan_rebalance(
                    target_opt=opt_res,
                    candidates=top_cands,
                    current_holdings=holdings,
                    current_prices=exec_prices,
                    current_cash_inr=cash,
                    decision_date=cur_dt,
                    rebalance_mode=(RebalanceMode.INITIAL_CONSTRUCTION if rebal_cnt == 0 else RebalanceMode.THRESHOLD_BASED),
                )
                if reb_res.should_rebalance:
                    rebal_cnt += 1
                    turnovers.append(reb_res.estimated_turnover_pct)
                    tot_costs += reb_res.estimated_total_costs_inr
                    tot_slip += reb_res.estimated_total_slippage_inr
                    for p in reb_res.order_proposals:
                        if p.delta_shares != 0 and p.symbol in exec_prices:
                            px = exec_prices[p.symbol]
                            holdings[p.symbol] = p.target_shares
                            if holdings[p.symbol] <= 0:
                                holdings.pop(p.symbol, None)
                            if p.delta_shares > 0:
                                cash -= p.delta_shares * px
                            else:
                                cash += abs(p.delta_shares) * px
                    cash -= (reb_res.estimated_total_costs_inr + reb_res.estimated_total_slippage_inr)
                    cash = max(0.0, cash)

                    # Concentration tracking
                    cand_map_t = {c.symbol: c for c in top_cands}
                    ind_s: Dict[str, float] = {}
                    sec_s: Dict[str, float] = {}
                    for sym_h, qty_h in holdings.items():
                        w_pct = (qty_h * exec_prices.get(sym_h, 0.0)) / max(1.0, reb_res.current_equity_inr) * 100.0
                        cm = cand_map_t.get(sym_h)
                        if cm and cm.industry:
                            ind_s[cm.industry] = ind_s.get(cm.industry, 0.0) + w_pct
                        if cm and cm.sector and not cm.sector_is_missing:
                            sec_s[cm.sector] = sec_s.get(cm.sector, 0.0) + w_pct
                    if ind_s:
                        max_ind_conc.append(max(ind_s.values()))
                    if sec_s:
                        max_sec_conc.append(max(sec_s.values()))

        eq_arr = np.array(equity_curve, dtype=float)
        init_cap = float(cfg.initial_capital)
        tot_ret_pct = round((eq_arr[-1] / init_cap - 1.0) * 100.0, 4) if len(eq_arr) else 0.0
        n_sess = len(eq_arr)
        cagr_pct = None
        if n_sess >= 20 and eq_arr[-1] > 0:
            years = n_sess / 252.0
            cagr_pct = round(((eq_arr[-1] / init_cap) ** (1.0 / years) - 1.0) * 100.0, 4)

        daily_rets = np.diff(eq_arr) / np.maximum(eq_arr[:-1], 1e-9) if len(eq_arr) > 1 else np.array([])
        ann_vol = sharpe = sortino = None
        if len(daily_rets) >= 5 and float(np.std(daily_rets, ddof=1)) > 1e-12:
            sd = float(np.std(daily_rets, ddof=1))
            ann_vol = round(sd * np.sqrt(252.0) * 100.0, 4)
            rf_daily = 0.06 / 252.0
            ex = daily_rets - rf_daily
            sharpe = round(float(np.mean(ex) / sd) * np.sqrt(252.0), 4)
            dn = daily_rets[daily_rets < rf_daily] - rf_daily
            if len(dn) >= 2 and float(np.std(dn, ddof=1)) > 1e-12:
                sortino = round(float(np.mean(ex) / np.std(dn, ddof=1)) * np.sqrt(252.0), 4)

        peaks = np.maximum.accumulate(eq_arr)
        dds = (peaks - eq_arr) / np.maximum(peaks, 1e-9) * 100.0
        max_dd = round(float(np.max(dds)), 4) if len(dds) else 0.0
        calmar = round(cagr_pct / max_dd, 4) if (cagr_pct is not None and max_dd > 0) else None

        pos_days = sum(1 for r in daily_rets if r > 0)
        win_rate = round(100.0 * pos_days / len(daily_rets), 2) if len(daily_rets) else 0.0
        gross_wins = float(np.sum(daily_rets[daily_rets > 0])) if np.any(daily_rets > 0) else 0.0
        gross_loss = abs(float(np.sum(daily_rets[daily_rets < 0]))) if np.any(daily_rets < 0) else 0.0
        pf = round(gross_wins / gross_loss, 4) if gross_loss > 1e-12 else None

        avg_cash = round(sum(cash_pcts) / len(cash_pcts), 2) if cash_pcts else 100.0
        avg_invested_frac = max(0.05, 1.0 - avg_cash / 100.0)
        exp_adj_ret = round(tot_ret_pct / avg_invested_frac, 4)

        # Benchmark return over identical dates
        bench_ret = None
        if bench_df is not None and not bench_df.empty:
            b_sub = bench_df[(bench_df["date"].astype(str).str[:10] >= trading_dates[0]) & (bench_df["date"].astype(str).str[:10] <= trading_dates[-1])].sort_values("date")
            if len(b_sub) >= 2 and float(b_sub["close"].iloc[0]) > 0:
                bench_ret = round((float(b_sub["close"].iloc[-1]) / float(b_sub["close"].iloc[0]) - 1.0) * 100.0, 4)

        return PortfolioResearchMetrics(
            optimizer_name=optimizer_type,
            total_return_pct=tot_ret_pct,
            cagr_pct=cagr_pct,
            annualized_volatility_pct=ann_vol,
            sharpe_ratio=sharpe,
            sortino_ratio=sortino,
            maximum_drawdown_pct=max_dd,
            calmar_ratio=calmar,
            win_rate_pct=win_rate,
            profit_factor=pf,
            mean_turnover_pct=round(sum(turnovers) / len(turnovers), 2) if turnovers else 0.0,
            average_cash_pct=avg_cash,
            average_holdings=round(sum(holding_counts) / len(holding_counts), 2) if holding_counts else 0.0,
            max_sector_concentration_pct=round(max(max_sec_conc), 2) if max_sec_conc else None,
            max_industry_concentration_pct=round(max(max_ind_conc), 2) if max_ind_conc else None,
            mean_diversification_ratio=round(sum(drs) / len(drs), 4) if drs else None,
            total_transaction_costs_inr=round(tot_costs, 2),
            total_slippage_estimate_inr=round(tot_slip, 2),
            exposure_adjusted_return_pct=exp_adj_ret,
            rebalance_count=rebal_cnt,
            fallback_count=fb_cnt,
            infeasible_count=inf_cnt,
            benchmark_return_pct=bench_ret,
        )

    def run_comparison(
        self,
        start_date: str,
        end_date: str,
        optimizers: Optional[List[OptimizerType]] = None,
        rebalance_frequency_sessions: int = 20,
        symbols: Optional[List[str]] = None,
    ) -> PortfolioResearchComparison:
        opts = optimizers or ALL_ALLOCATORS
        cand_syms, price_map, bench_df, trading_dates, surv_free = self._preload_universe_data(start_date, end_date, symbols)
        results: List[PortfolioResearchMetrics] = []
        for opt_t in opts:
            m = self._simulate_single_allocator(opt_t, self.config, cand_syms, price_map, bench_df, trading_dates, rebalance_frequency_sessions)
            results.append(m)

        eq_ret = next((r.total_return_pct for r in results if r.optimizer_name == OptimizerType.EQUAL_WEIGHT), None)
        if eq_ret is not None:
            for r in results:
                r.excess_vs_equal_weight_pct = round(r.total_return_pct - eq_ret, 4)

        lims: List[str] = []
        if not surv_free:
            lims.append("CURRENT_UNIVERSE_SURVIVORSHIP_BIAS: Historical index constituent churn unavailable pre-2025.")
        lims.append("Research simulation uses daily OHLCV bars; intraday fill dynamics are approximated by configured slippage.")

        return PortfolioResearchComparison(
            experiment_id=f"PS9RES_{uuid.uuid4().hex[:10].upper()}",
            start_date=start_date,
            end_date=end_date,
            initial_capital_inr=float(self.config.initial_capital),
            rebalance_frequency_sessions=rebalance_frequency_sessions,
            is_survivorship_bias_free=surv_free,
            method_results=results,
            statistical_notes=[
                "All optimizers evaluated identically on shared trading calendar, capital, costs & constraints.",
                "Equal Weight serves as the primary non-parametric benchmark.",
            ],
            limitations=lims,
            config_hash=self.config.compute_hash(),
            created_at_utc=datetime.now(timezone.utc).isoformat(),
        )

    def run_walk_forward(
        self,
        start_date: str,
        end_date: str,
        optimizers: Optional[List[OptimizerType]] = None,
        train_months: int = 3,
        validation_months: int = 1,
        test_months: int = 1,
        step_months: int = 1,
        holdout_months: int = 1,
        rebalance_frequency_sessions: int = 20,
        symbols: Optional[List[str]] = None,
    ) -> PortfolioWalkForwardResult:
        opts = optimizers or ALL_ALLOCATORS
        cand_syms, price_map, bench_df, all_dates, _ = self._preload_universe_data(start_date, end_date, symbols)
        if len(all_dates) < 30:
            raise ValueError(f"Insufficient trading dates in {start_date}..{end_date} for walk-forward evaluation.")

        # Reserve untouched final holdout chunk chronologically from the end!
        holdout_sessions = min(max(15, holdout_months * 21), max(15, len(all_dates) // 4))
        wf_end_idx = len(all_dates) - holdout_sessions
        wf_dates = all_dates[:wf_end_idx]
        ho_dates = all_dates[wf_end_idx:]
        wf_end = wf_dates[-1] if wf_dates else end_date
        ho_start = ho_dates[0] if ho_dates else None
        ho_end = ho_dates[-1] if ho_dates else None

        folds = WalkForwardResearchService.build_folds(
            start_date=start_date,
            end_date=wf_end,
            train_months=train_months,
            validation_months=validation_months,
            test_months=test_months,
            step_months=step_months,
            window_mode="ROLLING",
        )
        if not folds:
            # Deterministic split fallback if date span is compact
            mid = max(20, len(wf_dates) // 2)
            folds = [{
                "fold_index": 1,
                "train_start": wf_dates[0],
                "train_end": wf_dates[mid - 1],
                "validation_start": wf_dates[mid - 1],
                "validation_end": wf_dates[mid - 1],
                "test_start": wf_dates[mid],
                "test_end": wf_dates[-1],
            }]

        fold_results: List[PortfolioResearchFoldResult] = []
        pooled: Dict[OptimizerType, List[PortfolioResearchMetrics]] = {o: [] for o in opts}

        for f in folds:
            f_dates = [d for d in wf_dates if f["test_start"] <= d <= f["test_end"]]
            if len(f_dates) < 2:
                continue
            m_map: Dict[str, PortfolioResearchMetrics] = {}
            for o in opts:
                m = self._simulate_single_allocator(o, self.config, cand_syms, price_map, bench_df, f_dates, rebalance_frequency_sessions)
                m_map[o.value] = m
                pooled[o].append(m)
            fold_results.append(
                PortfolioResearchFoldResult(
                    fold_index=f["fold_index"],
                    train_start=f["train_start"],
                    train_end=f["train_end"],
                    test_start=f["test_start"],
                    test_end=f["test_end"],
                    is_holdout=False,
                    metrics_by_optimizer=m_map,
                )
            )

        agg_oos: List[PortfolioResearchMetrics] = []
        for o in opts:
            rows = pooled[o]
            if not rows:
                continue
            mean_ret = round(sum(r.total_return_pct for r in rows) / len(rows), 4)
            mean_dd = round(max(r.maximum_drawdown_pct for r in rows), 4)
            sh_vals = [r.sharpe_ratio for r in rows if r.sharpe_ratio is not None]
            mean_sh = round(sum(sh_vals) / len(sh_vals), 4) if sh_vals else None
            agg_oos.append(
                PortfolioResearchMetrics(
                    optimizer_name=o,
                    total_return_pct=mean_ret,
                    maximum_drawdown_pct=mean_dd,
                    sharpe_ratio=mean_sh,
                    mean_turnover_pct=round(sum(r.mean_turnover_pct for r in rows) / len(rows), 2),
                    average_cash_pct=round(sum(r.average_cash_pct for r in rows) / len(rows), 2),
                    total_transaction_costs_inr=round(sum(r.total_transaction_costs_inr for r in rows), 2),
                    total_slippage_estimate_inr=round(sum(r.total_slippage_estimate_inr for r in rows), 2),
                    fallback_count=sum(r.fallback_count for r in rows),
                    infeasible_count=sum(r.infeasible_count for r in rows),
                )
            )

        # Untouched Holdout evaluation ONCE
        ho_metrics: List[PortfolioResearchMetrics] = []
        if len(ho_dates) >= 2:
            for o in opts:
                ho_metrics.append(
                    self._simulate_single_allocator(o, self.config, cand_syms, price_map, bench_df, ho_dates, rebalance_frequency_sessions)
                )

        return PortfolioWalkForwardResult(
            experiment_id=f"PS9WF_{uuid.uuid4().hex[:10].upper()}",
            start_date=start_date,
            end_date=end_date,
            holdout_start=ho_start,
            holdout_end=ho_end,
            holdout_preserved_untouched=True,
            folds=fold_results,
            aggregate_oos_metrics=agg_oos,
            holdout_metrics=ho_metrics,
            warnings=[
                "Untouched final holdout evaluated once strictly for out-of-sample auditing (not tuning)."
            ],
            config_hash=self.config.compute_hash(),
            created_at_utc=datetime.now(timezone.utc).isoformat(),
        )

    def run_robustness(
        self,
        start_date: str,
        end_date: str,
        optimizers: Optional[List[OptimizerType]] = None,
        symbols: Optional[List[str]] = None,
    ) -> PortfolioRobustnessResult:
        opts = optimizers or [OptimizerType.EQUAL_WEIGHT, OptimizerType.VOLATILITY_ADJUSTED, OptimizerType.RISK_PARITY, OptimizerType.MEAN_VARIANCE]
        cand_syms, price_map, bench_df, trading_dates, _ = self._preload_universe_data(start_date, end_date, symbols)
        scenarios: List[PortfolioRobustnessScenario] = []

        configs: List[Tuple[str, PortfolioConstructionConfig]] = []
        # 1. Base Case (Ledoit-Wolf, 60d, 5 bps)
        configs.append(("base_ledoit_wolf_60d_5bps", self.config.model_copy(deep=True)))
        # 2. Sample covariance 30d
        c_samp = self.config.model_copy(deep=True)
        c_samp.risk_estimation.covariance_method = CovarianceMethod.SAMPLE
        c_samp.risk_estimation.lookback_sessions = 30
        configs.append(("sample_cov_30d", c_samp))
        # 3. High slippage (25 bps)
        c_slip = self.config.model_copy(deep=True)
        c_slip.cost_liquidity.slippage.fixed_bps = 25.0
        configs.append(("high_slippage_25bps", c_slip))
        # 4. Higher cash reserve (20%) & tighter industry cap (15%)
        c_tight = self.config.model_copy(deep=True)
        c_tight.constraints.min_cash_reserve_pct = 20.0
        c_tight.constraints.max_invested_capital_pct = 80.0
        c_tight.constraints.max_industry_weight_pct = 15.0
        configs.append(("tight_caps_cash20_ind15", c_tight))

        for sc_name, sc_cfg in configs:
            for o in opts:
                m = self._simulate_single_allocator(o, sc_cfg, cand_syms, price_map, bench_df, trading_dates, 20)
                scenarios.append(
                    PortfolioRobustnessScenario(
                        scenario_name=sc_name,
                        optimizer_name=o,
                        total_return_pct=m.total_return_pct,
                        maximum_drawdown_pct=m.maximum_drawdown_pct,
                        sharpe_ratio=m.sharpe_ratio,
                        mean_turnover_pct=m.mean_turnover_pct,
                        fallback_count=m.fallback_count,
                        notes=f"costs=₹{m.total_transaction_costs_inr:.0f}, slip=₹{m.total_slippage_estimate_inr:.0f}",
                    )
                )

        return PortfolioRobustnessResult(
            experiment_id=f"PS9ROB_{uuid.uuid4().hex[:10].upper()}",
            start_date=start_date,
            end_date=end_date,
            scenarios=scenarios,
            conclusions=[
                "Sensitivity evaluated across covariance estimator/window, 5x slippage stress, and tighter concentration/cash limits."
            ],
            created_at_utc=datetime.now(timezone.utc).isoformat(),
        )

