"""
Single-Command End-to-End Hackathon Demonstration for QuantBench Autonomous Agent.

Supports two explicit, honest operating modes:
  - `live_research`      : Evaluates current NIFTY_50 market, news, PS-07/PS-11 research,
                           and backtests vs Buy-and-Hold honestly (prefers NO_TRADE when
                           no strategy passes PS-07/PS-11 promotion gates).
  - `deterministic_demo` : Runs the complete isolated sandbox paper-trading lifecycle on
                           `paper_hackathon_demo` (Gemini/Fallback plan -> Research & News
                           -> Backtest vs Buy-and-Hold -> Risk Sizing -> MockBroker Fill
                           -> Auto Protective SELL STOP_MARKET -> Plain-Language Journal
                           -> Kill Switch Block Test -> Memory Follow-up Recall).

NEVER touches protected baseline account `paper_nifty50_default`, real brokers, or
historical research archives (`backtest_runs`, `research_experiments`, `financial_events`, etc.).
"""

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import sys
from typing import Any, Dict

# Ensure workspace root is importable when invoked as `python scripts/paper_hackathon_demo.py`
_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from backend.agent_controller import AgentRunRequest, AgentService
from backend.agent_controller.exceptions import AgentSafetyViolationError


def run_hackathon_demo(
    mode: str = "deterministic_demo",
    account_id: str = "paper_hackathon_demo",
    symbol: str = "RELIANCE.NS",
    strategy: str = "trend_following",
    skip_kill_switch_drill: bool = False,
) -> Dict[str, Any]:
    svc = AgentService()
    gemini_status = svc.get_gemini_status(validate_live=False)

    print("=" * 72)
    print("QUANTBENCH NSE — AUTONOMOUS QUANTITATIVE & PAPER TRADING AGENT DEMO")
    print("=" * 72)
    print(f"Mode           : {mode}")
    print(f"Isolated Acct  : {account_id} (paper_nifty50_default protected & untouched)")
    print(f"Gemini Status  : {gemini_status.status.value} ({gemini_status.message})")
    print("-" * 72)

    if mode == "live_research":
        req = AgentRunRequest(
            objective=f"Analyze NIFTY_50 using PS-07/PS-11, inspect news for {symbol}, backtest {strategy} vs Buy-and-Hold, and decide honestly.",
            paper_account_id=account_id,
            execute_paper_trade=False,
            allow_sandbox_research_trial=False,
            preferred_strategy=strategy,
            preferred_symbol=symbol,
        )
        run1 = svc.run_objective(req)
        summary = {
            "mode": mode,
            "gemini_status": gemini_status.model_dump(),
            "session": run1.model_dump(),
        }
        print(f"[Session {run1.session_id}] Final Action: {run1.decision.final_action}")
        print(f"Explanation: {run1.decision.plain_language_explanation}")
        return summary

    # Mode B: deterministic_demo — full isolated end-to-end compliance showcase
    # Ensure account exists & is ACTIVE before demo run
    acc = svc.safety_guard.resolve_paper_account(account_id, allow_create_isolated=True)
    assert acc is not None
    if acc.kill_switch_state.value == "HALTED":
        svc.reset_kill_switch(account_id, operator_note="DEMO_PREFLIGHT_RESET")

    # Release any leftover open position cleanly so demo starts fresh on isolated account
    open_pos = svc.broker.get_positions(acc.account_id)
    for pos in open_pos:
        if pos.net_quantity > 0:
            svc.agent.registry._tool_close_paper_position(
                type(
                    "_C",
                    (),
                    {
                        "paper_account_id": account_id,
                        "symbol": pos.symbol,
                        "exit_price": None,
                        "agent_session_id": None,
                        "reason": "DEMO_PREFLIGHT_RESET",
                    },
                )()
            )

    print("\n[Step 1/4] Autonomous Research + Strategy + Backtest vs Buy-and-Hold + Risk + Paper Buy + Protective Stop...")
    req1 = AgentRunRequest(
        objective=(
            f"Analyze {strategy} on {symbol}, check point-in-time news and PS-07/PS-11, "
            f"compare backtest vs cost-matched Buy-and-Hold, and execute one isolated paper trade with protective stop-loss."
        ),
        paper_account_id=account_id,
        execute_paper_trade=True,
        allow_sandbox_research_trial=True,
        preferred_strategy=strategy,
        preferred_symbol=symbol,
    )
    run1 = svc.run_objective(req1)
    d1 = run1.decision
    print(f"  Session ID         : {run1.session_id}")
    print(f"  Execution Mode     : {run1.execution_mode.value}")
    print(f"  Final Action       : {d1.final_action}")
    if d1.backtest_evidence:
        bt = d1.backtest_evidence
        print(
            f"  Backtest vs B&H    : Strategy={bt.strategy_return_pct:.2f}% | "
            f"Buy&Hold={bt.buy_and_hold_return_pct}% | Excess={bt.excess_return_vs_buy_hold_pct}%"
        )
    if d1.execution_summary and d1.execution_summary.executed:
        ex = d1.execution_summary
        print(
            f"  Paper Fill         : {ex.quantity} {ex.symbol} @ INR {ex.fill_price} | "
            f"Order={ex.order_id} | Protective SELL STOP={ex.protective_stop_order_id} | Journal={ex.journal_trade_id}"
        )
    print(f"  Plain Explanation  : {d1.plain_language_explanation}")

    ks_drill: Dict[str, Any] = {"skipped": skip_kill_switch_drill}
    if not skip_kill_switch_drill:
        print("\n[Step 2/4] Human Kill-Switch Drill (halt -> verify BUY blocked -> recover)...")
        halted = svc.trigger_kill_switch(account_id, reason="DEMO_KILL_SWITCH_VERIFICATION")
        blocked_ok = False
        block_msg = ""
        try:
            svc.safety_guard.verify_paper_buy_allowed(
                account=acc,
                symbol=symbol,
                quantity=1,
                stop_loss=100.0,
                entry_price=200.0,
                strategy_id=strategy,
            )
        except AgentSafetyViolationError as exc:
            blocked_ok = True
            block_msg = str(exc)
        recovered = svc.reset_kill_switch(account_id, operator_note="DEMO_POST_DRILL_RECOVERY")
        ks_drill = {
            "halted_state": halted["kill_switch_state"],
            "buy_blocked_while_halted": blocked_ok,
            "block_message": block_msg,
            "recovered_state": recovered["kill_switch_state"],
        }
        print(f"  Halted -> Blocked BUY={blocked_ok} -> Recovered={recovered['kill_switch_state']}")

    print("\n[Step 3/4] Persistent Agent Memory Follow-Up Query...")
    req2 = AgentRunRequest(
        objective=f"Why did you execute or reject {symbol} in the previous analysis?",
        paper_account_id=account_id,
        execute_paper_trade=False,
        parent_session_id=run1.session_id,
        preferred_symbol=symbol,
        preferred_strategy=strategy,
    )
    run2 = svc.run_objective(req2)
    print(f"  Follow-up Session  : {run2.session_id} | Tools Used={len(run2.tool_calls)}")
    print(f"  Memory Answer      : {run2.decision.plain_language_explanation[:260]}...")

    print("\n[Step 4/4] Exporting Demo Evidence Report...")
    acct_overview = svc.get_paper_account_overview(account_id)
    journal_overview = svc.agent.registry._tool_trade_journal_summary(
        type("_J", (), {"paper_account_id": account_id, "allow_create_isolated": False})()
    )
    report_payload = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "mode": mode,
        "gemini_status": gemini_status.model_dump(),
        "primary_session": run1.model_dump(),
        "kill_switch_drill": ks_drill,
        "memory_followup_session": run2.model_dump(),
        "isolated_paper_account": acct_overview,
        "trade_journal": journal_overview,
    }
    out_dir = _ROOT / "reports" / "agent_demo"
    out_dir.mkdir(parents=True, exist_ok=True)
    out_file = out_dir / "latest_hackathon_demo.json"
    out_file.write_text(json.dumps(report_payload, indent=2, default=str), encoding="utf-8")
    print(f"  Saved report       : {out_file}")
    print("=" * 72)
    return report_payload


def main() -> None:
    p = argparse.ArgumentParser(description="QuantBench PS-02 Autonomous Agent Demo")
    p.add_argument("--mode", default="deterministic_demo", choices=["deterministic_demo", "live_research"])
    p.add_argument("--account", default="paper_hackathon_demo")
    p.add_argument("--symbol", default="RELIANCE.NS")
    p.add_argument("--strategy", default="trend_following")
    p.add_argument("--skip-kill-switch-drill", action="store_true")
    args = p.parse_args()
    run_hackathon_demo(
        mode=args.mode,
        account_id=args.account,
        symbol=args.symbol,
        strategy=args.strategy,
        skip_kill_switch_drill=args.skip_kill_switch_drill,
    )


if __name__ == "__main__":
    main()

