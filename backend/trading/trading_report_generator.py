"""
Strategy & Risk Report Generator for PS-02.
Produces comprehensive JSON and human-readable Markdown daily trade-planning & risk reports.
"""

from pathlib import Path
from typing import Dict, Optional

from backend.config.settings import settings
from backend.utils.helpers import atomic_write
from backend.risk.schemas.risk_schema import RiskDecisionType
from backend.trading.trading_schema import TradingPipelineResult


class TradingReportGenerator:
    """Formats Strategy & Risk evaluation outputs as Markdown or JSON."""

    @staticmethod
    def to_json(result: TradingPipelineResult, indent: int = 2) -> str:
        return result.model_dump_json(indent=indent)

    @staticmethod
    def to_markdown(result: TradingPipelineResult) -> str:
        lines = []
        lines.append(f"# Strategy & Risk Evaluation Report — {result.trading_date} ({result.universe})")
        lines.append("")

        # A. Market Overview
        lines.append("## 1. Market Overview & Pipeline Funnel")
        lines.append("| Field | Value |")
        lines.append("| :--- | :--- |")
        lines.append(f"| **Run ID** | `{result.run_id}` |")
        lines.append(f"| **Trading Date** | {result.trading_date} |")
        lines.append(f"| **Source Watchlist ID** | `{result.watchlist_id}` |")
        lines.append(f"| **Market Regime** | **{result.market_regime.value}** |")
        lines.append(f"| **Risk Profile / Hashes** | `{result.risk_profile}` | Strat `{result.strategy_config_hash}` | Risk `{result.risk_config_hash}` |")
        lines.append(f"| **Candidates Evaluated** | {result.candidates_evaluated} |")
        lines.append(f"| **Strategy-Qualified** | {result.strategy_qualified_count} |")
        lines.append(f"| **Valid Signals** | {result.valid_signals_count} |")
        lines.append(f"| **Valid Trade Plans** | {result.valid_plans_count} |")
        lines.append(f"| **Risk-Approved Plans** | **{result.approved_count + result.approved_with_restrictions_count}** ({result.approved_count} full, {result.approved_with_restrictions_count} restricted) |")
        lines.append(f"| **Risk-Rejected Plans** | {result.rejected_count} |")
        lines.append("")

        # B. Candidate-Level Analysis
        lines.append("## 2. Candidate-Level Strategy & Risk Analysis")
        proposal_map = {p.trade_plan.symbol: p for p in result.final_proposals}
        if not result.strategy_batch.candidate_results:
            lines.append("No watchlist candidates were available for evaluation.")
        else:
            lines.append(
                "| Symbol | WL Rank/Score | Applicable | Selected | Signal | Entry | Stop | Target | R:R | Qty | Capital | Max Loss | Risk Decision |"
            )
            lines.append("| :--- | :---: | :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :--- |")

            for cr in result.strategy_batch.candidate_results:
                prop = proposal_map.get(cr.symbol)
                app_s = ", ".join(cr.applicable_strategies) if cr.applicable_strategies else "None"
                sel_s = cr.selected_strategy_id or "NO_TRADE"
                sig_s = cr.signal.signal_type.value

                if prop:
                    tp = prop.trade_plan
                    rd = prop.risk_decision
                    e_s = f"₹{tp.entry_price:.2f}"
                    st_s = f"₹{tp.stop_loss:.2f}"
                    tg_s = f"₹{tp.target_price:.2f}"
                    rr_s = f"{tp.reward_risk_ratio:.2f}x"
                    q_s = str(rd.approved_quantity)
                    cap_s = f"₹{rd.approved_capital:,.0f}"
                    loss_s = f"₹{rd.risk_amount:,.0f}"
                    dec_s = f"`{rd.decision.value}`"
                elif cr.trade_plan:
                    tp = cr.trade_plan
                    e_s = f"₹{tp.entry_price:.2f}" if tp.entry_price else "-"
                    st_s = f"₹{tp.stop_loss:.2f}" if tp.stop_loss else "-"
                    tg_s = f"₹{tp.target_price:.2f}" if tp.target_price else "-"
                    rr_s = f"{tp.reward_risk_ratio:.2f}x" if tp.reward_risk_ratio else "-"
                    q_s, cap_s, loss_s = "0", "-", "-"
                    dec_s = f"`PLAN_{tp.plan_status.value}`"
                else:
                    e_s = st_s = tg_s = rr_s = cap_s = loss_s = "-"
                    q_s = "0"
                    dec_s = "`NO_TRADE`"

                lines.append(
                    f"| **{cr.symbol}** | #{cr.watchlist_rank} ({cr.watchlist_score:.1f}) | {app_s} | `{sel_s}` | "
                    f"`{sig_s}` | {e_s} | {st_s} | {tg_s} | {rr_s} | {q_s} | {cap_s} | {loss_s} | {dec_s} |"
                )
        lines.append("")

        # C. Risk Summary
        init_p = result.initial_portfolio
        proj_p = result.projected_portfolio
        total_approved_cap = sum(
            p.risk_decision.approved_capital for p in result.final_proposals if p.is_risk_approved
        )
        total_approved_risk = sum(
            p.risk_decision.risk_amount for p in result.final_proposals if p.is_risk_approved
        )

        # Compute sector breakdown from projected portfolio
        sec_totals: Dict[str, float] = {}
        for pos in proj_p.open_positions:
            key = pos.sector if (not pos.sector_is_missing and pos.sector) else "Missing/Unclassified"
            sec_totals[key] = sec_totals.get(key, 0.0) + pos.market_value
        sec_str = ", ".join(
            f"{k}: {(v / proj_p.account_equity * 100):.1f}%" for k, v in sorted(sec_totals.items())
        ) if sec_totals else "0.0% invested"

        lines.append("## 3. Portfolio & Risk Summary")
        lines.append(f"- **Account Equity**: ₹{init_p.account_equity:,.2f} | **Initial Available Capital**: ₹{init_p.available_capital:,.2f}")
        lines.append(f"- **Total Approved Capital Reserved**: ₹{total_approved_cap:,.2f} | **Remaining Available**: ₹{proj_p.available_capital:,.2f}")
        lines.append(f"- **Total Approved Theoretical Risk**: ₹{total_approved_risk:,.2f} ({(total_approved_risk / init_p.account_equity * 100):.2f}% of equity)")
        lines.append(f"- **Projected Portfolio Exposure**: {proj_p.current_exposure_pct:.2f}% ({len(proj_p.open_positions)} positions)")
        lines.append(f"- **Projected Sector Concentration**: {sec_str}")
        lines.append(f"- **Daily P&L Status**: ₹{init_p.total_daily_pnl:,.2f} | **Kill Switch Status**: `{proj_p.risk_state.value}`" + (f" ({proj_p.halt_reason})" if proj_p.halt_reason else ""))
        lines.append("")

        # D. No-Trade & Rejection Explanations
        lines.append("## 4. No-Trade & Risk Rejection Explanations")
        explanations = []
        for cr in result.strategy_batch.candidate_results:
            prop = proposal_map.get(cr.symbol)
            if prop and prop.is_risk_approved:
                if prop.risk_decision.warnings:
                    explanations.append(f"- **{cr.symbol}** (`{prop.risk_decision.decision.value}` warnings): {'; '.join(prop.risk_decision.warnings)}")
                continue
            if prop and not prop.is_risk_approved:
                explanations.append(f"- **{cr.symbol}** (`RISK_REJECTED`): {'; '.join(prop.risk_decision.rejection_reasons)}")
            elif cr.trade_plan and cr.trade_plan.validation_errors:
                explanations.append(f"- **{cr.symbol}** (`INVALID_PLAN`): {'; '.join(cr.trade_plan.validation_errors)}")
            else:
                explanations.append(f"- **{cr.symbol}** (`NO_TRADE`): {cr.no_trade_explanation or 'No qualifying strategy signal'}")

        if not explanations:
            lines.append("All candidates produced clean approved trade proposals.")
        else:
            lines.extend(explanations)
        lines.append("")
        return "\n".join(lines)

    @classmethod
    def save_markdown_report(cls, result: TradingPipelineResult, output_dir: Optional[Path] = None) -> Path:
        target_dir = output_dir or settings.trading_dir
        target_dir.mkdir(parents=True, exist_ok=True)
        path = target_dir / f"report_{result.trading_date}_{result.universe}_{result.run_id}.md"
        atomic_write(path, lambda tmp: tmp.write_text(cls.to_markdown(result), encoding="utf-8"))
        return path

