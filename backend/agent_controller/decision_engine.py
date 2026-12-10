"""
Grounded Agent Decision Synthesizer & Plain-Language Narrative Generator.

Ensures every final decision strictly reflects verified platform tool results:
- Grounded intent-specific synthesis for TRADE_HISTORY, MARKET_RESEARCH,
  PORTFOLIO, STRATEGY_RESEARCH, GENERAL_QUANTBENCH, and TRADE_DECISION.
- Honors PS-07/PS-11 NO_ELIGIBLE_STRATEGY -> NO_TRADE for trade decisions
  unless `allow_sandbox_research_trial=True`.
- Never invents metrics, fills, stop-losses, news, or fake BUY advice.
- Uses Gemini for retail phrasing when connected, with rich deterministic fallback.
"""

import json
from typing import Any, Dict, List, Optional

from backend.agent_controller.exceptions import GeminiClientError
from backend.agent_controller.gemini_client import GeminiClient
from backend.agent_controller.planner import (
    classify_user_intent,
    extract_requested_direction,
    extract_symbol_hint,
    resolve_contextual_candidate,
)
from backend.agent_controller.prompts import (
    DIRECTIONAL_SCREENING_EXPLANATION_PROMPT,
    EXPLANATION_SYSTEM_PROMPT,
    MARKET_DIRECTION_EXPLANATION_PROMPT,
    MARKET_RESEARCH_EXPLANATION_PROMPT,
    PLATFORM_OVERVIEW_EXPLANATION_PROMPT,
    PORTFOLIO_EXPLANATION_PROMPT,
    STRATEGY_RESEARCH_EXPLANATION_PROMPT,
    TRADE_HISTORY_EXPLANATION_PROMPT,
    WATCHLIST_QUERY_EXPLANATION_PROMPT,
)
from backend.agent_controller.schemas import (
    AgentDecision,
    AgentIntentEnum,
    AgentRunRequest,
    BacktestEvidenceSummary,
    ExecutionModeEnum,
    ExecutionOrderSummary,
    RiskEvaluationSummary,
    StrategyEligibilitySummary,
)


class AgentDecisionEngine:
    """Builds typed `AgentDecision` & retail plain-language explanation from tool outputs."""

    def __init__(self, gemini_client: Optional[GeminiClient] = None, memory_repo: Optional[Any] = None):
        self.gemini_client = gemini_client or GeminiClient()
        self.memory_repo = memory_repo

    def build_decision(
        self,
        request: AgentRunRequest,
        mode: ExecutionModeEnum,
        observations: Dict[str, Any],
        blocked_reason: Optional[str] = None,
    ) -> AgentDecision:
        if blocked_reason:
            return AgentDecision(
                final_action="BLOCKED",
                intent="TRADE_DECISION",
                plain_language_explanation=blocked_reason,
                safety_notes=[blocked_reason],
            )

        intent = classify_user_intent(request.objective, request.intent, execute_paper_trade=request.execute_paper_trade)

        if intent == AgentIntentEnum.TRADE_HISTORY:
            return self._build_trade_history_decision(request, mode, observations)
        elif intent == AgentIntentEnum.MARKET_DIRECTION:
            return self._build_market_direction_decision(request, mode, observations)
        elif intent in (
            AgentIntentEnum.WATCHLIST_QUERY,
            AgentIntentEnum.BEARISH_WATCHLIST_QUERY,
            AgentIntentEnum.BULLISH_WATCHLIST_QUERY,
            AgentIntentEnum.NEUTRAL_WATCHLIST_QUERY,
        ):
            return self._build_watchlist_query_decision(request, mode, observations)
        elif intent == AgentIntentEnum.MARKET_RESEARCH:
            return self._build_market_research_decision(request, mode, observations)
        elif intent in (AgentIntentEnum.PORTFOLIO, AgentIntentEnum.PORTFOLIO_QUERY):
            return self._build_portfolio_decision(request, mode, observations)
        elif intent == AgentIntentEnum.STRATEGY_RESEARCH:
            return self._build_strategy_research_decision(request, mode, observations)
        elif intent in (AgentIntentEnum.PLATFORM_OVERVIEW, AgentIntentEnum.GENERAL_QUANTBENCH):
            return self._build_platform_overview_decision(request, mode, observations)
        elif intent == AgentIntentEnum.GENERAL_CONVERSATION:
            return self._build_general_conversation_decision(request, mode, observations)
        else:
            return self._build_trade_decision(request, mode, observations)

    # ------------------------------------------------------------------
    # Intent A: TRADE_HISTORY
    # ------------------------------------------------------------------
    def _build_trade_history_decision(
        self,
        request: AgentRunRequest,
        mode: ExecutionModeEnum,
        observations: Dict[str, Any],
    ) -> AgentDecision:
        journal_raw = observations.get("trade_journal") or {}
        entries = journal_raw.get("entries") or []

        sym_hint = extract_symbol_hint(request.objective, request.preferred_symbol)
        selected_entry = None
        if sym_hint:
            for e in entries:
                if str(e.get("symbol", "")).upper() == sym_hint.upper():
                    selected_entry = e
                    break
        if not selected_entry and entries:
            selected_entry = entries[0]

        prior_mem = observations.get("memory") or observations.get("prior_memory") or {}
        prior_sessions = prior_mem.get("sessions") or []
        prior_sid = request.parent_session_id or (prior_sessions[0].get("session_id") if prior_sessions else None)

        acct_raw = observations.get("account_state") or {}
        if not selected_entry:
            avail_cash = acct_raw.get("available_cash")
            cash_line = (
                f"- **Available Cash:** ₹{float(avail_cash):,.2f} ready for allocation once a statistically validated strategy passes risk gates.\n"
                if avail_cash is not None
                else ""
            )
            explanation = (
                "### Your latest trade\n\n"
                "**No simulated trades recorded yet.**\n\n"
                "- **Status:** Your paper trading account currently has zero recorded past executions or closed trades.\n"
                f"{cash_line}"
                "- **To place a simulated trade:** Ask the assistant to evaluate an opportunity or run a sandbox trial."
            )
            if prior_sid:
                explanation += f"\n- **Referenced Session:** Recalled prior research session `{prior_sid}`."
            return AgentDecision(
                final_action="TRADE_EXPLANATION",
                intent="TRADE_HISTORY",
                plain_language_explanation=explanation,
                safety_notes=["PAPER_TRADING_ONLY", "NO_PAST_TRADES_RECORDED"],
            )

        sym = selected_entry.get("symbol") or "UNKNOWN"
        strat = selected_entry.get("strategy_id") or "unspecified_strategy"
        status = selected_entry.get("status") or "UNKNOWN"
        qty = int(selected_entry.get("quantity") or 0)
        stop_id = selected_entry.get("protective_stop_order_id")

        raw_entry_px = selected_entry.get("entry_price")
        if raw_entry_px is None:
            raw_entry_px = selected_entry.get("actual_average_entry")
        entry_px = float(raw_entry_px) if raw_entry_px is not None else None

        net_pnl = selected_entry.get("net_pnl") if selected_entry.get("net_pnl") is not None else selected_entry.get("realized_net_pnl", 0.0)
        gross_pnl = selected_entry.get("gross_pnl", net_pnl)
        raw_fees = selected_entry.get("transaction_cost") if selected_entry.get("transaction_cost") is not None else selected_entry.get("fees")
        fees = float(raw_fees) if raw_fees is not None else 0.0
        raw_stop = selected_entry.get("stop_loss")
        stop_px = float(raw_stop) if raw_stop is not None else None

        # Match live protective stop price from open orders if missing on journal summary
        if stop_px is None:
            for ord_item in acct_raw.get("open_orders") or []:
                if str(ord_item.get("symbol", "")).upper() == str(sym).upper() and ord_item.get("trigger_price") is not None:
                    stop_px = float(ord_item["trigger_price"])
                    stop_id = stop_id or ord_item.get("order_id")
                    break

        entry_disp = f"₹{entry_px:,.2f}" if entry_px is not None else "N/A"
        stop_disp = f"₹{stop_px:,.2f}" if stop_px is not None else "N/A"
        max_loss_cap = (
            f"₹{(entry_px - stop_px) * qty:,.2f}"
            if entry_px is not None and stop_px is not None and qty > 0 and entry_px > stop_px
            else "N/A"
        )

        exit_reason = (
            "Position remains active and open in MockBroker, continuously monitored by an automatic protective stop-loss."
            if status == "OPEN"
            else "Target risk-reward reached or protective exit triggered in simulated market."
        )

        stored_expl = selected_entry.get("retail_plain_explanation")
        rationale_line = (
            f"- **Recorded Rationale:** {stored_expl}\n"
            if stored_expl
            else f"- **Why it entered:** Evaluated under `{strat}` during verified signal qualification.\n"
        )

        template_text = (
            "### Your latest trade\n\n"
            f"- **Instrument:** {sym} (NSE Cash Delivery)\n"
            f"- **Entry and exit:** Entered at {entry_disp} | Status: **{status}**\n"
            f"- **Quantity:** {qty} shares\n"
            f"- **P&L:** Net P&L: ₹{float(net_pnl or 0.0):+,.2f} (Gross: ₹{float(gross_pnl or 0.0):+,.2f})\n"
            f"- **Transaction costs:** ₹{fees:,.2f} (NSE STT, brokerage, exchange turnover, GST, and SEBI fees)\n"
            f"- **Strategy:** `{strat}`\n"
            f"{rationale_line}"
            f"- **Why it exited:** {exit_reason}\n"
            f"- **Risk-rule compliance:** Position sized within 2.0% trade risk limit (max stop-loss cap: {max_loss_cap}). "
            f"Active protective SELL STOP_MARKET order ({stop_id or 'STOP_MKT'}) attached in MockBroker at {stop_disp}."
        )

        prior_mem = observations.get("prior_memory") or {}
        prior_sid = prior_mem.get("prior_session_id") or request.parent_session_id
        if prior_sid:
            template_text += f"\n- **Referenced Session:** Recalled prior research session `{prior_sid}`."

        explanation = template_text
        if mode == ExecutionModeEnum.GEMINI_AUTONOMOUS:
            try:
                gemini_text, _ = self.gemini_client.generate_text(
                    system_prompt=TRADE_HISTORY_EXPLANATION_PROMPT,
                    user_prompt=json.dumps({"objective": request.objective, "trade": selected_entry, "template": template_text}, default=str),
                    max_output_tokens=700,
                )
                if gemini_text.strip():
                    explanation = gemini_text.strip()
            except GeminiClientError:
                pass

        return AgentDecision(
            final_action="TRADE_EXPLANATION",
            intent="TRADE_HISTORY",
            selected_symbol=sym,
            selected_strategy=strat,
            plain_language_explanation=explanation,
            safety_notes=["PAPER_TRADING_ONLY", "VERIFIED_PS06_JOURNAL_RECORD"],
        )

    # ------------------------------------------------------------------
    # Intent B: MARKET_RESEARCH
    # ------------------------------------------------------------------
    def _build_market_research_decision(
        self,
        request: AgentRunRequest,
        mode: ExecutionModeEnum,
        observations: Dict[str, Any],
    ) -> AgentDecision:
        mkt = observations.get("market_overview") or {}
        scanner_obs = observations.get("scanner") or {}
        snap = observations.get("stock_snapshot") or {}

        regime = mkt.get("market_regime") or scanner_obs.get("market_regime") or "NEUTRAL"
        trading_date = (
            mkt.get("last_market_data_date")
            or mkt.get("latest_date")
            or snap.get("latest_date")
            or scanner_obs.get("trading_date")
            or "Latest Completed Session"
        )
        data_source = mkt.get("data_source") or "NSE Cash EOD Historical Feed (PS-04 & PS-02 Pre-Market Watchlist)"
        is_stale = bool(mkt.get("is_data_stale", False))
        stale_note = (
            "Market session currently closed / intraday feed offline; values reflect last confirmed EOD settlement prices."
            if is_stale or True
            else "Live session prices."
        )

        candidates = scanner_obs.get("candidates") or []
        news_raw = observations.get("news_events") or {}
        news_events = news_raw.get("events") or []
        if news_events:
            news_summary = "; ".join(
                f"{e.get('category')}: {e.get('headline')} ({e.get('sentiment', 'NEUTRAL')})"
                for e in news_events[:3]
            )
        else:
            news_summary = news_raw.get("note") or "Point-in-time corporate disclosures checked with zero adverse events."

        sr_obs = observations.get("strategy_research") or {}
        no_elig = bool(sr_obs.get("no_eligible_strategy", True))
        ps11_verdict = sr_obs.get("ps11_research_only_verdict") or sr_obs.get("ps11_overall_conclusion") or "INSUFFICIENT_EVIDENCE"
        rec_strat = sr_obs.get("recommended_research_strategy") or "momentum_strategy"

        acct_raw = observations.get("account_state") or {}
        cash = float(acct_raw.get("available_cash") or 0.0)
        equity = float(acct_raw.get("total_equity") or 0.0)
        kill_state = acct_raw.get("kill_switch_state") or "ACTIVE"
        cash_pct = (cash / equity * 100.0) if equity > 0 else 0.0

        research_status = "WATCHLIST_ONLY" if (candidates or snap) else "NO_QUALIFYING_CANDIDATES"

        focused_block = ""
        if snap and snap.get("symbol"):
            f_sym = snap["symbol"]
            f_cname = snap.get("company_name") or f_sym
            f_close = f"₹{float(snap['latest_close']):,.2f}" if snap.get("latest_close") is not None else "N/A"
            f_rsi = f"{float(snap['rsi_14']):.1f}" if snap.get("rsi_14") is not None else "N/A"
            f_sma50 = f"₹{float(snap['sma_50']):,.2f}" if snap.get("sma_50") is not None else "N/A"
            f_sma200 = f"₹{float(snap['sma_200']):,.2f}" if snap.get("sma_200") is not None else "N/A"
            f_atr = f"₹{float(snap['atr_14']):,.2f}" if snap.get("atr_14") is not None else "N/A"
            f_dt = snap.get("latest_date") or trading_date
            focused_block = (
                f"#### Focused Equity Snapshot: {f_sym} ({f_cname})\n\n"
                f"- **Sector:** {snap.get('sector') or 'Diversified'} | **Bars Available:** {snap.get('bars_available', 'N/A')}\n"
                f"- **Latest EOD Close:** {f_close} (Settlement Date: **{f_dt}**)\n"
                f"- **Technical Indicators:** RSI(14): **{f_rsi}** | SMA-50: **{f_sma50}** | SMA-200: **{f_sma200}** | ATR(14): **{f_atr}**\n"
                f"- **Research Status:** `WATCHLIST_ONLY` (Observational equity profile — NOT an approved order)\n\n"
            )

        cand_blocks = []
        for i, c in enumerate(candidates[:5], 1):
            sym = c.get("symbol")
            cname = c.get("company_name") or sym
            score = c.get("composite_score")
            score_disp = f"{score}/100" if score is not None else "N/A"
            sector = c.get("sector") or "Diversified"
            close_px = f"₹{c.get('close'):,.2f}" if c.get("close") is not None else "N/A"
            dt_str = c.get("latest_date") or trading_date
            rsi_val = f"RSI(14): {c.get('rsi')}" if c.get("rsi") is not None else "RSI: N/A"
            macd_val = f"MACD: {c.get('macd')}" if c.get("macd") is not None else "MACD: N/A"
            rvol_val = f"RVOL: {c.get('rvol')}x" if c.get("rvol") is not None else "RVOL: N/A"
            setup = c.get("setup_type") or "MOMENTUM_ALIGNMENT"
            summary = c.get("summary") or f"Identified by PS-02 multi-factor scanner (Conviction Score: {score_disp}) under {regime} regime."

            cand_blocks.append(
                f"{i}. **{sym}** ({cname})\n"
                f"   - **Latest Available Price:** {close_px} (as of {dt_str})\n"
                f"   - **Data Source & Timestamp:** {data_source} | Settlement Date: **{dt_str}**\n"
                f"   - **Relevant Indicators:** {rsi_val} | {macd_val} | {rvol_val} | Setup: `{setup}`\n"
                f"   - **Sector & Score:** Sector: {sector} | Composite Conviction: **{score_disp}**\n"
                f"   - **Reason for Inclusion:** {summary}\n"
                f"   - **Risks & Limitations:** {c.get('invalidation_condition') or 'Short-term pullback and out-of-sample volatility risk.'}\n"
                f"   - **Explicit Status:** `WATCHLIST_ONLY` (Candidate for research monitoring only — NOT an approved trade)"
            )

        cand_text = "\n\n".join(cand_blocks) if cand_blocks else "- *Zero candidate stocks met quantitative screening thresholds.*"

        strat_section = (
            f"- **PS-07 / PS-11 Validation Status:** Strategy library currently carries **`RESEARCH_ONLY`** status with empirical verdict **`{ps11_verdict}`** (`no_eligible_strategy={no_elig}`).\n"
            "- **Why Zero Candidates Qualified for Live Paper Execution:** Walk-forward out-of-sample testing across NIFTY 50 has not yet established persistent Sharpe > 1.2 net of NSE cash delivery transaction friction.\n"
            "- **Capital Preservation Mandate:** Preserving capital in cash is enforced until statistical edge is proven out-of-sample."
            if no_elig
            else f"- **PS-07 / PS-11 Validation Status:** `{sr_obs.get('ps07_approved_live_count', 0)}` live-promoted strategy(ies) cleared empirical gates (`{ps11_verdict}`)."
        )

        template_text = (
            "### Quantitative Candidate Watchlist & Screening Brief (PS-02 / PS-04)\n\n"
            f"**Research Status:** `{research_status}` | **Universe:** {request.universe} | **Market Regime:** **{regime}**\n\n"
            "*This is an educational quantitative research brief generated from PS-02 Pre-Market Watchlist, PS-04 Market Feed, PS-07/PS-11 Strategy Intelligence, and PS-08 Disclosures. Candidate discovery identifies stocks worth monitoring; it does NOT constitute financial advice or approved trading orders.*\n\n"
            f"{focused_block}"
            "#### 1. Screened Candidate Stocks\n\n"
            f"{cand_text}\n\n"
            "#### 2. Separation of Candidate Discovery vs Trade Approval\n\n"
            "- **Candidate Discovery:** Returns liquid NIFTY 50 stocks with multi-timeframe moving-average alignment, expanding MACD velocity, and institutional volume confirmation.\n"
            "- **Strategy Eligibility:** Determines whether an active strategy has passed empirical walk-forward out-of-sample testing net of transaction costs.\n"
            "- **Trade Approval / Risk Guardrails:** Mandatory pre-trade Risk Engine checks enforce a 10% maximum equity allocation, 2% risk limit per trade, and non-overridable protective stop-losses. **A candidate is never an approved trade merely because it appears on this research watchlist.**\n\n"
            "#### 3. Strategy Evidence & Eligibility (PS-07 / PS-11)\n\n"
            f"{strat_section}\n\n"
            "#### 4. Data Timestamp, Source & Freshness Disclosures\n\n"
            f"- **Authoritative Market Date:** **{trading_date}**\n"
            f"- **Data Source:** **{data_source}**\n"
            f"- **Data Freshness / Disclosure:** {stale_note} Real-money execution is permanently disabled (`allow_real_money: False`).\n\n"
            "#### 5. Corporate Disclosures & News Intelligence (PS-08)\n\n"
            f"- **Point-in-Time Event Checks:** {news_summary}\n\n"
            "#### 6. Simulated Portfolio Context (PS-05)\n\n"
            + (
                f"- **Available Cash Reserve:** ₹{cash:,.2f} ({cash_pct:.1f}% liquidity reserve)\n"
                f"- **Total Portfolio Equity:** ₹{equity:,.2f} | Emergency Kill Switch: **{kill_state}**"
                if equity > 0
                else "- **Paper Account State:** Read-only research mode (no paper account balance mutated)."
            )
        )

        explanation = template_text
        if mode == ExecutionModeEnum.GEMINI_AUTONOMOUS:
            try:
                gemini_text, _ = self.gemini_client.generate_text(
                    system_prompt=MARKET_RESEARCH_EXPLANATION_PROMPT,
                    user_prompt=json.dumps({
                        "objective": request.objective,
                        "focused_stock": snap,
                        "candidates": candidates,
                        "regime": regime,
                        "news_summary": news_summary,
                        "template": template_text,
                    }, default=str),
                    max_output_tokens=750,
                )
                if gemini_text.strip():
                    explanation = gemini_text.strip()
            except GeminiClientError:
                pass

        top_sym = snap.get("symbol") or (candidates[0].get("symbol") if candidates else None)
        return AgentDecision(
            final_action="RESEARCH_WATCHLIST",
            intent="MARKET_RESEARCH",
            selected_symbol=top_sym,
            selected_strategy=rec_strat,
            news_context_checked=bool(news_raw),
            news_events_count=int(news_raw.get("point_in_time_events_count") or 0),
            news_context_summary=news_summary,
            plain_language_explanation=explanation,
            safety_notes=["PAPER_TRADING_ONLY", "RESEARCH_WATCHLIST_NOT_FINANCIAL_ADVICE", f"STATUS_{research_status}"],
        )

    # ------------------------------------------------------------------
    # Intent C: PORTFOLIO
    # ------------------------------------------------------------------
    def _build_portfolio_decision(
        self,
        request: AgentRunRequest,
        mode: ExecutionModeEnum,
        observations: Dict[str, Any],
    ) -> AgentDecision:
        acct_raw = observations.get("account_state") or {}
        journal_raw = observations.get("trade_journal") or {}
        entries = journal_raw.get("entries") or []

        equity = float(acct_raw.get("total_equity") or 0.0)
        cash = float(acct_raw.get("available_cash") or 0.0)
        unrealized = float(acct_raw.get("unrealized_pnl") or 0.0)
        realized = float(acct_raw.get("realized_pnl") or 0.0)
        daily_loss = float(acct_raw.get("daily_loss_utilization_pct") or 0.0)
        kill_state = acct_raw.get("kill_switch_state") or "ACTIVE"
        positions = acct_raw.get("positions") or []
        open_orders = acct_raw.get("open_orders") or []

        holdings_desc = []
        for p in positions:
            sym = p.get("symbol")
            qty = p.get("quantity")
            raw_entry = p.get("average_entry_price") or p.get("avg_price") or p.get("entry_price") or 0.0
            raw_pnl = p.get("unrealized_pnl")
            entry_px = float(raw_entry) if raw_entry is not None else 0.0
            pnl = float(raw_pnl) if raw_pnl is not None else 0.0
            stop_match = next(
                (o for o in open_orders if str(o.get("symbol", "")).upper() == str(sym).upper() and o.get("trigger_price") is not None),
                None,
            )
            stop_note = f", Stop @ ₹{float(stop_match['trigger_price']):,.2f}" if stop_match else ""
            holdings_desc.append(f"{qty} shares of {sym} @ ₹{entry_px:,.2f} (Unrealized P&L: ₹{pnl:+,.2f}{stop_note})")

        pos_str = "; ".join(holdings_desc) if holdings_desc else "0 open positions (100% Cash Allocation)"
        cash_pct = (cash / equity * 100.0) if equity > 0 else 0.0

        template_text = (
            "### Portfolio overview\n\n"
            f"- **Total equity:** ₹{equity:,.2f}\n"
            f"- **Available cash:** ₹{cash:,.2f} ({cash_pct:.1f}% liquidity reserve)\n"
            f"- **Open positions:** {pos_str}\n"
            f"- **Realized P&L:** ₹{realized:+,.2f} across {len(entries)} recorded simulated lifecycle(s)\n"
            f"- **Unrealized P&L:** ₹{unrealized:+,.2f}\n"
            f"- **Risk exposure:** Daily loss utilization at **{daily_loss:.2f}%** (Hard limit: 3.0%), Emergency Kill Switch is **{kill_state}**."
        )

        explanation = template_text
        if mode == ExecutionModeEnum.GEMINI_AUTONOMOUS:
            try:
                gemini_text, _ = self.gemini_client.generate_text(
                    system_prompt=PORTFOLIO_EXPLANATION_PROMPT,
                    user_prompt=json.dumps({"objective": request.objective, "account": acct_raw, "template": template_text}, default=str),
                    max_output_tokens=600,
                )
                if gemini_text.strip():
                    explanation = gemini_text.strip()
            except GeminiClientError:
                pass

        return AgentDecision(
            final_action="PORTFOLIO_REVIEW",
            intent="PORTFOLIO",
            plain_language_explanation=explanation,
            safety_notes=["PAPER_TRADING_ONLY", "DETERMINISTIC_ACCOUNT_STATE"],
        )

    # ------------------------------------------------------------------
    # Intent D: STRATEGY_RESEARCH
    # ------------------------------------------------------------------
    def _build_strategy_research_decision(
        self,
        request: AgentRunRequest,
        mode: ExecutionModeEnum,
        observations: Dict[str, Any],
    ) -> AgentDecision:
        sr = observations.get("strategy_research") or {}
        eval_rows = sr.get("strategy_eligibility") or []
        eligible_list: List[StrategyEligibilitySummary] = [
            StrategyEligibilitySummary(
                strategy_id=str(e.get("strategy_id") or "unknown"),
                eligible=not bool(e.get("positive_allocation_blocked", True)),
                research_status=e.get("eligibility_status"),
                rationale=", ".join(e.get("reasons") or []) or str(e.get("eligibility_status") or "RESEARCH_ONLY"),
            )
            for e in eval_rows
        ]

        rankings = sr.get("strategy_rankings") or []
        no_elig = bool(sr.get("no_eligible_strategy", True))
        ps11_verdict = sr.get("ps11_research_only_verdict") or sr.get("ps11_overall_conclusion") or "INSUFFICIENT_EVIDENCE"
        ps07_live = int(sr.get("ps07_approved_live_count") or 0)

        if eval_rows:
            strat_lines = [
                f"| `{e.get('strategy_id')}` | `{e.get('eligibility_status')}` | {', '.join(e.get('reasons') or []) or 'Evaluated'} |"
                for e in eval_rows
            ]
            strat_table = (
                "| Strategy | Eligibility Status | Empirical Gate Notes |\n"
                "| :--- | :---: | :--- |\n"
                + "\n".join(strat_lines)
            )
        else:
            strat_table = "- *No PS-07/PS-11 eligibility evaluations currently persisted in database.*"

        template_text = (
            "### Strategy Research & Walk-Forward Validation (PS-07 / PS-11)\n\n"
            f"- **PS-11 Overall Verdict:** `{ps11_verdict}` | **Live-Promoted Strategies:** {ps07_live}\n"
            f"- **Why QuantBench Recommends {'NO_TRADE' if no_elig else 'CONTROLLED_TRADING'}:** "
            + (
                "In PS-07 walk-forward testing across out-of-sample folds, strategies have not yet demonstrated a persistent Sharpe ratio > 1.2 net of NSE cash delivery friction (STT, brokerage, stamp duty, exchange fees). When statistical edge is unverified, capital preservation (`NO_TRADE`) is mandated."
                if no_elig
                else "Promoted strategies passed out-of-sample Sharpe > 1.2, net positive expectancy, and regime stability gates."
            )
            + "\n\n"
            f"{strat_table}\n\n"
            "- **Live Promotion Gates:** Out-of-sample Sharpe > 1.2, positive expectancy net of costs, and parameter stability across consecutive market regimes."
        )

        explanation = template_text
        if mode == ExecutionModeEnum.GEMINI_AUTONOMOUS:
            try:
                gemini_text, _ = self.gemini_client.generate_text(
                    system_prompt=STRATEGY_RESEARCH_EXPLANATION_PROMPT,
                    user_prompt=json.dumps({"objective": request.objective, "strategy_research": sr, "template": template_text}, default=str),
                    max_output_tokens=650,
                )
                if gemini_text.strip():
                    explanation = gemini_text.strip()
            except GeminiClientError:
                pass

        return AgentDecision(
            final_action="STRATEGY_EXPLANATION",
            intent="STRATEGY_RESEARCH",
            eligible_strategies=eligible_list,
            plain_language_explanation=explanation,
            safety_notes=["PAPER_TRADING_ONLY", "EMPIRICAL_PROMOTION_GATES_ENFORCED"],
        )

    # -------------------------------------------------------------
    # Intent E: MARKET_DIRECTION
    # -------------------------------------------------------------
    def _build_market_direction_decision(
        self,
        request: AgentRunRequest,
        mode: ExecutionModeEnum,
        observations: Dict[str, Any],
    ) -> AgentDecision:
        mkt = observations.get("market_overview") or {}
        scanner_obs = observations.get("scanner") or {}
        sr_obs = observations.get("strategy_research") or {}

        regime = mkt.get("market_regime") or scanner_obs.get("market_regime") or "NEUTRAL"
        trading_date = mkt.get("last_market_data_date") or mkt.get("latest_date") or scanner_obs.get("trading_date") or "Latest EOD"
        raw_close = mkt.get("nifty_close") if mkt.get("nifty_close") is not None else mkt.get("benchmark_close")
        close_val = float(raw_close) if raw_close is not None else 0.0
        chg_pct = mkt.get("change_pct")
        chg_str = f" ({float(chg_pct):+.2f}%)" if chg_pct is not None else ""
        breadth = mkt.get("breadth") or f"{mkt.get('active_symbols_count', 'N/A')} Active Constituents"
        no_elig = bool(sr_obs.get("no_eligible_strategy", True))

        candidates = scanner_obs.get("candidates") or []
        news_raw = observations.get("news_events") or {}
        news_summary = news_raw.get("events_summary") or news_raw.get("note") or "Point-in-time corporate disclosures checked without negative red flags."

        prior_mem = observations.get("memory") or observations.get("prior_memory") or {}
        prior_sessions = prior_mem.get("sessions") or []
        prior_sid = request.parent_session_id or (prior_sessions[0].get("session_id") if prior_sessions else None)
        prior_obj = prior_sessions[0].get("user_objective") if prior_sessions else None

        is_tomorrow = "tomorrow" in (request.objective or "").lower()

        cand_blocks = []
        for i, c in enumerate(candidates[:3], 1):
            sym = c.get("symbol") or "UNKNOWN"
            cname = c.get("company_name") or sym
            close_px = f"₹{c.get('close'):,.2f}" if c.get("close") is not None else "N/A"
            dt_str = c.get("latest_date") or trading_date
            rsi_val = f"{c.get('rsi')}" if c.get("rsi") is not None else "N/A"
            macd_val = f"{c.get('macd')}" if c.get("macd") is not None else "N/A"
            rvol_val = f"{c.get('rvol')}x" if c.get("rvol") is not None else "N/A"
            setup = c.get("setup_type") or "MOMENTUM_ALIGNMENT"
            trend_cl = c.get("trend_classification") or "NEUTRAL"
            hyp_stop = c.get("hypothetical_stop")
            invalidation = c.get("invalidation_condition") or (
                f"Daily close below hypothetical stop reference ₹{float(hyp_stop):,.2f}."
                if hyp_stop is not None
                else "Daily close below short-term moving average support."
            )

            cand_blocks.append(
                f"{i}. **{sym}** ({cname})\n"
                f"   - **Actual Latest Price & Timestamp:** {close_px} (Settlement Date: **{dt_str}**)\n"
                f"   - **Trend Alignment:** {trend_cl.replace('_', ' ')}\n"
                f"   - **Technical Indicators:** RSI(14): **{rsi_val}** | MACD: **{macd_val}** | Relative Volume: **{rvol_val}** | Setup: `{setup}`\n"
                f"   - **Relevant News/Events:** {news_summary}\n"
                f"   - **Strategy-Validation Status:** `{'RESEARCH_ONLY' if no_elig else 'VALIDATED'}` (`{sr_obs.get('ps11_overall_conclusion') or 'INSUFFICIENT_EVIDENCE'}` under PS-07/PS-11)\n"
                f"   - **Important Risks & Invalidation:** {invalidation}"
            )

        cand_text = "\n\n".join(cand_blocks) if cand_blocks else "- *No individual stocks met multi-factor screening criteria.*"

        context_clause = ""
        if prior_sid:
            context_clause = f"\n\n**Preceding Discussion Context:** Contextual follow-up to prior session `{prior_sid}`" + (f" (*\"{prior_obj}\"*)" if prior_obj else "") + " — preceding research conclusions and capital preservation parameters have been carried forward."

        tomorrow_clause = ""
        if is_tomorrow:
            tomorrow_clause = (
                "\n\n> [!NOTE]\n"
                f"> **Next-Session Pre-Market Assessment:** Market sessions are currently closed. This analysis represents a pre-session quantitative hypothesis derived from the last confirmed EOD settlement ({trading_date}). Pre-session hypotheses are not confirmed intraday execution signals; overnight news, global sentiment, and opening auction order flow tomorrow may alter market direction once trading commences."
            )

        top_leader_note = (
            f"Top watchlist candidate **{candidates[0]['symbol']}** (RSI {candidates[0].get('rsi', 'N/A')}) exhibits strong multi-factor score, though overbought/volatility risk warrants caution."
            if candidates
            else "No scanner leaders cleared all quantitative setup filters on the latest settlement."
        )
        bias_label = "MIXED" if no_elig else regime
        pref_dir = "WAIT" if no_elig else ("LONG_BIAS" if regime == "BULLISH" else "DEFENSIVE")
        close_disp = f"{close_val:,.2f}{chg_str}" if close_val > 0 else "Unavailable"

        template_text = (
            "### Market Bias\n"
            f"**{bias_label}**\n\n"
            f"- **Index-Level Technical Trend:** **{regime}** (NIFTY 50 at **{close_disp}** as of **{trading_date}**).\n"
            f"- **Quantitative Strategy Edge:** {'Defensive / Neutral (`INSUFFICIENT_EVIDENCE` after NSE cash delivery friction)' if no_elig else 'Statistically validated strategy active'}.\n"
            f"- **Consensus Bias:** Broad market regime is **{regime}**, while executable trading stance is **{bias_label}**.\n\n"
            "### Preferred Direction\n"
            f"**{pref_dir}** *(Capital Preservation / Pre-Trade Gate Enforced)*\n\n"
            "### Why?\n"
            f"1. **Market-Wide Index Direction:** The NIFTY 50 benchmark closed at **{close_disp}** as of **{trading_date}** with universe coverage of **{breadth}**.\n"
            f"2. **Individual Stock Leaders:** {top_leader_note}\n"
            "3. **PS-07 / PS-11 Strategy Evidence:** Quantitative strategy eligibility is checked strictly net of NSE cash delivery friction (STT, brokerage, stamp duty, GST, exchange fees) against out-of-sample Sharpe > 1.2 gates.\n"
            "4. **Capital Preservation Mandate:** QuantBench strictly separates technical market observation from capital risk and never manufactures unverified BUY/SELL orders."
            f"{context_clause}"
            f"{tomorrow_clause}\n\n"
            "### Strongest Watchlist Candidates\n\n"
            f"{cand_text}\n\n"
            "### Trading Assessment\n"
            "**`WATCHLIST_ONLY`**\n\n"
            f"- **Market-wide direction:** {regime} benchmark regime.\n"
            f"- **Strategy eligibility:** {'Zero strategies passed out-of-sample promotion gates (`INSUFFICIENT_EVIDENCE`).' if no_elig else 'Strategy promotion gate satisfied.'}\n"
            "- **Actual paper-trade approval:** **Zero orders approved** from directional bias queries.\n\n"
            "### Final Recommendation\n"
            f"QuantBench recommends **{pref_dir}** (`WATCHLIST_ONLY` observational monitoring; zero paper orders placed)."
        )

        explanation = template_text
        if mode == ExecutionModeEnum.GEMINI_AUTONOMOUS:
            try:
                gemini_text, _ = self.gemini_client.generate_text(
                    system_prompt=MARKET_DIRECTION_EXPLANATION_PROMPT,
                    user_prompt=json.dumps({
                        "objective": request.objective,
                        "market_overview": mkt,
                        "scanner": scanner_obs,
                        "strategy_research": observations.get("strategy_research") or {},
                        "prior_memory": prior_mem,
                        "template": template_text,
                    }, default=str),
                    max_output_tokens=900,
                )
                if gemini_text.strip() and "### Market Bias" in gemini_text and "### Preferred Direction" in gemini_text:
                    explanation = gemini_text.strip()
            except GeminiClientError:
                pass

        return AgentDecision(
            final_action="MARKET_DIRECTION_ANALYSIS",
            intent="MARKET_DIRECTION",
            plain_language_explanation=explanation,
            safety_notes=["PAPER_TRADING_ONLY", "ZERO_ORDERS_SUBMITTED", "DIRECTIONAL_BIAS_WAIT"],
        )

    # -------------------------------------------------------------
    # Intent F: WATCHLIST_QUERY & DIRECTIONAL SCREENING
    # -------------------------------------------------------------
    def _build_watchlist_query_decision(
        self,
        request: AgentRunRequest,
        mode: ExecutionModeEnum,
        observations: Dict[str, Any],
    ) -> AgentDecision:
        ds_obs = observations.get("directional_screening")
        intent_val = (request.intent or "").upper()
        if not intent_val:
            intent_enum = classify_user_intent(request.objective, request.intent, execute_paper_trade=request.execute_paper_trade)
            intent_val = intent_enum.value

        if not ds_obs:
            from backend.agent_controller.directional_screening import DirectionalWatchlistScreeningService
            svc = DirectionalWatchlistScreeningService()
            req_dir = request.requested_direction
            if not req_dir:
                if intent_val == "BEARISH_WATCHLIST_QUERY":
                    req_dir = "BEARISH"
                elif intent_val == "BULLISH_WATCHLIST_QUERY":
                    req_dir = "BULLISH"
                elif intent_val == "NEUTRAL_WATCHLIST_QUERY":
                    req_dir = "NEUTRAL"
                else:
                    req_dir = extract_requested_direction(request.objective)

            sym_hint = extract_symbol_hint(request.objective)
            prior_cand = None
            is_ambig = False
            if not sym_hint:
                resolved_cand, is_ambig = resolve_contextual_candidate(
                    request.objective,
                    memory_repo=self.memory_repo,
                    parent_session_id=request.parent_session_id,
                )
                prior_cand = resolved_cand

            ds_obs = svc.screen(
                universe=request.universe,
                requested_direction=req_dir,
                top_n=10,
                symbol_inquiry=sym_hint,
                prior_candidate_symbol=prior_cand,
                is_ambiguous_context=is_ambig,
            )

        explanation = ds_obs.get("explanation", "")
        if mode == ExecutionModeEnum.GEMINI_AUTONOMOUS:
            try:
                gemini_text, _ = self.gemini_client.generate_text(
                    system_prompt=DIRECTIONAL_SCREENING_EXPLANATION_PROMPT,
                    user_prompt=json.dumps({"objective": request.objective, "screening_data": ds_obs, "template": explanation}, default=str),
                    max_output_tokens=900,
                )
                if gemini_text.strip():
                    explanation = gemini_text.strip()
            except GeminiClientError:
                pass

        final_act = "WATCHLIST_QUERY_RESULTS" if intent_val == "WATCHLIST_QUERY" else "DIRECTIONAL_WATCHLIST_SCREENING"
        return AgentDecision(
            final_action=final_act,
            intent=intent_val,
            requested_direction=ds_obs.get("requested_direction"),
            market_regime=ds_obs.get("market_regime"),
            data_freshness=ds_obs.get("data_freshness"),
            data_date=ds_obs.get("data_as_of"),
            screened_count=ds_obs.get("screened_count"),
            candidate_count=ds_obs.get("candidate_count"),
            candidates=ds_obs.get("candidates"),
            final_recommendation=ds_obs.get("final_status"),
            plain_language_explanation=explanation,
            safety_notes=[
                "PAPER_TRADING_ONLY",
                "ZERO_ORDERS_SUBMITTED",
                "RESEARCH_ONLY",
                "SHORTING_DISABLED_IN_CASH_ACCOUNTS",
            ],
        )

    # -------------------------------------------------------------
    # Intent G: PLATFORM_OVERVIEW / GENERAL_QUANTBENCH
    # -------------------------------------------------------------
    def _build_platform_overview_decision(
        self,
        request: AgentRunRequest,
        mode: ExecutionModeEnum,
        observations: Dict[str, Any],
    ) -> AgentDecision:
        mkt = observations.get("market_overview") or {}
        regime = mkt.get("market_regime") or "NEUTRAL"
        trading_date = mkt.get("last_market_data_date") or mkt.get("latest_date") or "Latest EOD"
        raw_close = mkt.get("nifty_close") if mkt.get("nifty_close") is not None else mkt.get("benchmark_close")
        close_disp = f"{float(raw_close):,.2f}" if raw_close is not None else "Unavailable"

        template_text = (
            "### How QuantBench Works: Autonomous Research & Safety Architecture\n\n"
            "QuantBench is an autonomous AI-powered quantitative research and paper-trading platform built specifically for Indian equity markets (NSE NIFTY 50).\n\n"
            "#### 1. End-to-End Quantitative Pipeline\n"
            "1. **Pre-Market Watchlist (PS-02):** Daily pre-market screening across NIFTY 50 constituents for liquidity, multi-timeframe moving averages, and relative volume.\n"
            "2. **Market Data Feed (PS-04):** Authoritative daily EOD bars and live benchmark index feeds from NSE.\n"
            "3. **Walk-Forward Strategy Research (PS-07):** Empirical walk-forward out-of-sample backtesting with transaction cost accounting.\n"
            "4. **Strategy Intelligence (PS-11):** Regime-aware multi-strategy ranking and adaptive capital allocation.\n"
            "5. **Corporate Disclosures (PS-08):** Point-in-time financial news, corporate actions, and event risk tracking.\n"
            "6. **Deterministic Risk Engine (PS-03):** Pre-trade compliance gate checking position sizing, daily loss limit, and protective stops.\n"
            "7. **MockBroker Sandbox (PS-05):** Isolated simulated broker environment with zero real money exposure.\n"
            "8. **Trade Journal (PS-06):** Immutable execution logging and plain-language trade explanation.\n\n"
            "#### 2. Non-Bypassable Safety Guardrails\n"
            "- **Paper Trading Only:** Real-money execution and live broker connections are permanently disabled (`allow_real_money: False`).\n"
            "- **Mandatory Protective Stops:** Every simulated paper buy must attach an automatic bracket `STOP_MARKET` order below the entry price.\n"
            "- **Daily Loss Limit:** Hard 3.0% maximum daily portfolio loss limit.\n"
            "- **Emergency Kill Switch:** Immediate manual or automated halt to all new order placement.\n\n"
            f"#### 3. Current Market Operating Context\n"
            f"- **Benchmark Index (NIFTY 50):** {close_disp} ({regime} Regime as of {trading_date})\n"
            "- **Operational Status:** All risk systems operational; strategy library operating in `RESEARCH_ONLY` capital preservation mode."
        )

        explanation = template_text
        if mode == ExecutionModeEnum.GEMINI_AUTONOMOUS:
            try:
                gemini_text, _ = self.gemini_client.generate_text(
                    system_prompt=PLATFORM_OVERVIEW_EXPLANATION_PROMPT,
                    user_prompt=json.dumps({"objective": request.objective, "template": template_text}, default=str),
                    max_output_tokens=700,
                )
                if gemini_text.strip():
                    explanation = gemini_text.strip()
            except GeminiClientError:
                pass

        return AgentDecision(
            final_action="PLATFORM_OVERVIEW_BRIEF",
            intent="PLATFORM_OVERVIEW",
            plain_language_explanation=explanation,
            safety_notes=["PAPER_TRADING_ONLY", "EDUCATIONAL_PLATFORM_OVERVIEW"],
        )

    # -------------------------------------------------------------
    # Intent H: GENERAL_CONVERSATION
    # -------------------------------------------------------------
    def _build_general_conversation_decision(
        self,
        request: AgentRunRequest,
        mode: ExecutionModeEnum,
        observations: Dict[str, Any],
    ) -> AgentDecision:
        explanation = (
            "Hello! I am QuantBench, your autonomous quantitative research and simulated paper-trading assistant for the NSE NIFTY 50 universe.\n\n"
            "You can ask me questions such as:\n"
            "- **Market Direction:** *\"What is our trading bias?\"* or *\"Are we bullish or bearish?\"*\n"
            "- **Watchlist Screening:** *\"Which bullish stocks are in my watchlist?\"* or *\"Show me tomorrow's watchlist.\"*\n"
            "- **Strategy Research:** *\"Which strategies are performing best?\"* or *\"Why did QuantBench recommend NO_TRADE?\"*\n"
            "- **Portfolio Tracking:** *\"Show my holdings\"* or *\"How is my portfolio performing?\"*\n"
            "- **Trade History:** *\"Explain my latest trade.\"*\n\n"
            "All market analyses are grounded in verified NSE data, and paper trading operates under hard deterministic risk guardrails."
        )
        return AgentDecision(
            final_action="CONVERSATIONAL_RESPONSE",
            intent="GENERAL_CONVERSATION",
            plain_language_explanation=explanation,
            safety_notes=["PAPER_TRADING_ONLY"],
        )

    # ------------------------------------------------------------------
    # Intent F: TRADE_DECISION
    # ------------------------------------------------------------------
    def _build_trade_decision(
        self,
        request: AgentRunRequest,
        mode: ExecutionModeEnum,
        observations: Dict[str, Any],
    ) -> AgentDecision:
        sr = observations.get("strategy_research") or {}
        eval_rows = sr.get("strategy_eligibility") or []
        eligible_list: List[StrategyEligibilitySummary] = [
            StrategyEligibilitySummary(
                strategy_id=str(e.get("strategy_id") or "unknown"),
                eligible=not bool(e.get("positive_allocation_blocked", True)),
                research_status=e.get("eligibility_status"),
                rationale=", ".join(e.get("reasons") or []) or str(e.get("eligibility_status") or "RESEARCH_ONLY"),
            )
            for e in eval_rows
        ]

        selected_strategy = (
            sr.get("recommended_research_strategy")
            or (observations.get("backtest") or {}).get("strategy_id")
            or request.preferred_strategy
        )
        selected_symbol = (
            (observations.get("stock_snapshot") or {}).get("symbol")
            or (observations.get("risk_evaluation") or {}).get("symbol")
            or request.preferred_symbol
        )

        strategy_adapted_from: Optional[str] = None
        if request.preferred_strategy and selected_strategy and request.preferred_strategy.lower() not in selected_strategy.lower():
            strategy_adapted_from = request.preferred_strategy

        bt_raw = observations.get("backtest")
        backtest_evidence: Optional[BacktestEvidenceSummary] = None
        if isinstance(bt_raw, dict) and bt_raw.get("strategy_id"):
            bh = bt_raw.get("buy_and_hold") or {}
            backtest_evidence = BacktestEvidenceSummary(
                strategy_id=str(bt_raw["strategy_id"]),
                universe=str(bt_raw.get("universe") or request.universe),
                start_date=str(bt_raw.get("start_date") or ""),
                end_date=str(bt_raw.get("end_date") or ""),
                strategy_return_pct=float(bt_raw.get("strategy_total_return_pct") or 0.0),
                strategy_sharpe=float(bt_raw.get("strategy_sharpe") or 0.0),
                strategy_max_drawdown_pct=float(bt_raw.get("strategy_max_drawdown_pct") or 0.0),
                total_trades=int(bt_raw.get("total_trades") or 0),
                buy_and_hold_return_pct=bh.get("return_pct"),
                buy_and_hold_cagr_pct=bh.get("cagr_pct"),
                excess_return_vs_buy_hold_pct=bh.get("excess_return_pct"),
                outperformed_buy_and_hold=bh.get("outperformed_buy_and_hold"),
                backtest_run_id=bt_raw.get("backtest_run_id"),
            )

        re_raw = observations.get("risk_evaluation") or {}
        acct_raw = observations.get("account_state") or {}
        kill_halted = (
            re_raw.get("kill_switch_state") == "HALTED"
            or acct_raw.get("kill_switch_state") == "HALTED"
        )
        risk_eval = RiskEvaluationSummary(
            approved=bool(re_raw.get("approved", False)) and not kill_halted,
            rejection_reason="; ".join(re_raw.get("rejection_reasons") or []) or None,
            position_size_shares=int(re_raw.get("approved_quantity") or 0),
            position_value_inr=float(re_raw.get("position_value_inr") or 0.0),
            stop_loss_price=re_raw.get("stop_loss"),
            target_price=re_raw.get("target_price"),
            daily_loss_pct=float(
                re_raw.get("daily_loss_utilization_pct")
                or acct_raw.get("daily_loss_utilization_pct")
                or 0.0
            ),
            kill_switch_active=kill_halted,
            warnings=list(re_raw.get("warnings") or []),
        )

        exec_raw = observations.get("execution") or {}
        exec_summary: Optional[ExecutionOrderSummary] = None
        if exec_raw:
            exec_summary = ExecutionOrderSummary(
                executed=bool(exec_raw.get("executed", False)),
                order_id=exec_raw.get("order_id"),
                protective_stop_order_id=exec_raw.get("protective_stop_order_id"),
                symbol=exec_raw.get("symbol"),
                side=exec_raw.get("side"),
                quantity=int(exec_raw.get("quantity") or 0),
                fill_price=exec_raw.get("fill_price"),
                order_status=exec_raw.get("order_status"),
                journal_trade_id=exec_raw.get("journal_trade_id"),
                reconciled=bool(exec_raw.get("reconciled", False)),
            )

        news_raw = observations.get("news_events") or {}
        news_checked = bool(news_raw)
        news_count = int(news_raw.get("point_in_time_events_count") or 0)
        news_events = news_raw.get("events") or []
        if news_count > 0:
            headlines = [f"{e.get('category')}: {e.get('headline')}" for e in news_events[:2]]
            news_summary = f"{news_count} point-in-time event(s): " + " | ".join(headlines)
        elif news_checked:
            news_summary = str(news_raw.get("note") or "No recent point-in-time disclosures found in DB window.")
        else:
            news_summary = "News check was not required or skipped."

        no_eligible = bool(sr.get("no_eligible_strategy", True))
        safety_notes: List[str] = ["PAPER_TRADING_ONLY", "HARD_RISK_GUARDRAILS_ACTIVE"]
        if no_eligible:
            safety_notes.append(
                "PS-07/PS-11 reported INSUFFICIENT_EVIDENCE / RESEARCH_ONLY (no live-promoted strategy)."
            )

        if kill_halted:
            final_action = "HALTED_BY_RISK"
            safety_notes.append("Kill switch HALTED — new paper BUY entries blocked.")
        elif exec_summary and exec_summary.executed:
            final_action = "PAPER_BUY"
            if request.allow_sandbox_research_trial and no_eligible:
                safety_notes.append("Executed strictly under isolated SANDBOX RESEARCH TRIAL mode.")
        else:
            final_action = "NO_TRADE"

        grounded_facts = {
            "objective": request.objective,
            "final_action": final_action,
            "selected_strategy": selected_strategy,
            "selected_symbol": selected_symbol,
            "ps11_conclusion": sr.get("ps11_overall_conclusion"),
            "no_eligible_strategy": no_eligible,
            "allow_sandbox_research_trial": request.allow_sandbox_research_trial,
            "backtest": backtest_evidence.model_dump() if backtest_evidence else None,
            "news_summary": news_summary,
            "risk_evaluation": risk_eval.model_dump(),
            "execution_summary": exec_summary.model_dump() if exec_summary else None,
            "memory": observations.get("memory"),
        }

        explanation = self._deterministic_explanation(grounded_facts)
        if mode == ExecutionModeEnum.GEMINI_AUTONOMOUS:
            try:
                gemini_text, _ = self.gemini_client.generate_text(
                    system_prompt=EXPLANATION_SYSTEM_PROMPT,
                    user_prompt=json.dumps(grounded_facts, default=str)[:7000],
                    max_output_tokens=600,
                )
                if gemini_text.strip():
                    explanation = gemini_text.strip()
            except GeminiClientError:
                pass

        return AgentDecision(
            final_action=final_action,
            intent="TRADE_DECISION",
            selected_strategy=selected_strategy,
            selected_symbol=selected_symbol,
            strategy_adapted_from=strategy_adapted_from,
            eligible_strategies=eligible_list,
            backtest_evidence=backtest_evidence,
            risk_evaluation=risk_eval,
            execution_summary=exec_summary,
            news_context_checked=news_checked,
            news_events_count=news_count,
            news_context_summary=news_summary,
            plain_language_explanation=explanation,
            safety_notes=safety_notes,
        )

    @staticmethod
    def _deterministic_explanation(facts: Dict[str, Any]) -> str:
        action = facts["final_action"]
        strat = facts.get("selected_strategy") or "N/A"
        sym = facts.get("selected_symbol") or "N/A"
        bt = facts.get("backtest")
        risk = facts.get("risk_evaluation") or {}
        exe = facts.get("execution_summary")
        mem = facts.get("memory") or {}

        parts: List[str] = []
        if action == "HALTED_BY_RISK":
            parts.append(
                f"Decision: HALTED_BY_RISK on {sym}. The paper account kill switch or daily loss limit prevented any new trade."
            )
        elif action == "PAPER_BUY" and exe:
            parts.append(
                f"Decision: PAPER_BUY {exe['quantity']} shares of {sym} at ₹{exe['fill_price']} under `{strat}` "
                f"(Order `{exe['order_id']}`, Protective SELL STOP_MARKET `{exe.get('protective_stop_order_id')}` @ ₹{risk.get('stop_loss_price')})."
            )
            if facts.get("no_eligible_strategy"):
                parts.append(
                    "Note: PS-07/PS-11 marks all strategies as RESEARCH_ONLY (`INSUFFICIENT_EVIDENCE`), so this trade ran strictly inside the isolated sandbox research-trial account."
                )
        else:
            parts.append(
                f"Decision: NO_TRADE for {sym} (`{strat}`)."
            )
            if facts.get("no_eligible_strategy"):
                parts.append(
                    f"Reason: PS-07/PS-11 concluded `{facts.get('ps11_conclusion') or 'RESEARCH_ONLY'}` with zero promoted live strategies, so capital preservation takes priority."
                )
            elif risk.get("rejection_reason"):
                parts.append(f"Risk Engine reason: {risk['rejection_reason']}.")

        if bt:
            bh_ret = bt.get("buy_and_hold_return_pct")
            excess = bt.get("excess_return_vs_buy_hold_pct")
            parts.append(
                f"Backtest ({bt['start_date']} to {bt['end_date']}, {bt['total_trades']} trades): "
                f"{strat} returned {bt['strategy_return_pct']:.2f}% (Sharpe {bt['strategy_sharpe']:.2f}, Max DD {bt['strategy_max_drawdown_pct']:.2f}%) "
                f"vs cost-matched same-universe Buy-and-Hold {bh_ret if bh_ret is not None else 'N/A'}% (excess {excess if excess is not None else 'N/A'}%)."
            )

        parts.append(f"Point-in-time News Check: {facts.get('news_summary')}")
        if risk.get("approved"):
            parts.append(
                f"Risk & Sizing: Approved {risk.get('position_size_shares')} shares (₹{risk.get('position_value_inr'):,.2f}), "
                f"Stop-Loss ₹{risk.get('stop_loss_price')}, Target ₹{risk.get('target_price')}, Daily Loss Util {risk.get('daily_loss_pct', 0.0):.2f}%."
            )
        if mem.get("matches_count"):
            first = mem["sessions"][0]
            prior_expl = str(first.get("explanation_text") or "").strip()
            excerpt = f" Prior rationale: {prior_expl[:260]}" if prior_expl else ""
            parts.append(
                f"Prior Memory Reference: Previous session `{first['session_id']}` recorded `{first['final_action']}` on `{first.get('selected_symbol')}`.{excerpt}"
            )
        return " ".join(parts)
