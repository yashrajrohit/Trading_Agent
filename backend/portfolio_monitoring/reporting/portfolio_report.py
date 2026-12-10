"""
Atomic Report & Export Generator for PS-05 Portfolio Monitoring Engine.
Writes JSON, Markdown, and CSV artifacts via atomic temp-replace while clearly labeling
market freshness, provisional status, missing marks, and paper-mode disclaimers.
"""

import csv
import io
import json
from pathlib import Path
from typing import Dict, List, Optional

from backend.config.settings import settings
from backend.portfolio_monitoring.schemas import (
    PortfolioAlertModel,
    PortfolioMonitoringResult,
    PortfolioSnapshotModel,
)
from backend.utils.helpers import atomic_write


class PortfolioReportGenerator:
    """Produces operational Markdown/JSON/CSV portfolio monitoring artifacts."""

    def __init__(self, output_dir: Optional[Path] = None):
        self.output_dir = Path(output_dir or settings.portfolio_monitoring_dir)
        self.output_dir.mkdir(parents=True, exist_ok=True)

    @staticmethod
    def render_markdown(result: PortfolioMonitoringResult) -> str:
        val = result.valuation
        pnl = result.pnl
        dd = result.drawdown
        rec = result.reconciliation

        def _fmt_inr(v: Optional[float]) -> str:
            return f"₹{v:,.2f}" if v is not None else "UNAVAILABLE"

        def _fmt_pct(v: Optional[float]) -> str:
            return f"{v:.2f}%" if v is not None else "UNAVAILABLE"

        lines: List[str] = [
            "# PS-05 Portfolio Monitoring Report",
            f"- **Account**: `{result.account_name}` (`{result.account_id}`)",
            f"- **Execution Mode**: `{result.state.execution_mode}` | **Kill Switch**: `{result.state.kill_switch_state}`",
            f"- **Evaluated At**: `{result.monitored_at}`",
            f"- **Valuation Status**: `{val.valuation_status.value}` (Provisional={val.is_provisional}, FeedMode=`{val.feed_data_mode}`, Session=`{val.session_phase}`)",
            f"- **Reconciliation Status**: `{rec.status.value}` (ReadOnlyConfirmed={rec.read_only_confirmed})",
            "",
            "> **Note**: Paper trading mark-to-market valuations depend on PS-04 feed freshness and do not represent guaranteed liquidation values.",
            "",
            "## Capital, Equity & P&L",
            f"- Initial Capital: {_fmt_inr(pnl.initial_capital)}",
            f"- Cash Balance: {_fmt_inr(val.cash_balance)} (Available: {_fmt_inr(val.available_cash)} | Reserved: {_fmt_inr(val.reserved_cash)})",
            f"- Invested Cost Basis: {_fmt_inr(val.invested_cost_basis)}",
            f"- Market Value: {_fmt_inr(val.total_market_value)}",
            f"- Total Equity: {_fmt_inr(val.total_equity)}",
            f"- Realized P&L (PS-03): {_fmt_inr(pnl.realized_pnl)}",
            f"- Unrealized P&L (PS-04 Marks): {_fmt_inr(pnl.unrealized_pnl)}",
            f"- Total P&L: {_fmt_inr(pnl.total_pnl)} ({_fmt_pct(pnl.net_return_pct)})",
            f"- Fees & Slippage Paid: {_fmt_inr(pnl.total_fees_and_slippage_paid)}",
            f"- Accounting Invariant Check: `{'PASS' if pnl.accounting_invariant_ok else 'MISMATCH'}`",
            "",
            "## Drawdown & Risk Utilization",
            f"- Running Peak Equity: {_fmt_inr(dd.running_peak_equity)}",
            f"- Current Drawdown: {_fmt_inr(dd.current_drawdown_inr)} ({_fmt_pct(dd.current_drawdown_pct)}) | Max DD: {_fmt_pct(dd.max_drawdown_pct)}",
            f"- Overall Risk Level: `{result.risk_utilization.overall_risk_level.value}`",
            "",
            f"## Open Positions ({len(result.positions)})",
        ]

        if not result.positions:
            lines.append("- No open positions.")
        else:
            lines.append("| Symbol | Qty | Avg Entry | Mark Price | Market Value | Unr P&L | Status | Freshness |")
            lines.append("|---|---:|---:|---:|---:|---:|---|---|")
            for p in result.positions:
                lines.append(
                    f"| {p.symbol} | {p.net_quantity} | ₹{p.average_entry_price:,.2f} | "
                    f"{_fmt_inr(p.current_price)} | {_fmt_inr(p.market_value)} | "
                    f"{_fmt_inr(p.unrealized_pnl)} | {p.status.value} | {p.freshness_category} |"
                )

        lines.append("")
        lines.append(f"## Active Alerts ({len(result.active_alerts)})")
        if not result.active_alerts:
            lines.append("- No active alerts.")
        else:
            for a in result.active_alerts:
                lines.append(f"- **[{a.severity.value}] {a.alert_type}** ({a.alert_id}): {a.message}")

        return "\n".join(lines)

    @staticmethod
    def render_positions_csv(result: PortfolioMonitoringResult) -> str:
        buf = io.StringIO()
        writer = csv.DictWriter(
            buf,
            fieldnames=[
                "symbol",
                "sector",
                "strategy_id",
                "net_quantity",
                "reserved_sell_quantity",
                "average_entry_price",
                "cost_basis",
                "current_price",
                "market_value",
                "unrealized_pnl",
                "unrealized_pnl_pct",
                "realized_pnl",
                "allocation_pct_of_equity",
                "status",
                "freshness_category",
                "freshness_seconds",
                "data_mode",
                "price_source",
                "price_timestamp",
            ],
        )
        writer.writeheader()
        for p in result.positions:
            writer.writerow(
                {
                    "symbol": p.symbol,
                    "sector": p.sector,
                    "strategy_id": p.strategy_id,
                    "net_quantity": p.net_quantity,
                    "reserved_sell_quantity": p.reserved_sell_quantity,
                    "average_entry_price": p.average_entry_price,
                    "cost_basis": p.cost_basis,
                    "current_price": p.current_price,
                    "market_value": p.market_value,
                    "unrealized_pnl": p.unrealized_pnl,
                    "unrealized_pnl_pct": p.unrealized_pnl_pct,
                    "realized_pnl": p.realized_pnl,
                    "allocation_pct_of_equity": p.allocation_pct_of_equity,
                    "status": p.status.value,
                    "freshness_category": p.freshness_category,
                    "freshness_seconds": p.freshness_seconds,
                    "data_mode": p.data_mode,
                    "price_source": p.price_source,
                    "price_timestamp": p.price_timestamp,
                }
            )
        return buf.getvalue()

    @staticmethod
    def render_exposure_csv(result: PortfolioMonitoringResult) -> str:
        buf = io.StringIO()
        writer = csv.DictWriter(
            buf,
            fieldnames=["dimension", "bucket", "positions_count", "cost_basis", "market_value", "pct_of_equity", "pct_of_invested_cost"],
        )
        writer.writeheader()
        for sec in result.exposure.sectors:
            writer.writerow(
                {
                    "dimension": "SECTOR",
                    "bucket": sec.sector,
                    "positions_count": sec.positions_count,
                    "cost_basis": sec.cost_basis,
                    "market_value": sec.market_value,
                    "pct_of_equity": sec.pct_of_equity,
                    "pct_of_invested_cost": sec.pct_of_invested_cost,
                }
            )
        for st in result.exposure.strategies:
            writer.writerow(
                {
                    "dimension": "STRATEGY",
                    "bucket": st.strategy_id,
                    "positions_count": st.positions_count,
                    "cost_basis": st.cost_basis,
                    "market_value": st.market_value,
                    "pct_of_equity": st.pct_of_equity,
                    "pct_of_invested_cost": st.pct_of_invested_cost,
                }
            )
        writer.writerow(
            {
                "dimension": "CASH",
                "bucket": "CASH_RESERVE",
                "positions_count": 0,
                "cost_basis": result.exposure.cash_exposure.total_cash,
                "market_value": result.exposure.cash_exposure.total_cash,
                "pct_of_equity": result.exposure.cash_exposure.cash_pct_of_equity,
                "pct_of_invested_cost": None,
            }
        )
        return buf.getvalue()

    @staticmethod
    def render_pnl_history_csv(snapshots: List[PortfolioSnapshotModel]) -> str:
        buf = io.StringIO()
        writer = csv.DictWriter(
            buf,
            fieldnames=[
                "snapshot_id",
                "snapshot_timestamp",
                "snapshot_type",
                "cash_balance",
                "market_value",
                "total_equity",
                "realized_pnl",
                "unrealized_pnl",
                "total_pnl",
                "net_return_pct",
                "drawdown_pct",
                "valuation_status",
                "reconciliation_status",
            ],
        )
        writer.writeheader()
        for s in sorted(snapshots, key=lambda x: x.snapshot_timestamp):
            writer.writerow(
                {
                    "snapshot_id": s.snapshot_id,
                    "snapshot_timestamp": s.snapshot_timestamp,
                    "snapshot_type": s.snapshot_type.value,
                    "cash_balance": s.cash_balance,
                    "market_value": s.market_value,
                    "total_equity": s.total_equity,
                    "realized_pnl": s.realized_pnl,
                    "unrealized_pnl": s.unrealized_pnl,
                    "total_pnl": s.total_pnl,
                    "net_return_pct": s.net_return_pct,
                    "drawdown_pct": s.drawdown_pct,
                    "valuation_status": s.valuation_status.value,
                    "reconciliation_status": s.reconciliation_status.value,
                }
            )
        return buf.getvalue()

    @staticmethod
    def _atomic_write_text(path: Path, text: str) -> None:
        atomic_write(path, lambda tmp: tmp.write_text(text, encoding="utf-8"))

    def export_all_artifacts(
        self,
        result: PortfolioMonitoringResult,
        snapshots: List[PortfolioSnapshotModel],
        all_alerts: List[PortfolioAlertModel],
    ) -> Dict[str, str]:
        acc_dir = self.output_dir / result.account_id
        acc_dir.mkdir(parents=True, exist_ok=True)
        paths: Dict[str, str] = {}

        overview_json = acc_dir / "portfolio_overview.json"
        self._atomic_write_text(overview_json, json.dumps(result.model_dump(mode="json"), indent=2, default=str))
        paths["portfolio_overview_json"] = str(overview_json)

        overview_md = acc_dir / "portfolio_overview.md"
        self._atomic_write_text(overview_md, self.render_markdown(result))
        paths["portfolio_overview_md"] = str(overview_md)

        pos_csv = acc_dir / "position_report.csv"
        self._atomic_write_text(pos_csv, self.render_positions_csv(result))
        paths["position_report_csv"] = str(pos_csv)

        exp_csv = acc_dir / "exposure_report.csv"
        self._atomic_write_text(exp_csv, self.render_exposure_csv(result))
        paths["exposure_report_csv"] = str(exp_csv)

        risk_json = acc_dir / "risk_report.json"
        self._atomic_write_text(
            risk_json,
            json.dumps(
                {
                    "concentration": result.concentration.model_dump(mode="json"),
                    "drawdown": result.drawdown.model_dump(mode="json"),
                    "risk_utilization": result.risk_utilization.model_dump(mode="json"),
                },
                indent=2,
                default=str,
            ),
        )
        paths["risk_report_json"] = str(risk_json)

        pnl_csv = acc_dir / "pnl_history.csv"
        self._atomic_write_text(pnl_csv, self.render_pnl_history_csv(snapshots))
        paths["pnl_history_csv"] = str(pnl_csv)

        alerts_json = acc_dir / "alert_history.json"
        self._atomic_write_text(
            alerts_json,
            json.dumps([a.model_dump(mode="json") for a in all_alerts], indent=2, default=str),
        )
        paths["alert_history_json"] = str(alerts_json)

        recon_json = acc_dir / "reconciliation_report.json"
        self._atomic_write_text(
            recon_json,
            json.dumps(result.reconciliation.model_dump(mode="json"), indent=2, default=str),
        )
        paths["reconciliation_report_json"] = str(recon_json)

        return paths

    def format_output(self, result: PortfolioMonitoringResult, output_format: str = "markdown") -> str:
        if output_format == "json":
            return json.dumps(result.model_dump(mode="json"), indent=2, default=str)
        if output_format == "csv":
            return self.render_positions_csv(result)
        return self.render_markdown(result)
