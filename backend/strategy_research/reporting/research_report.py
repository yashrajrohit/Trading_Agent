"""
Atomic Reproducible Research Report Generator for PS-07 Strategy Research Engine.
Exports non-overwriting JSON, Markdown, and CSV reports organized under
`reports/strategy_research/<category>/`. Never hides negative results or universe limits.
"""

import csv
import io
import json
from pathlib import Path
from typing import Any, Dict, List, Optional

from backend.config.settings import settings
from backend.strategy_research.schemas import (
    BaselineStrategyReport,
    OutOfSampleResult,
    ParameterSearchResult,
    PromotionDecision,
    RegimeAnalysisResult,
    ResearchExperiment,
    RobustnessResult,
    StatisticalValidationResult,
    WalkForwardResult,
)
from backend.utils.helpers import atomic_write, get_current_ist_time


class ResearchReportGenerator:
    """Produces atomic, version-tagged Markdown/JSON/CSV research reports."""

    def __init__(self, output_dir: Optional[Path] = None):
        self.base_dir = Path(output_dir or settings.strategy_research_dir)
        self.base_dir.mkdir(parents=True, exist_ok=True)

    @staticmethod
    def _write_text(path: Path, text: str) -> None:
        atomic_write(path, lambda tmp: tmp.write_text(text, encoding="utf-8"))

    def export_report(
        self,
        category: str,
        experiment: ResearchExperiment,
        payload: Dict[str, Any],
        markdown_body: str,
        csv_rows: Optional[List[Dict[str, Any]]] = None,
    ) -> Dict[str, str]:
        cat_dir = self.base_dir / category
        cat_dir.mkdir(parents=True, exist_ok=True)
        tag = f"{experiment.experiment_id}_{get_current_ist_time().strftime('%Y%m%d_%H%M%S')}"
        paths: Dict[str, str] = {}

        envelope = {
            "experiment_id": experiment.experiment_id,
            "experiment_type": experiment.experiment_type.value,
            "strategy_id": experiment.strategy_id,
            "strategy_version_id": experiment.strategy_version_id,
            "experiment_config_hash": experiment.experiment_config_hash,
            "data_manifest_hash": experiment.data_manifest_hash,
            "period": f"{experiment.start_date}..{experiment.end_date}",
            "random_seed": experiment.random_seed,
            "eligibility_status": experiment.eligibility_status.value,
            "is_survivorship_bias_free": experiment.is_survivorship_bias_free,
            "universe_method": experiment.manifest.universe_method,
            "generated_at": get_current_ist_time().isoformat(),
            "results": payload,
        }

        p_json = cat_dir / f"{tag}.json"
        self._write_text(p_json, json.dumps(envelope, indent=2, default=str))
        paths["json"] = str(p_json)

        p_md = cat_dir / f"{tag}.md"
        self._write_text(p_md, markdown_body)
        paths["markdown"] = str(p_md)

        if csv_rows:
            buf = io.StringIO()
            fieldnames = list(csv_rows[0].keys())
            writer = csv.DictWriter(buf, fieldnames=fieldnames)
            writer.writeheader()
            for r in csv_rows:
                writer.writerow(r)
            p_csv = cat_dir / f"{tag}.csv"
            self._write_text(p_csv, buf.getvalue())
            paths["csv"] = str(p_csv)

        return paths

    @staticmethod
    def render_baseline_markdown(exp: ResearchExperiment, rep: BaselineStrategyReport) -> str:
        m = rep.metrics
        lines = [
            f"# PS-07 Baseline Strategy Report: `{rep.strategy_id}`",
            f"- **Experiment ID**: `{exp.experiment_id}` | **Run ID**: `{rep.run_id}`",
            f"- **Strategy Version**: `{exp.strategy_version_id}` (Config Hash: `{exp.strategy_config_hash}`)",
            f"- **Period**: `{exp.start_date}` to `{exp.end_date}` | **Universe**: `{exp.universe_id}` (`{exp.manifest.universe_method}`, SurvivorshipBiasFree=`{exp.is_survivorship_bias_free}`)",
            f"- **Data Eligibility**: `{exp.eligibility_status.value}` (Manifest Hash: `{exp.data_manifest_hash}`)",
            "",
            "## Performance Metrics",
            f"- Trades: {m.total_trades} (Wins: {m.winning_trades} / Losses: {m.losing_trades} | Win Rate: {m.win_rate_pct}%)",
            f"- Net P&L: ₹{m.net_pnl:,.2f} ({m.total_return_pct:+.2f}%) | Gross P&L: ₹{m.gross_pnl:,.2f}",
            f"- Costs + Slippage: ₹{m.total_transaction_costs + m.total_slippage_cost:,.2f} (Txn ₹{m.total_transaction_costs:,.2f}, Slippage ₹{m.total_slippage_cost:,.2f})",
            f"- Max Drawdown: {m.maximum_drawdown_pct:.2f}% | Profit Factor: {m.profit_factor} | Sharpe: {m.sharpe_ratio}",
            f"- Benchmark Return ({exp.benchmark_id}): {m.benchmark_return_pct}%",
            "",
            "## Diagnostics & Limitations",
        ]
        for d in rep.diagnostics + exp.eligibility.limitations:
            lines.append(f"- {d}")
        return "\n".join(lines)

    @staticmethod
    def render_walk_forward_markdown(exp: ResearchExperiment, wf: WalkForwardResult) -> str:
        lines = [
            f"# PS-07 Walk-Forward Validation Report: `{wf.strategy_id}`",
            f"- **Experiment ID**: `{exp.experiment_id}` | **Window Mode**: `{wf.window_mode}` | **Seed**: `{exp.random_seed}`",
            f"- **Folds**: {wf.completed_folds_count}/{wf.folds_count} completed | **Profitable Folds**: {wf.profitable_folds_count} ({wf.fold_consistency_pct}%)",
            f"- **Aggregate OOS Trades**: {wf.aggregate_test_trades} | **Aggregate OOS Net P&L**: ₹{wf.aggregate_test_net_pnl:,.2f} | **Expectancy**: {wf.aggregate_test_expectancy_inr}",
            f"- **Parameter Stability**: {wf.parameter_stability_score} ({wf.distinct_selected_param_sets} distinct parameter sets selected)",
            "",
            "## Fold Breakdown",
            "| Fold | Train | Validation | Test | Selected Hash | Test Trades | Test Net P&L | Test Return % | Max DD % |",
            "|---:|---|---|---|---|---:|---:|---:|---:|",
        ]
        for f in wf.folds:
            tm = f.test_metrics
            lines.append(
                f"| {f.fold_index} | {f.train_start}..{f.train_end} | {f.validation_start}..{f.validation_end} | "
                f"{f.test_start}..{f.test_end} | `{f.selected_config_hash or 'N/A'}` | "
                f"{tm.total_trades if tm else 0} | ₹{tm.net_pnl:,.2f} | {tm.total_return_pct:.2f}% | {tm.maximum_drawdown_pct:.2f}% |"
                if tm
                else f"| {f.fold_index} | {f.train_start}..{f.train_end} | ... | ... | FAILED | 0 | 0 | 0 | 0 |"
            )
        return "\n".join(lines)

    @staticmethod
    def render_robustness_markdown(exp: ResearchExperiment, rob: RobustnessResult) -> str:
        lines = [
            f"# PS-07 Robustness Report: `{rob.strategy_id}`",
            f"- **Classification**: `{rob.classification.value}` | **Profitable Neighbor Fraction**: {rob.profitable_neighbor_fraction} | **Survives >=20bps Cost Stress**: {rob.survives_high_cost_stress}",
            "",
            "## Scenarios",
            "| Scenario | Type | Trades | Net P&L | Return % | Max DD % | Costs + Slippage |",
            "|---|---|---:|---:|---:|---:|---:|",
        ]
        for p in rob.parameter_neighbors + rob.cost_scenarios + rob.execution_scenarios:
            lines.append(
                f"| {p.scenario_name} | {p.scenario_type} | {p.total_trades} | ₹{p.net_pnl:,.2f} | {p.total_return_pct:.2f}% | {p.maximum_drawdown_pct:.2f}% | ₹{p.total_costs:,.2f} |"
            )
        return "\n".join(lines)

    @staticmethod
    def render_comparison_markdown(comparisons: List[Dict[str, Any]], start_date: str, end_date: str) -> str:
        lines = [
            "# PS-07 Multi-Strategy Comparison Report",
            f"- **Period**: `{start_date}` to `{end_date}`",
            "- **Ranking Policy**: Composite risk-adjusted & drawdown-penalized score (never returns-only).",
            "",
            "| Strategy | Trades | Net Return % | Net P&L | Max DD % | Sharpe | Expectancy | Costs | Score |",
            "|---|---:|---:|---:|---:|---:|---:|---:|---:|",
        ]
        for c in comparisons:
            lines.append(
                f"| {c['strategy_id']} | {c['total_trades']} | {c['total_return_pct']:.2f}% | ₹{c['net_pnl']:,.2f} | "
                f"{c['maximum_drawdown_pct']:.2f}% | {c['sharpe_ratio']} | {c['expectancy_inr']} | ₹{c['total_costs']:,.2f} | {c['composite_score']:.2f} |"
            )
        return "\n".join(lines)

