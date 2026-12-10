"""Deep inspect of specific agent sessions and tool issues."""
import sqlite3, json
con = sqlite3.connect("data/market_data.db")
con.row_factory = sqlite3.Row
cur = con.cursor()

print("--- TOOL CALLS SESS 3B6089408252 ---")
for r in cur.execute(
    "SELECT call_id, step_index, tool_name, status, error_message FROM agent_tool_calls WHERE session_id = ? ORDER BY id",
    ("AGSESS_3B6089408252",),
).fetchall():
    em = r["error_message"][:80] if r["error_message"] else None
    print(f"  {r['call_id']} step={r['step_index']} {r['tool_name']} -> {r['status']} err={em}")

print()
print("--- PLAN STEPS AGSESS_C3FB97187D1C ---")
row = cur.execute("SELECT plan_json, final_action, status FROM agent_sessions WHERE session_id = ?", ("AGSESS_C3FB97187D1C",)).fetchone()
plan = json.loads(row["plan_json"]) if row else {}
print(f"  final_action={row['final_action']}  session_status={row['status']}")
for s in plan.get("steps", []):
    print(f"  step {s.get('step_no')} '{s.get('title')}' -> {s.get('status')}")

print()
print("--- RUNNING SESSIONS (zombie check) ---")
for r in cur.execute("SELECT session_id, status, paper_account_id, created_at_utc FROM agent_sessions WHERE status = 'RUNNING'").fetchall():
    print(dict(r))

con.close()

