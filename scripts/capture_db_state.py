"""Capture a read-only DB state snapshot for the reliability audit."""
import sqlite3, json, sys
from pathlib import Path

DB_PATH = Path("data/market_data.db")
con = sqlite3.connect(str(DB_PATH))
con.row_factory = sqlite3.Row
cur = con.cursor()

def q(sql, *args):
    try:
        return cur.execute(sql, args).fetchall()
    except Exception as e:
        return [{"error": str(e)}]

def q1(sql, *args):
    r = q(sql, *args)
    return dict(r[0]) if r else None

state = {
    "table_counts": {
        "stocks": q("SELECT COUNT(*) n FROM stocks")[0][0],
        "backtest_runs": q("SELECT COUNT(*) n FROM backtest_runs")[0][0],
        "research_experiments": q("SELECT COUNT(*) n FROM research_experiments")[0][0],
        "financial_events": q("SELECT COUNT(*) n FROM financial_events")[0][0],
        "agent_sessions": q("SELECT COUNT(*) n FROM agent_sessions")[0][0],
        "agent_tool_calls": q("SELECT COUNT(*) n FROM agent_tool_calls")[0][0],
        "agent_timeline_events": q("SELECT COUNT(*) n FROM agent_timeline_events")[0][0],
        "paper_orders": q("SELECT COUNT(*) n FROM paper_orders")[0][0],
        "paper_positions": q("SELECT COUNT(*) n FROM paper_positions")[0][0],
        "paper_fills": q("SELECT COUNT(*) n FROM paper_fills")[0][0],
        "trade_journal_entries": q("SELECT COUNT(*) n FROM trade_journal_entries")[0][0],
        "portfolio_construction_runs": q("SELECT COUNT(*) n FROM portfolio_construction_runs")[0][0],
    },
    "paper_accounts": [dict(r) for r in q("SELECT account_id, account_name, cash_balance, kill_switch_state, account_status, account_type FROM paper_accounts")],
    "paper_orders_recent": [dict(r) for r in q("SELECT account_id, order_id, broker_order_id, symbol, side, order_type, quantity, status, trigger_price, limit_price, session_id, created_at FROM paper_orders ORDER BY created_at DESC LIMIT 30")],
    "paper_positions": [dict(r) for r in q("SELECT account_id, symbol, quantity, average_entry_price, realized_pnl FROM paper_positions WHERE quantity != 0")],
    "paper_fills_recent": [dict(r) for r in q("SELECT account_id, order_id, symbol, side, quantity, fill_price, fill_type, created_at FROM paper_fills ORDER BY created_at DESC LIMIT 20")],
    "agent_sessions_recent": [dict(r) for r in q("SELECT session_id, goal, status, paper_account_id, execution_mode, created_at FROM agent_sessions ORDER BY created_at DESC LIMIT 15")],
    "agent_sessions_by_id": {},
    "journal_entries_recent": [dict(r) for r in q("SELECT entry_id, account_id, symbol, action, session_id, created_at FROM trade_journal_entries ORDER BY created_at DESC LIMIT 20")],
}

# Specific sessions
for sess_id in ["AGSESS_C3FB97187D1C", "AGSESS_3B6089408252"]:
    tools = [dict(r) for r in q("SELECT step, tool_name, success, error, duration_ms, created_at FROM agent_tool_calls WHERE session_id = ? ORDER BY step", sess_id)]
    timeline = [dict(r) for r in q("SELECT event_type, description, metadata, created_at FROM agent_timeline_events WHERE session_id = ? ORDER BY created_at", sess_id)]
    sess = q("SELECT * FROM agent_sessions WHERE session_id = ?", sess_id)
    state["agent_sessions_by_id"][sess_id] = {
        "session": dict(sess[0]) if sess else None,
        "tool_calls": tools,
        "timeline": timeline,
    }

print(json.dumps(state, indent=2, default=str))
con.close()

