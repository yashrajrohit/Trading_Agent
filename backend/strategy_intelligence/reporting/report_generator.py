"""
Stage 10: Markdown, JSON & CSV Report Exporter for PS-11 (`reports/strategy_intelligence/`).
"""

import csv
from pathlib import Path
from typing import Any, Dict, List, Optional
from pydantic import BaseModel

from backend.config.settings import settings
from backend.strategy_intelligence.schemas import (
    AdaptiveAllocationReport,
    AdaptiveRobustnessReport,
    AdaptiveWalkForwardReport,
    AllocationComparisonReport,
    ExecutionCostAwareAllocationReport,
    MultiStrategyPortfolioReport,
    RegimeIntelligenceReport,
    StrategyCapitalBudgetReport,
    StrategyCorrelationReport,
    StrategyEligibilityReport,
    StrategyIntelligenceMasterResult,
    StrategyPerformanceReport,
    StrategyRankingReport,
    StrategyUniverseReport,
)


class StrategyIntelligenceReportGenerator:
    """Exports structured PS-11 research reports in MD, JSON, and CSV formats."""

    def __init__(self, output_dir: Optional[Path] = None):
        self.output_dir = Path(output_dir or settings.strategy_intelligence_dir)
        self.output_dir.mkdir(parents=True, exist_ok=True)

    def _write_json(self, stem: str, model: BaseModel) -> str:
        p = self.output_dir / f"{stem}.json"
        p.write_text(model.model_dump_json(indent=2), encoding="utf-8")
        return str(p)

    def _write_md(self, stem: str, text: str) -> str:
        p = self.output_dir / f"{stem}.md"
        p.write_text(text.strip() + "\n", encoding="utf-8")
        return str(p)

    def _write_csv(self, stem: str, rows: List[Dict[str, Any]], fieldnames: List[str]) -> str:
        p = self.output_dir / f"{stem}.csv"
        with p.open("w", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, fieldnames=fieldnames)
            w.writeheader()
            for r in rows:
                w.writerow({k: r.get(k) for k in fieldnames})
        return str(p)

    def export_universe(self, rep: StrategyUniverseReport) -> Dict[str, str]:
        lines = [
            "# PS-11 Strategy Universe Report",
            f"- Report ID: `{rep.report_id}` | As-Of: `{rep.as_of_date}` | Survivorship-Free: `{rep.is_survivorship_bias_free}`",
            f"- Total: `{rep.total_strategies}` | Eligible: `{rep.eligible_count}` | W/ Limitations: `{rep.eligible_with_limitations_count}` | Research-Only: `{rep.research_only_count}` | Insufficient/Inactive: `{rep.insufficient_evidence_count + rep.inactive_or_unavailable_count}`",
            "",
            "| Strategy | Family | Ver | Active | Research Status | Promotion | Allocation State |",
            "|---|---|---|---|---|---|---|",
        ]
        for s in rep.strategies:
            lines.append(
                f"| `{s.strategy_id}` | `{s.strategy_family}` | `{s.strategy_version}` | `{s.is_active_at_cutoff}` | `{s.research_status}` | `{s.promotion_status}` | `{s.allocation_eligibility.value}` |"
            )
        return {"md": self._write_md("PS11_STRATEGY_UNIVERSE_REPORT", "\n".join(lines)), "json": self._write_json("PS11_STRATEGY_UNIVERSE_REPORT", rep)}

    def export_eligibility(self, rep: StrategyEligibilityReport) -> Dict[str, str]:
        lines = [
            "# PS-11 Strategy Eligibility Report",
            f"- Report ID: `{rep.report_id}` | As-Of: `{rep.as_of_date}`",
            f"- Active Research Baseline Scope: `{rep.eligible_strategy_ids}` | Excluded/Inactive: `{rep.excluded_strategy_ids}`",
            "",
            "| Strategy | Eligibility State | Neg Expectancy | Zero Trades | Pos Alloc Blocked | Reasons |",
            "|---|---|---|---|---|---|",
        ]
        csv_rows = []
        for e in rep.evaluations:
            rs = "; ".join(e.reasons) or "-"
            lines.append(
                f"| `{e.strategy_id}` | `{e.eligibility_status.value}` | `{e.negative_expectancy_flagged}` | `{e.zero_trade_inactive}` | `{e.positive_allocation_blocked}` | {rs} |"
            )
            csv_rows.append(
                {
                    "strategy_id": e.strategy_id,
                    "version": e.strategy_version,
                    "eligibility_status": e.eligibility_status.value,
                    "negative_expectancy_flagged": e.negative_expectancy_flagged,
                    "zero_trade_inactive": e.zero_trade_inactive,
                    "positive_allocation_blocked": e.positive_allocation_blocked,
                    "reasons": rs,
                }
            )
        return {
            "md": self._write_md("PS11_STRATEGY_ELIGIBILITY_REPORT", "\n".join(lines)),
            "json": self._write_json("PS11_STRATEGY_ELIGIBILITY_REPORT", rep),
            "csv": self._write_csv("PS11_STRATEGY_ELIGIBILITY_REPORT", csv_rows, ["strategy_id", "version", "eligibility_status", "negative_expectancy_flagged", "zero_trade_inactive", "positive_allocation_blocked", "reasons"]),
        }

    def export_ranking(self, rep: StrategyRankingReport) -> Dict[str, str]:
        lines = [
            "# PS-11 Strategy Ranking & Intelligence Report",
            f"- Ranking ID: `{rep.ranking_id}` | As-Of: `{rep.as_of_date}` | Weights Version: `{rep.weights_version}`",
            "- Disclaimer: Research signal only; score does NOT represent probability of future profitability.",
            "",
            "| Rank | Strategy | Score | State | Confidence | Missing Data Warnings |",
            "|---:|---|---:|---|---|---|",
        ]
        csv_rows = []
        for r in rep.rankings:
            mw = "; ".join(r.missing_data_warnings) or "-"
            lines.append(f"| {r.rank} | `{r.strategy_id}` | {r.total_score:.2f} | `{r.eligibility_status.value}` | `{r.confidence_classification}` | {mw} |")
            csv_rows.append(
                {
                    "rank": r.rank,
                    "strategy_id": r.strategy_id,
                    "total_score": r.total_score,
                    "eligibility_status": r.eligibility_status.value,
                    "confidence_classification": r.confidence_classification,
                    "missing_data_warnings": mw,
                }
            )
        return {
            "md": self._write_md("PS11_STRATEGY_RANKING_REPORT", "\n".join(lines)),
            "json": self._write_json("PS11_STRATEGY_RANKING_REPORT", rep),
            "csv": self._write_csv("PS11_STRATEGY_RANKING_REPORT", csv_rows, ["rank", "strategy_id", "total_score", "eligibility_status", "confidence_classification", "missing_data_warnings"]),
        }

    def export_performance(self, rep: StrategyPerformanceReport) -> Dict[str, str]:
        lines = [
            "# PS-11 Strategy Performance Intelligence Report",
            f"- Report ID: `{rep.report_id}` | Span: `{rep.start_date}..{rep.end_date}`",
            "",
            "| Strategy | Trades | Gross % | Net % | Sharpe | MaxDD % | Expectancy (₹) | Persistence |",
            "|---|---:|---:|---:|---:|---:|---:|---:|",
        ]
        for s in rep.snapshots:
            lines.append(
                f"| `{s.strategy_id}` | {s.total_trades} | {s.gross_return_pct or 0.0:.2f}% | {s.net_return_pct or 0.0:.2f}% | {s.sharpe_ratio if s.sharpe_ratio is not None else '-'} | {s.max_drawdown_pct or 0.0:.2f}% | {s.expectancy_inr if s.expectancy_inr is not None else '-'} | {s.persistence_score if s.persistence_score is not None else '-'} |"
            )
        return {"md": self._write_md("PS11_STRATEGY_PERFORMANCE_REPORT", "\n".join(lines)), "json": self._write_json("PS11_STRATEGY_PERFORMANCE_REPORT", rep)}

    def export_correlation(self, rep: StrategyCorrelationReport) -> Dict[str, str]:
        lines = [
            "# PS-11 Strategy Correlation & Diversification Report",
            f"- Correlation ID: `{rep.correlation_id}` | As-Of: `{rep.as_of_date}` | Lookback: `{rep.lookback_sessions}` sessions",
            f"- Active Strategies: `{rep.strategy_ids}` | Excluded Inactive: `{rep.excluded_inactive_strategies}`",
            f"- Effective N: `{rep.effective_num_strategies}` | Diversification Ratio: `{rep.diversification_ratio}` | Stress Breakdown: `{rep.diversification_breakdown_detected}`",
            "",
            "| Strategy A | Strategy B | Pearson | Spearman | Roll Std | Stress Corr | Overlap |",
            "|---|---|---:|---:|---:|---:|---:|",
        ]
        for p in rep.pair_details:
            lines.append(
                f"| `{p.strategy_a}` | `{p.strategy_b}` | {p.pearson_corr} | {p.spearman_corr} | {p.rolling_corr_std} | {p.stress_corr} | {p.overlap_sessions} |"
            )
        return {"md": self._write_md("PS11_STRATEGY_CORRELATION_REPORT", "\n".join(lines)), "json": self._write_json("PS11_STRATEGY_CORRELATION_REPORT", rep)}

    def export_regime(self, rep: RegimeIntelligenceReport) -> Dict[str, str]:
        lines = [
            "# PS-11 Market Regime Intelligence Report",
            f"- Report ID: `{rep.report_id}` | As-Of: `{rep.as_of_date}` | Current Regime: `{rep.current_regime}` (Strength `{rep.regime_evidence_strength}`)",
            "",
            "| Strategy | Regime | Trades | Win % | Net P&L (₹) | Expectancy (₹) |",
            "|---|---|---:|---:|---:|---:|",
        ]
        for r in rep.performance_by_regime:
            lines.append(f"| `{r.strategy_id}` | `{r.regime}` | {r.trades} | {r.win_rate_pct or '-'} | ₹{r.net_pnl_inr:,.2f} | {r.expectancy_inr or '-'} |")
        return {"md": self._write_md("PS11_REGIME_INTELLIGENCE_REPORT", "\n".join(lines)), "json": self._write_json("PS11_REGIME_INTELLIGENCE_REPORT", rep)}

    def export_allocation_comparison(self, rep: AllocationComparisonReport) -> Dict[str, str]:
        lines = [
            "# PS-11 Multi-Method Capital Allocation Comparison",
            f"- Experiment ID: `{rep.experiment_id}` | Cutoff: `{rep.decision_date}` | Span: `{rep.start_date}..{rep.end_date}`",
            f"- Conclusion: **`{rep.conclusion.value}`** — {rep.conclusion_rationale}",
            "",
            "| Method | Gross % | Net % | Diff vs EW % | Sharpe | MaxDD % | Turnover | Eff N |",
            "|---|---:|---:|---:|---:|---:|---:|---:|",
        ]
        csv_rows = []
        for r in rep.method_rows:
            lines.append(
                f"| `{r.method.value}` | {r.gross_return_pct:.2f}% | {r.net_return_pct:.2f}% | {r.net_diff_vs_equal_weight_pct:+.2f}% | {r.sharpe_ratio or '-'} | {r.max_drawdown_pct:.2f}% | {r.turnover:.4f} | {r.effective_num_strategies or '-'} |"
            )
            csv_rows.append(
                {
                    "method": r.method.value,
                    "gross_return_pct": r.gross_return_pct,
                    "net_return_pct": r.net_return_pct,
                    "net_diff_vs_ew_pct": r.net_diff_vs_equal_weight_pct,
                    "sharpe_ratio": r.sharpe_ratio,
                    "max_drawdown_pct": r.max_drawdown_pct,
                    "turnover": r.turnover,
                    "effective_num_strategies": r.effective_num_strategies,
                }
            )
        return {
            "md": self._write_md("PS11_ALLOCATION_COMPARISON_REPORT", "\n".join(lines)),
            "json": self._write_json("PS11_ALLOCATION_COMPARISON_REPORT", rep),
            "csv": self._write_csv("PS11_ALLOCATION_COMPARISON_REPORT", csv_rows, ["method", "gross_return_pct", "net_return_pct", "net_diff_vs_ew_pct", "sharpe_ratio", "max_drawdown_pct", "turnover", "effective_num_strategies"]),
        }

    def export_adaptive(self, rep: AdaptiveAllocationReport) -> Dict[str, str]:
        lines = [
            "# PS-11 Chronological Adaptive Allocation Report",
            f"- Experiment ID: `{rep.experiment_id}` | Span: `{rep.start_date}..{rep.end_date}`",
            f"- Adaptive Net: `{rep.adaptive_net_return_pct:.2f}%` (Sharpe `{rep.adaptive_sharpe}`, MaxDD `{rep.adaptive_max_drawdown_pct:.2f}%`) vs. Equal Weight Net: `{rep.equal_weight_net_return_pct:.2f}%` (Sharpe `{rep.equal_weight_sharpe}`, MaxDD `{rep.equal_weight_max_drawdown_pct:.2f}%`)",
            f"- Mean Turnover: `{rep.mean_turnover_per_rebalance}` | Weight Stability: `{rep.weight_stability_score}` | Est. Rebalance Cost: `₹{rep.estimated_rebalance_cost_inr:,.2f}` | Conclusion: **`{rep.conclusion.value}`**",
        ]
        return {"md": self._write_md("PS11_ADAPTIVE_ALLOCATION_REPORT", "\n".join(lines)), "json": self._write_json("PS11_ADAPTIVE_ALLOCATION_REPORT", rep)}

    def export_multi_portfolio(self, rep: MultiStrategyPortfolioReport) -> Dict[str, str]:
        lines = [
            "# PS-11 Multi-Strategy Portfolio Aggregation Report",
            f"- Portfolio Run ID: `{rep.portfolio_run_id}` | As-Of: `{rep.as_of_date}` | Policy: `{rep.conflict_policy.value}`",
            f"- Capital: ₹{rep.total_capital_inr:,.2f} | Allocated: ₹{rep.allocated_capital_inr:,.2f} | Cash Reserve: ₹{rep.cash_reserve_inr:,.2f}",
            f"- Gross Exposure: `{rep.gross_exposure_pct:.2f}%` | Conflicts Detected: `{rep.conflicts_detected}` | Missing Sector Metadata Count: `{rep.sector_metadata_missing_count}`",
            f"- Est. Execution Cost: `₹{rep.estimated_execution_cost_inr:,.2f}` | Portfolio 5% ADV Capacity: `{rep.portfolio_capacity_5pct_adv_inr}`",
        ]
        return {"md": self._write_md("PS11_MULTI_STRATEGY_PORTFOLIO_REPORT", "\n".join(lines)), "json": self._write_json("PS11_MULTI_STRATEGY_PORTFOLIO_REPORT", rep)}

    def export_walk_forward(self, rep: AdaptiveWalkForwardReport) -> Dict[str, str]:
        lines = [
            "# PS-11 Walk-Forward & Untouched Holdout Report",
            f"- Experiment ID: `{rep.experiment_id}` | Span: `{rep.start_date}..{rep.end_date}` | Holdout: `{rep.holdout_start}..{rep.holdout_end}` (`preserved_untouched={rep.holdout_preserved_untouched}`)",
            f"- Conclusion: **`{rep.conclusion.value}`** — {rep.conclusion_rationale}",
            f"- Failures Detected: `{rep.failure_conditions_detected}`",
            "",
            "| Fold / Holdout | Span | Equal Weight % | Adaptive % | Diff % | Adaptive Turnover |",
            "|---|---|---:|---:|---:|---:|",
        ]
        csv_rows = []
        all_f = list(rep.folds) + ([rep.holdout_result] if rep.holdout_result else [])
        for f in all_f:
            lbl = f"HOLDOUT" if f.is_holdout else f"Fold {f.fold_index}"
            ew = f.method_net_returns_pct.get("ALLOC_A_EQUAL_WEIGHT", 0.0)
            ad = f.method_net_returns_pct.get("ALLOC_I_COMBINED_ADAPTIVE", 0.0)
            df = f.adaptive_minus_equal_weight_pct or 0.0
            to = f.method_turnovers.get("ALLOC_I_COMBINED_ADAPTIVE", 0.0)
            lines.append(f"| {lbl} | `{f.test_start}..{f.test_end}` | {ew:.2f}% | {ad:.2f}% | {df:+.2f}% | {to:.4f} |")
            csv_rows.append(
                {
                    "fold": lbl,
                    "test_start": f.test_start,
                    "test_end": f.test_end,
                    "is_holdout": f.is_holdout,
                    "equal_weight_net_pct": ew,
                    "adaptive_net_pct": ad,
                    "diff_pct": df,
                    "adaptive_turnover": to,
                }
            )
        return {
            "md": self._write_md("PS11_WALK_FORWARD_REPORT", "\n".join(lines)),
            "json": self._write_json("PS11_WALK_FORWARD_REPORT", rep),
            "csv": self._write_csv("PS11_WALK_FORWARD_REPORT", csv_rows, ["fold", "test_start", "test_end", "is_holdout", "equal_weight_net_pct", "adaptive_net_pct", "diff_pct", "adaptive_turnover"]),
        }

    def export_robustness(self, rep: AdaptiveRobustnessReport) -> Dict[str, str]:
        lines = [
            "# PS-11 Adaptive Allocation Robustness Report",
            f"- Robustness ID: `{rep.robustness_id}` | Span: `{rep.start_date}..{rep.end_date}` | Seed: `{rep.random_seed}`",
            f"- Survived Stress Count: `{rep.adaptive_survived_stress_count}/{rep.total_scenarios}` | Conclusion: **`{rep.conclusion.value}`**",
            "",
            "| Scenario | Category | Equal Weight Net % | Adaptive Net % | Diff % |",
            "|---|---|---:|---:|---:|",
        ]
        for s in rep.scenarios:
            lines.append(f"| `{s.scenario_name}` | `{s.category}` | {s.equal_weight_net_pct:.2f}% | {s.adaptive_net_pct:.2f}% | {s.diff_adaptive_minus_ew_pct:+.2f}% |")
        return {"md": self._write_md("PS11_ROBUSTNESS_REPORT", "\n".join(lines)), "json": self._write_json("PS11_ROBUSTNESS_REPORT", rep)}

    def export_cost_aware(self, rep: ExecutionCostAwareAllocationReport) -> Dict[str, str]:
        lines = [
            "# PS-11 Execution-Cost-Aware Allocation Report",
            f"- Report ID: `{rep.report_id}` | Span: `{rep.start_date}..{rep.end_date}`",
            f"- Gross Allocation: `{rep.gross_allocation_return_pct:.2f}%` | Net After 1x Tx: `{rep.net_after_tx_return_pct:.2f}%` | Net 20bps Slip: `{rep.net_after_conservative_slip_pct:.2f}%` | Equal Weight Net: `{rep.equal_weight_net_return_pct:.2f}%`",
            f"- Capacity Constrained: `{rep.capacity_constrained_return_pct:.2f}%` | Liquidity Aware: `{rep.liquidity_aware_return_pct:.2f}%` | Cost Erosion: `{rep.cost_erosion_pct:.2f}%`",
        ]
        return {"md": self._write_md("PS11_EXECUTION_COST_AWARE_ALLOCATION_REPORT", "\n".join(lines)), "json": self._write_json("PS11_EXECUTION_COST_AWARE_ALLOCATION_REPORT", rep)}

    def export_capital_budget(self, rep: StrategyCapitalBudgetReport) -> Dict[str, str]:
        lines = [
            "# PS-11 Strategy Capital Budget Report",
            f"- Budget ID: `{rep.budget_id}` | As-Of: `{rep.as_of_date}` | Capital: ₹{rep.total_capital_inr:,.2f}",
            "",
            "| Strategy | Weight | Capital (₹) | Util % | ROAC % | Risk Contrib % | Est. Cost (₹) | Warnings |",
            "|---|---:|---:|---:|---:|---:|---:|---|",
        ]
        for r in rep.rows:
            ws = "; ".join(r.warnings) or "-"
            lines.append(
                f"| `{r.strategy_id}` | {r.allocated_weight:.4f} | ₹{r.allocated_capital_inr:,.2f} | {r.utilization_pct:.1f}% | {r.return_on_allocated_capital_pct or '-'} | {r.risk_contribution_pct or '-'} | ₹{r.cost_contribution_inr:,.2f} | {ws} |"
            )
        return {"md": self._write_md("PS11_CAPITAL_BUDGET_REPORT", "\n".join(lines)), "json": self._write_json("PS11_CAPITAL_BUDGET_REPORT", rep)}

    def export_all_from_master(self, res: StrategyIntelligenceMasterResult) -> Dict[str, Any]:
        paths = {
            "universe": self.export_universe(res.universe_report),
            "eligibility": self.export_eligibility(res.eligibility_report),
            "ranking": self.export_ranking(res.ranking_report),
            "performance": self.export_performance(res.performance_report),
            "correlation": self.export_correlation(res.correlation_report),
            "regime": self.export_regime(res.regime_report),
            "allocation_comparison": self.export_allocation_comparison(res.allocation_comparison),
            "adaptive": self.export_adaptive(res.adaptive_report),
            "portfolio": self.export_multi_portfolio(res.portfolio_report),
            "capital_budget": self.export_capital_budget(res.capital_budget_report),
            "cost_aware": self.export_cost_aware(res.cost_aware_report),
        }
        if res.walk_forward_report:
            paths["walk_forward"] = self.export_walk_forward(res.walk_forward_report)
        if res.robustness_report:
            paths["robustness"] = self.export_robustness(res.robustness_report)

        final_md = [
            "# PS-11 Final Research Report — Multi-Strategy Intelligence & Adaptive Allocation",
            f"- Experiment ID: `{res.experiment_id}` | Span: `{res.start_date}..{res.end_date}` | As-Of: `{res.as_of_date}`",
            f"- Overall Conclusion: **`{res.overall_conclusion.value}`**",
            f"- Research Verdict: {res.research_only_verdict}",
            "",
            "## Summary Highlights",
            f"- Total Registered Strategies: `{res.universe_report.total_strategies}` (Inactive/Unavailable: `{res.universe_report.inactive_or_unavailable_count}`)",
            f"- Equal Weight Net Return (Comparison): `{res.adaptive_report.equal_weight_net_return_pct:.2f}%` vs Combined Adaptive Net: `{res.adaptive_report.adaptive_net_return_pct:.2f}%`",
            f"- Walk-Forward Folds Evaluated: `{len(res.walk_forward_report.folds) if res.walk_forward_report else 0}` | Walk-Forward Conclusion: `{res.walk_forward_report.conclusion.value if res.walk_forward_report else 'NOT_RUN'}`",
            f"- Cost-Aware Erosion: `{res.cost_aware_report.cost_erosion_pct:.2f}%` | Multi-Strategy Portfolio Est. Cost: `₹{res.portfolio_report.estimated_execution_cost_inr:,.2f}`",
        ]
        paths["final_report"] = {"md": self._write_md("PS11_FINAL_RESEARCH_REPORT", "\n".join(final_md))}
        return paths

