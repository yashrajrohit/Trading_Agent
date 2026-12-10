"""
Markdown, JSON & CSV Report Generator for PS-10 Execution Quality Research (Phase 15).
Exports all 11 required report suites cleanly under reports/execution_research/.
"""

import csv
import json
from pathlib import Path
from typing import Dict, List, Optional

from backend.config.settings import settings
from backend.execution_research.schemas import (
    CostDecompositionItem,
    ExecutionDataQualityReport,
    ExecutionRobustnessResult,
    ExecutionWalkForwardResult,
    FillQualityReport,
    LiquidityAnalysisReport,
    MarketImpactReport,
    PortfolioCapacityReport,
    SlippageAnalysisReport,
    StrategyExecutionResearchReport,
    TransactionCostAnalysisReport,
)


class ExecutionResearchReportGenerator:
    """Exports human- and machine-readable PS-10 reports."""

    def __init__(self, output_dir: Optional[Path] = None):
        self.output_dir = output_dir or settings.execution_research_dir
        self.output_dir.mkdir(parents=True, exist_ok=True)

    def _write(self, filename: str, content: str) -> str:
        p = self.output_dir / filename
        p.write_text(content, encoding="utf-8")
        return str(p)

    def export_quality_and_fill_reports(
        self, dq: ExecutionDataQualityReport, fq: FillQualityReport
    ) -> Dict[str, str]:
        qmd = "\n".join([
            "# PS-10 Execution Data Quality Report",
            f"- Audit ID: `{dq.audit_id}` | Scope: `{dq.source_scope}`",
            f"- Total Orders Inspected: `{dq.total_orders_inspected}` (Observed PS-03: `{dq.observed_paper_orders_count}`, Simulated PS-02: `{dq.simulated_backtest_orders_count}`)",
            f"- Total Fills: `{dq.total_fills_inspected}` | Missing L1/L2 Microstructure: `{dq.missing_l1_l2_microstructure}`",
            f"- Valid: `{dq.valid_count}` | Valid w/ Limitations: `{dq.valid_with_limitations_count}` | Incomplete: `{dq.incomplete_count}` | Invalid: `{dq.invalid_count}`",
            "",
            "## Limitations & Provenance Notes",
            *[f"- {n}" for n in dq.notes],
        ])
        fmd = "\n".join([
            "# PS-10 Fill Quality & Order Lifecycle Report",
            f"- Analysis ID: `{fq.analysis_id}` | Provenance: `{fq.provenance.value}`",
            f"- Orders: `{fq.total_orders}` | Filled: `{fq.filled_orders}` | Partial: `{fq.partially_filled_orders}` | Unfilled: `{fq.unfilled_orders}` | Cancelled: `{fq.cancelled_orders}` | Rejected: `{fq.rejected_orders}` | Expired: `{fq.expired_orders}`",
            f"- Mean Fill Ratio: `{fq.mean_fill_ratio}` | Completion Rate %: `{fq.completion_rate_pct}` | Mean Fills/Order: `{fq.mean_fills_per_order}`",
            f"- Simulated Latency (ms): `{fq.mean_simulated_latency_ms}` | Real Exchange Latency: **`{fq.real_exchange_latency_status.value}`**",
            "",
            "## Notes",
            *[f"- {n}" for n in fq.notes],
        ])
        return {
            "quality_md": self._write("PS10_EXECUTION_QUALITY_REPORT.md", qmd),
            "quality_json": self._write("PS10_EXECUTION_QUALITY_REPORT.json", dq.model_dump_json(indent=2)),
            "fill_md": self._write("PS10_FILL_ANALYSIS_REPORT.md", fmd),
            "fill_json": self._write("PS10_FILL_ANALYSIS_REPORT.json", fq.model_dump_json(indent=2)),
        }

    def export_tca_report(
        self, tca: TransactionCostAnalysisReport, items: List[CostDecompositionItem]
    ) -> Dict[str, str]:
        md_lines = [
            "# PS-10 Transaction Cost & Implementation Shortfall Report",
            f"- Analysis ID: `{tca.analysis_id}` | Orders Analyzed: `{tca.total_orders_analyzed}`",
            f"- Total Notional: ₹{tca.total_notional_inr:,.2f} | Mean Cost (bps): `{tca.mean_cost_bps}`",
            f"- Brokerage: ₹{tca.total_brokerage_inr:,.2f} | Statutory Charges: ₹{tca.total_statutory_charges_inr:,.2f} | Slippage: ₹{tca.total_slippage_inr:,.2f}",
            f"- Total Realized Costs: ₹{tca.total_execution_cost_inr:,.2f} | Hypothetical Market Impact Est.: ₹{tca.total_market_impact_estimate_inr:,.2f}",
            f"- Bid-Ask Spread Cost: **`{tca.spread_provenance.value}`**",
            "",
            "## Strategy Breakdown",
            "| Strategy | Orders | Notional (₹) | Statutory + Brok (₹) | Slippage (₹) | Impact Est. (₹) |",
            "|---|---:|---:|---:|---:|---:|",
        ]
        for k, v in sorted(tca.by_strategy.items()):
            md_lines.append(
                f"| `{k}` | {int(v['orders'])} | ₹{v['notional_inr']:,.2f} | ₹{v['tx_cost_inr']:,.2f} | ₹{v['slippage_inr']:,.2f} | ₹{v['impact_est_inr']:,.2f} |"
            )

        csv_p = self.output_dir / "PS10_TRANSACTION_COST_REPORT.csv"
        with open(csv_p, "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(["order_id", "symbol", "side", "strategy_id", "notional_inr", "brokerage_inr", "statutory_inr", "slippage_inr", "impact_est_inr", "total_cost_bps", "provenance"])
            for it in items[:500]:
                w.writerow([it.order_id, it.symbol, it.side, it.strategy_id, it.notional_inr, it.brokerage_inr, it.statutory_charges_inr, it.slippage_cost_inr, it.market_impact_estimate_inr, it.total_cost_bps, it.provenance.value])

        return {
            "tca_md": self._write("PS10_TRANSACTION_COST_REPORT.md", "\n".join(md_lines)),
            "tca_json": self._write("PS10_TRANSACTION_COST_REPORT.json", tca.model_dump_json(indent=2)),
            "tca_csv": str(csv_p),
        }

    def export_slippage_report(self, slip: SlippageAnalysisReport) -> Dict[str, str]:
        md_lines = [
            "# PS-10 Slippage Analysis Report",
            f"- Analysis ID: `{slip.analysis_id}` | Fills Analyzed: `{slip.sample_count}` | Baseline Config: `{slip.configured_baseline_bps} bps`",
            f"- Observed Paper Mean (bps): `{slip.observed_paper_mean_bps}` | Simulated Backtest Mean (bps): `{slip.simulated_mean_bps}` | EOD Model Mean (bps): `{slip.eod_model_mean_bps}`",
            "",
            "## Slippage by Order Type",
            "| Order Type | Count | Mean bps | Median bps | P95 bps | Adverse % | Total INR | Provenance |",
            "|---|---:|---:|---:|---:|---:|---:|---|",
        ]
        csv_p = self.output_dir / "PS10_SLIPPAGE_REPORT.csv"
        with open(csv_p, "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(["scope", "group_key", "count", "mean_bps", "median_bps", "p95_bps", "adverse_pct", "total_slippage_inr", "provenance"])
            for g in slip.by_order_type:
                md_lines.append(
                    f"| `{g.group_key}` | {g.count} | {g.mean_bps} | {g.median_bps} | {g.p95_bps} | {g.adverse_pct}% | ₹{g.total_slippage_inr:,.2f} | `{g.provenance.value}` |"
                )
                w.writerow(["ORDER_TYPE", g.group_key, g.count, g.mean_bps, g.median_bps, g.p95_bps, g.adverse_pct, g.total_slippage_inr, g.provenance.value])
            for g in slip.by_strategy:
                w.writerow(["STRATEGY", g.group_key, g.count, g.mean_bps, g.median_bps, g.p95_bps, g.adverse_pct, g.total_slippage_inr, g.provenance.value])

        return {
            "slippage_md": self._write("PS10_SLIPPAGE_REPORT.md", "\n".join(md_lines)),
            "slippage_json": self._write("PS10_SLIPPAGE_REPORT.json", slip.model_dump_json(indent=2)),
            "slippage_csv": str(csv_p),
        }

    def export_liquidity_report(self, liq: LiquidityAnalysisReport) -> Dict[str, str]:
        md_lines = [
            "# PS-10 Historical Liquidity & Participation Capacity Report",
            f"- Analysis ID: `{liq.analysis_id}` | As-Of Date: `{liq.as_of_date}` | Lookback Sessions: `{liq.lookback_sessions}` | Cap: `{liq.safe_participation_cap_pct}% ADV`",
            f"- Tiers: `{liq.tier_counts}`",
            "",
            "| Symbol | Tier | ADV Shares | ADV INR (Cr) | Daily Vol % | 1D Capacity (₹ Cr) |",
            "|---|---|---:|---:|---:|---:|",
        ]
        csv_p = self.output_dir / "PS10_LIQUIDITY_REPORT.csv"
        with open(csv_p, "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(["symbol", "tier", "adv_shares", "adv_value_inr", "median_value_inr", "ann_vol_pct", "cap_1d_inr", "provenance"])
            for it in sorted(liq.items, key=lambda x: x.adv_value_inr or 0.0, reverse=True):
                adv_cr = round((it.adv_value_inr or 0.0) / 1e7, 2)
                cap_cr = round((it.max_1d_capacity_inr_at_cap or 0.0) / 1e7, 2)
                if len(md_lines) < 35:
                    md_lines.append(
                        f"| `{it.symbol}` | `{it.liquidity_tier.value}` | {it.adv_shares or 0:,.0f} | ₹{adv_cr:,.2f} | {it.annualized_price_vol_pct or '-'} | ₹{cap_cr:,.2f} |"
                    )
                w.writerow([it.symbol, it.liquidity_tier.value, it.adv_shares, it.adv_value_inr, it.median_daily_value_inr, it.annualized_price_vol_pct, it.max_1d_capacity_inr_at_cap, it.provenance.value])

        return {
            "liquidity_md": self._write("PS10_LIQUIDITY_REPORT.md", "\n".join(md_lines)),
            "liquidity_json": self._write("PS10_LIQUIDITY_REPORT.json", liq.model_dump_json(indent=2)),
            "liquidity_csv": str(csv_p),
        }

    def export_market_impact_report(self, imp: MarketImpactReport) -> Dict[str, str]:
        md_lines = [
            "# PS-10 Market Impact Sensitivity Report",
            f"- Report ID: `{imp.report_id}` | Date: `{imp.as_of_date}` | Calibration Eligible: `{imp.calibration_eligible}` (Observed={imp.observed_calibration_samples} / Min={imp.min_calibration_required})",
            "",
            "| Symbol | Qty | Participation % | Model Type | Impact (bps) | Est. Impact (₹) | Provenance |",
            "|---|---:|---:|---|---:|---:|---|",
        ]
        for e in imp.estimates:
            md_lines.append(
                f"| `{e.symbol}` | {e.order_quantity} | {e.participation_rate_pct or '-'} | `{e.model_type.value}` | {e.estimated_impact_bps or '-'} | ₹{e.estimated_impact_cost_inr or 0:,.2f} | `{e.provenance.value}` |"
            )
        return {
            "impact_md": self._write("PS10_MARKET_IMPACT_REPORT.md", "\n".join(md_lines)),
            "impact_json": self._write("PS10_MARKET_IMPACT_REPORT.json", imp.model_dump_json(indent=2)),
        }

    def export_strategy_and_policy_reports(self, rep: StrategyExecutionResearchReport) -> Dict[str, str]:
        pol_md = [
            "# PS-10 Execution Policy Comparison Report",
            f"- Experiment ID: `{rep.experiment_id}` | Strategy: `{rep.strategy_id}` | Period: `{rep.start_date}..{rep.end_date}`",
            "",
            "| Policy | Trades | Skipped | Gross P&L (₹) | Tx+Slip Costs (₹) | Net P&L (₹) | Missed Win Opp. (₹) | Diff vs Base (₹) | Viability Status |",
            "|---|---:|---:|---:|---:|---:|---:|---:|---|",
        ]
        csv_pol = self.output_dir / "PS10_EXECUTION_POLICY_COMPARISON.csv"
        with open(csv_pol, "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(["policy_id", "trades", "skipped", "gross_pnl", "all_in_cost", "net_pnl", "missed_winners_inr", "diff_vs_base", "viability_status"])
            for r in rep.rows:
                pol_md.append(
                    f"| `{r.policy_id}` | {r.total_trades} | {r.unexecuted_or_skipped_signals} | ₹{r.gross_pnl_inr:,.2f} | "
                    f"₹{r.total_all_in_cost_inr:,.2f} | ₹{r.net_pnl_inr:,.2f} | ₹{r.opportunity_cost_missed_winners_inr:,.2f} | "
                    f"₹{r.net_diff_vs_baseline_inr:+,.2f} | `{r.viability_status.value}` |"
                )
                w.writerow([r.policy_id, r.total_trades, r.unexecuted_or_skipped_signals, r.gross_pnl_inr, r.total_all_in_cost_inr, r.net_pnl_inr, r.opportunity_cost_missed_winners_inr, r.net_diff_vs_baseline_inr, r.viability_status.value])

        strat_md = list(pol_md)
        strat_md[0] = "# PS-10 Strategy Execution Research & Cost Stress Report"
        if rep.cost_stress_summary:
            strat_md.extend([
                "",
                "## Cost & Slippage Multiplier Stress (`1x / 1.5x / 2x / 3x`)",
                "| Multiplier | Slippage bps | Trades | Gross P&L (₹) | Costs+Slip (₹) | Net P&L (₹) | Sharpe | Viability |",
                "|---:|---:|---:|---:|---:|---:|---:|---|",
            ])
            for s in rep.cost_stress_summary:
                strat_md.append(
                    f"| {s['cost_multiplier']}x | {s['slippage_bps']} | {s['trades']} | ₹{s['gross_pnl_inr']:,.2f} | "
                    f"₹{s['total_costs_plus_slip_inr']:,.2f} | ₹{s['net_pnl_inr']:,.2f} | {s['sharpe']} | `{s['viability']}` |"
                )

        csv_str = self.output_dir / "PS10_STRATEGY_EXECUTION_RESEARCH.csv"
        with open(csv_str, "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(["multiplier", "slippage_bps", "trades", "gross_pnl_inr", "costs_plus_slip_inr", "net_pnl_inr", "sharpe", "viability"])
            for s in rep.cost_stress_summary:
                w.writerow([s["cost_multiplier"], s["slippage_bps"], s["trades"], s["gross_pnl_inr"], s["total_costs_plus_slip_inr"], s["net_pnl_inr"], s["sharpe"], s["viability"]])

        return {
            "policy_md": self._write("PS10_EXECUTION_POLICY_COMPARISON.md", "\n".join(pol_md)),
            "policy_json": self._write("PS10_EXECUTION_POLICY_COMPARISON.json", rep.model_dump_json(indent=2)),
            "policy_csv": str(csv_pol),
            "strategy_md": self._write("PS10_STRATEGY_EXECUTION_RESEARCH.md", "\n".join(strat_md)),
            "strategy_json": self._write("PS10_STRATEGY_EXECUTION_RESEARCH.json", rep.model_dump_json(indent=2)),
            "strategy_csv": str(csv_str),
        }

    def export_walk_forward_report(self, wf: ExecutionWalkForwardResult) -> Dict[str, str]:
        md_lines = [
            "# PS-10 Execution Policy Walk-Forward Report",
            f"- Experiment ID: `{wf.experiment_id}` | Strategy: `{wf.strategy_id}` | Span: `{wf.start_date}..{wf.end_date}` | Holdout: `{wf.holdout_start}..{wf.holdout_end}`",
            "",
            "| Fold / Holdout | Policy | Trades | Net P&L (₹) | Costs+Slip (₹) | Viability |",
            "|---|---|---:|---:|---:|---|",
        ]
        for f in wf.folds:
            for r in f.policy_rows:
                md_lines.append(f"| Fold {f.fold_index} (`{f.test_start}..{f.test_end}`) | `{r.policy_id}` | {r.total_trades} | ₹{r.net_pnl_inr:,.2f} | ₹{r.total_all_in_cost_inr:,.2f} | `{r.viability_status.value}` |")
        for r in wf.holdout_rows:
            md_lines.append(f"| HOLDOUT (`{wf.holdout_start}..{wf.holdout_end}`) | `{r.policy_id}` | {r.total_trades} | ₹{r.net_pnl_inr:,.2f} | ₹{r.total_all_in_cost_inr:,.2f} | `{r.viability_status.value}` |")
        return {
            "wf_md": self._write("PS10_WALK_FORWARD_REPORT.md", "\n".join(md_lines)),
            "wf_json": self._write("PS10_WALK_FORWARD_REPORT.json", wf.model_dump_json(indent=2)),
        }

    def export_robustness_report(self, rob: ExecutionRobustnessResult) -> Dict[str, str]:
        md_lines = [
            "# PS-10 Execution Cost & Liquidity Robustness Report",
            f"- Experiment ID: `{rob.experiment_id}` | Strategy: `{rob.strategy_id}` | Period: `{rob.start_date}..{rob.end_date}`",
            "",
            "| Scenario | Cost Mult | Slip bps | ADV Cap % | Gross P&L (₹) | Tx+Slip (₹) | Net P&L (₹) | Viability |",
            "|---|---:|---:|---:|---:|---:|---:|---|",
        ]
        for s in rob.scenarios:
            md_lines.append(
                f"| `{s.scenario_name}` | {s.cost_multiplier}x | {s.slippage_bps} | {s.participation_cap_pct}% | "
                f"₹{s.gross_pnl_inr:,.2f} | ₹{s.total_costs_inr + s.total_slippage_inr:,.2f} | ₹{s.net_pnl_inr:,.2f} | `{s.viability_status.value}` |"
            )
        return {
            "rob_md": self._write("PS10_ROBUSTNESS_REPORT.md", "\n".join(md_lines)),
            "rob_json": self._write("PS10_ROBUSTNESS_REPORT.json", rob.model_dump_json(indent=2)),
        }

    def export_portfolio_capacity_report(self, cap: PortfolioCapacityReport) -> Dict[str, str]:
        md_lines = [
            "# PS-10 PS-09 Portfolio Execution Capacity Report",
            f"- Analysis ID: `{cap.analysis_id}` | PS-09 Allocation Run: `{cap.ps09_allocation_run_id}` (`ps09_allocations_mutated={cap.ps09_allocations_mutated}`)",
            f"- Invested Capital: ₹{cap.invested_capital_inr:,.2f} | All-In Cost: ₹{cap.total_all_in_cost_inr:,.2f} (`{cap.total_cost_bps_of_invested} bps`) | Est. Portfolio 5% ADV Capacity: ₹{cap.portfolio_capacity_5pct_adv_inr or 0:,.2f}",
            f"- Max Liquidation Duration (days): `{cap.max_days_to_liquidate}` | Bottlenecks: `{cap.bottleneck_symbols}`",
            "",
            "| Symbol | Shares | Value (₹) | ADV Shares | Participation % | Days | Tx+Slip+Impact (₹) |",
            "|---|---:|---:|---:|---:|---:|---:|",
        ]
        for p in cap.positions:
            md_lines.append(
                f"| `{p.symbol}` | {p.target_shares} | ₹{p.allocated_capital_inr:,.2f} | {p.adv_shares or 0:,.0f} | "
                f"{p.participation_pct or '-'}% | {p.estimated_days_to_complete or '-'} | ₹{p.total_all_in_cost_inr:,.2f} |"
            )
        return {
            "cap_md": self._write("PS10_PORTFOLIO_CAPACITY_REPORT.md", "\n".join(md_lines)),
            "cap_json": self._write("PS10_PORTFOLIO_CAPACITY_REPORT.json", cap.model_dump_json(indent=2)),
        }

