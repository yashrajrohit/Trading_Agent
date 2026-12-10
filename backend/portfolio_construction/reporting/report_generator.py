"""
Markdown, JSON & CSV Report Generator for PS-09 Portfolio Construction (Phase 13).
Exports all 8 required files under reports/portfolio_construction/.
"""

import csv
import json
from pathlib import Path
from typing import Dict, List, Optional

from backend.config.settings import settings
from backend.portfolio_construction.schemas import (
    CandidateAggregationReport,
    CapitalAllocationPlan,
    CorrelationAnalysisReport,
    PortfolioRiskReport,
    PortfolioResearchComparison,
    PortfolioRobustnessResult,
    PortfolioWalkForwardResult,
    RankedCandidate,
    RebalanceResult,
)


class PortfolioConstructionReportGenerator:
    """Writes reproducible human- and machine-readable PS-09 reports."""

    def __init__(self, output_dir: Optional[Path] = None):
        self.output_dir = output_dir or settings.portfolio_construction_dir
        self.output_dir.mkdir(parents=True, exist_ok=True)

    def _write(self, filename: str, content: str) -> str:
        p = self.output_dir / filename
        p.write_text(content, encoding="utf-8")
        return str(p)

    def export_candidate_report(
        self,
        agg: CandidateAggregationReport,
        ranked: Optional[List[RankedCandidate]] = None,
    ) -> Dict[str, str]:
        rank_map = {r.symbol: r for r in (ranked or [])}
        md_lines = [
            "# PS-09 Candidate Aggregation & Ranking Report",
            f"- Report ID: `{agg.report_id}` | Decision Date: `{agg.decision_date}`",
            f"- Raw Candidates: `{agg.total_raw_candidates}` | Eligible: `{agg.eligible_count}` | "
            f"Eligible w/ Limitations: `{agg.eligible_with_limitations_count}` | Rejected: `{agg.rejected_count}`",
            f"- Duplicates Merged: `{agg.duplicate_signals_merged}` | Conflicts: `{agg.conflicting_signals_detected}`",
            "",
            "| Rank | Symbol | Strategy | Status | Score | Industry | Missing Inputs / Notes |",
            "|---:|---|---|---|---:|---|---|",
        ]
        for c in agg.candidates:
            rk = rank_map.get(c.symbol)
            rk_pos = rk.rank if rk else "-"
            rk_sc = f"{rk.total_score:.2f}" if rk else "-"
            notes = "; ".join([r.value for r in c.rejection_reasons] + c.limitations[:2]) or "Clean"
            md_lines.append(
                f"| {rk_pos} | `{c.symbol}` | `{c.strategy_id}` | `{c.eligibility_status.value}` | "
                f"{rk_sc} | `{c.industry or 'MISSING'}` | {notes} |"
            )

        payload = {
            "aggregation": agg.model_dump(mode="json"),
            "rankings": [r.model_dump(mode="json") for r in (ranked or [])],
        }
        return {
            "markdown": self._write("PS09_CANDIDATE_REPORT.md", "\n".join(md_lines)),
            "json": self._write("PS09_CANDIDATE_REPORT.json", json.dumps(payload, indent=2)),
        }

    def export_correlation_report(self, corr: CorrelationAnalysisReport) -> Dict[str, str]:
        md_lines = [
            "# PS-09 Correlation & Cluster Analysis Report",
            f"- Estimation Date: `{corr.estimation_date}` | Symbols: `{len(corr.symbols)}` | "
            f"Mean Pairwise Corr: `{corr.mean_pairwise_correlation}`",
            "",
            "## Highest Correlated Pairs",
            "| Symbol A | Symbol B | Correlation | Severity |",
            "|---|---|---:|---|",
        ]
        for pw in corr.highest_correlated_pairs[:15]:
            md_lines.append(f"| `{pw.symbol_a}` | `{pw.symbol_b}` | {pw.correlation:.4f} | `{pw.severity}` |")
        if not corr.highest_correlated_pairs:
            md_lines.append("| None | - | - | No pairs >= threshold |")

        if corr.highly_correlated_clusters:
            md_lines.extend(["", "## Correlated Clusters", *[f"- {cl}" for cl in corr.highly_correlated_clusters]])

        # CSV export
        csv_path = self.output_dir / "PS09_CORRELATION_MATRIX.csv"
        with open(csv_path, "w", newline="", encoding="utf-8") as f:
            writer = csv.writer(f)
            writer.writerow(["symbol"] + corr.symbols)
            for sym, row in zip(corr.symbols, corr.correlation_matrix):
                writer.writerow([sym] + row)

        return {
            "markdown": self._write("PS09_CORRELATION_REPORT.md", "\n".join(md_lines)),
            "json": self._write("PS09_CORRELATION_REPORT.json", corr.model_dump_json(indent=2)),
            "csv": str(csv_path),
        }

    def export_allocation_and_risk_reports(self, plan: CapitalAllocationPlan) -> Dict[str, str]:
        if not plan.constraint_validation.is_feasible:
            status_banner = "**`INFEASIBLE (HARD CONSTRAINT VIOLATIONS DETECTED)`**"
        else:
            status_banner = f"**`{plan.solver_status.value}`**"

        md_lines = [
            "# PS-09 Portfolio Capital Allocation Report",
            f"- Allocation Run ID: `{plan.allocation_run_id}` | Mode: `{plan.operating_mode.value}` | Date: `{plan.decision_date}`",
            f"- Optimizer: `{plan.optimizer_used.value}` | Status: {status_banner} | Fallback Used: `{plan.fallback_used}`",
            f"- Total Capital: ₹{plan.total_capital_inr:,.2f} | Invested: ₹{plan.invested_capital_inr:,.2f} | "
            f"Cash Reserve: ₹{plan.cash_reserve_inr:,.2f} ({plan.cash_reserve_pct:.2f}%)",
            f"- Est. Transaction Costs: ₹{plan.total_estimated_costs_inr:,.2f} | Est. Slippage: ₹{plan.total_estimated_slippage_inr:,.2f} | "
            f"Aggregate Stop-Loss Risk: ₹{plan.total_stop_loss_risk_inr:,.2f}",
            f"- Config Hash: `{plan.config_hash}` | Dataset Hash: `{plan.dataset_hash}`",
            "",
            "## Position Allocations",
            "| Symbol | Strategy | Industry | Target % | Actual % | Price (₹) | Shares | Value (₹) | SL Risk (₹) | Risk Share % |",
            "|---|---|---|---:|---:|---:|---:|---:|---:|---:|",
        ]
        for a in plan.allocations:
            md_lines.append(
                f"| `{a.symbol}` | `{a.strategy_id}` | `{a.industry or 'MISSING'}` | {a.target_weight*100:.2f}% | "
                f"{a.actual_weight*100:.2f}% | {a.entry_price:.2f} | {a.target_shares} | "
                f"{a.allocated_capital_inr:,.2f} | {a.stop_loss_risk_inr:,.2f} | {a.risk_contribution_pct:.2f}% |"
            )

        md_lines.extend(["", "## Constraint Checks"])
        for chk in plan.constraint_validation.checks:
            md_lines.append(f"- [{ 'PASS' if chk.passed else 'FAIL' }] `{chk.constraint_name}` ({chk.severity}): {chk.details}")

        out = {
            "allocation_markdown": self._write("PS09_ALLOCATION_REPORT.md", "\n".join(md_lines)),
            "allocation_json": self._write("PS09_ALLOCATION_REPORT.json", plan.model_dump_json(indent=2)),
        }

        if plan.portfolio_risk is not None:
            pr: PortfolioRiskReport = plan.portfolio_risk
            rmd = [
                "# PS-09 Portfolio Risk Contribution Report",
                f"- Estimation Date: `{pr.estimation_date}` | Ann Volatility: `{pr.portfolio_volatility_annual_pct:.2f}%` | "
                f"Diversification Ratio: `{pr.diversification_ratio}` | Effective N: `{pr.effective_n_positions}`",
                f"- Top Risk Contributor: `{pr.top_risk_contributor_symbol}`",
                "",
                "## Position Risk Decomposition",
                "| Symbol | Weight % | Ann Vol % | Marginal RC % | Component RC % | Share of Total Risk % |",
                "|---|---:|---:|---:|---:|---:|",
            ]
            for r in pr.position_risks:
                rmd.append(
                    f"| `{r.symbol}` | {r.weight*100:.2f}% | {r.volatility_annual_pct or 0:.2f}% | "
                    f"{r.marginal_risk_contribution:.4f}% | {r.component_risk_contribution:.4f}% | {r.pct_of_total_risk:.2f}% |"
                )
            rmd.extend(["", "## Industry Concentration", *[f"- `{k}`: {v:.2f}%" for k, v in sorted(pr.industry_weights_pct.items())]])
            out["risk_markdown"] = self._write("PS09_PORTFOLIO_RISK_REPORT.md", "\n".join(rmd))
            out["risk_json"] = self._write("PS09_PORTFOLIO_RISK_REPORT.json", pr.model_dump_json(indent=2))
        return out

    def export_rebalance_report(self, reb: RebalanceResult) -> Dict[str, str]:
        md_lines = [
            "# PS-09 Rebalance Simulation Report",
            f"- Rebalance ID: `{reb.rebalance_id}` | Mode: `{reb.rebalance_mode.value}` | Date: `{reb.decision_date}`",
            f"- Should Rebalance: `{reb.should_rebalance}` | Turnover: `{reb.estimated_turnover_pct:.2f}%` | "
            f"Paper Executed: `{reb.paper_execution_performed}`",
            f"- Equity: ₹{reb.current_equity_inr:,.2f} | Starting Cash: ₹{reb.current_cash_inr:,.2f} | Post Cash: ₹{reb.post_rebalance_cash_inr:,.2f}",
            f"- Est. Costs: ₹{reb.estimated_total_costs_inr:,.2f} | Est. Slippage: ₹{reb.estimated_total_slippage_inr:,.2f}",
            "",
            "| Symbol | Action | Cur Shares | Tgt Shares | Delta | Cur W% | Tgt W% | Value (₹) | Costs (₹) | Reason |",
            "|---|---|---:|---:|---:|---:|---:|---:|---:|---|",
        ]
        for p in reb.order_proposals:
            md_lines.append(
                f"| `{p.symbol}` | `{p.action}` | {p.current_shares} | {p.target_shares} | {p.delta_shares:+d} | "
                f"{p.current_weight_pct:.2f}% | {p.target_weight_pct:.2f}% | {p.trade_value_inr:,.2f} | "
                f"{p.estimated_transaction_cost_inr:.2f} | {p.reason} |"
            )
        return {
            "markdown": self._write("PS09_REBALANCING_REPORT.md", "\n".join(md_lines)),
            "json": self._write("PS09_REBALANCING_REPORT.json", reb.model_dump_json(indent=2)),
        }

    def export_research_comparison_report(self, comp: PortfolioResearchComparison) -> Dict[str, str]:
        md_lines = [
            "# PS-09 Portfolio Allocator Comparison Report",
            f"- Experiment ID: `{comp.experiment_id}` | Period: `{comp.start_date}..{comp.end_date}` | "
            f"Capital: ₹{comp.initial_capital_inr:,.2f} | Survivorship-Clean: `{comp.is_survivorship_bias_free}`",
            "",
            "| Optimizer | Return % | CAGR % | Ann Vol % | Sharpe | Max DD % | Avg Turnover % | Avg Cash % | Costs (₹) | Excess vs EW % | Fallbacks |",
            "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
        ]
        csv_path = self.output_dir / "PS09_RESEARCH_COMPARISON.csv"
        with open(csv_path, "w", newline="", encoding="utf-8") as f:
            writer = csv.writer(f)
            writer.writerow([
                "optimizer", "total_return_pct", "cagr_pct", "ann_vol_pct", "sharpe", "max_dd_pct",
                "mean_turnover_pct", "avg_cash_pct", "total_costs_inr", "excess_vs_ew_pct", "fallback_count",
            ])
            for r in comp.method_results:
                md_lines.append(
                    f"| `{r.optimizer_name.value}` | {r.total_return_pct:+.2f}% | {r.cagr_pct if r.cagr_pct is not None else '-'} | "
                    f"{r.annualized_volatility_pct if r.annualized_volatility_pct is not None else '-'} | "
                    f"{r.sharpe_ratio if r.sharpe_ratio is not None else '-'} | {r.maximum_drawdown_pct:.2f}% | "
                    f"{r.mean_turnover_pct:.2f}% | {r.average_cash_pct:.2f}% | ₹{r.total_transaction_costs_inr:,.2f} | "
                    f"{r.excess_vs_equal_weight_pct if r.excess_vs_equal_weight_pct is not None else 0:+.2f}% | {r.fallback_count} |"
                )
                writer.writerow([
                    r.optimizer_name.value, r.total_return_pct, r.cagr_pct, r.annualized_volatility_pct,
                    r.sharpe_ratio, r.maximum_drawdown_pct, r.mean_turnover_pct, r.average_cash_pct,
                    r.total_transaction_costs_inr, r.excess_vs_equal_weight_pct, r.fallback_count,
                ])

        md_lines.extend(["", "## Limitations", *[f"- {l}" for l in comp.limitations]])
        return {
            "markdown": self._write("PS09_RESEARCH_COMPARISON.md", "\n".join(md_lines)),
            "json": self._write("PS09_RESEARCH_COMPARISON.json", comp.model_dump_json(indent=2)),
            "csv": str(csv_path),
        }

    def export_walk_forward_report(self, wf: PortfolioWalkForwardResult) -> Dict[str, str]:
        md_lines = [
            "# PS-09 Walk-Forward & Untouched Holdout Report",
            f"- Experiment ID: `{wf.experiment_id}` | Span: `{wf.start_date}..{wf.end_date}` | "
            f"Untouched Holdout: `{wf.holdout_start}..{wf.holdout_end}`",
            "",
            "## Aggregate Out-of-Sample Fold Summary",
            "| Optimizer | Mean Fold Return % | Worst Fold Max DD % | Mean Sharpe | Avg Turnover % | Total Costs (₹) |",
            "|---|---:|---:|---:|---:|---:|",
        ]
        for r in wf.aggregate_oos_metrics:
            md_lines.append(
                f"| `{r.optimizer_name.value}` | {r.total_return_pct:+.2f}% | {r.maximum_drawdown_pct:.2f}% | "
                f"{r.sharpe_ratio if r.sharpe_ratio is not None else '-'} | {r.mean_turnover_pct:.2f}% | ₹{r.total_transaction_costs_inr:,.2f} |"
            )
        if wf.holdout_metrics:
            md_lines.extend([
                "",
                f"## Untouched Holdout Evaluation (`{wf.holdout_start}..{wf.holdout_end}`)",
                "| Optimizer | Return % | Max DD % | Sharpe | Costs (₹) |",
                "|---|---:|---:|---:|---:|",
            ])
            for r in wf.holdout_metrics:
                md_lines.append(
                    f"| `{r.optimizer_name.value}` | {r.total_return_pct:+.2f}% | {r.maximum_drawdown_pct:.2f}% | "
                    f"{r.sharpe_ratio if r.sharpe_ratio is not None else '-'} | ₹{r.total_transaction_costs_inr:,.2f} |"
                )
        return {
            "markdown": self._write("PS09_WALK_FORWARD_REPORT.md", "\n".join(md_lines)),
            "json": self._write("PS09_WALK_FORWARD_REPORT.json", wf.model_dump_json(indent=2)),
        }

    def export_robustness_report(self, rob: PortfolioRobustnessResult) -> Dict[str, str]:
        md_lines = [
            "# PS-09 Portfolio Robustness Sensitivity Report",
            f"- Experiment ID: `{rob.experiment_id}` | Period: `{rob.start_date}..{rob.end_date}`",
            "",
            "| Scenario | Optimizer | Return % | Max DD % | Sharpe | Turnover % | Fallbacks | Notes |",
            "|---|---|---:|---:|---:|---:|---:|---|",
        ]
        for s in rob.scenarios:
            md_lines.append(
                f"| `{s.scenario_name}` | `{s.optimizer_name.value}` | {s.total_return_pct:+.2f}% | "
                f"{s.maximum_drawdown_pct:.2f}% | {s.sharpe_ratio if s.sharpe_ratio is not None else '-'} | "
                f"{s.mean_turnover_pct:.2f}% | {s.fallback_count} | {s.notes} |"
            )
        return {
            "markdown": self._write("PS09_ROBUSTNESS_REPORT.md", "\n".join(md_lines)),
            "json": self._write("PS09_ROBUSTNESS_REPORT.json", rob.model_dump_json(indent=2)),
        }

