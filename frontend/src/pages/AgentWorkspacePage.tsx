import React, { useCallback, useEffect, useState } from "react";
import {
  AlertOctagon,
  Bot,
  CheckCircle2,
  KeyRound,
  Play,
  RefreshCw,
  ShieldAlert,
  ShieldCheck,
} from "lucide-react";
import { ErrorState, LoadingState, MetricCard, StatusBadge, formatInr } from "../components/Common";
import { dashboardApi } from "../services/api";
import type { AgentRunResultData, GeminiHealthStatus } from "../types/dashboard";

const PRESETS = [
  {
    label: "Honest Research & Strategy Check (NIFTY_50)",
    objective: "Analyze NIFTY_50 using PS-07/PS-11, check news for RELIANCE.NS, and backtest against Buy-and-Hold.",
    execute: false,
    sandbox: false,
  },
  {
    label: "Isolated Paper Trade + Protective Stop Demo",
    objective: "Evaluate trend_following on RELIANCE.NS vs Buy-and-Hold and execute one isolated paper trade with protective stop-loss and plain-language journal.",
    execute: true,
    sandbox: true,
  },
  {
    label: "Memory Recall Follow-up",
    objective: "Why did you make the previous decision and what happened to RELIANCE.NS?",
    execute: false,
    sandbox: false,
  },
];

export const AgentWorkspacePage: React.FC = () => {
  const [statusData, setStatusData] = useState<any>(null);
  const [gemini, setGemini] = useState<GeminiHealthStatus | null>(null);
  const [paperAcct, setPaperAcct] = useState<any>(null);
  const [journal, setJournal] = useState<any>(null);
  const [sessions, setSessions] = useState<any[]>([]);
  const [activeRun, setActiveRun] = useState<AgentRunResultData | null>(null);

  const [objective, setObjective] = useState<string>(PRESETS[0].objective);
  const [accountId, setAccountId] = useState<string>("paper_hackathon_demo");
  const [executePaperTrade, setExecutePaperTrade] = useState<boolean>(false);
  const [allowSandboxTrial, setAllowSandboxTrial] = useState<boolean>(false);

  const [loading, setLoading] = useState<boolean>(true);
  const [running, setRunning] = useState<boolean>(false);
  const [validatingKey, setValidatingKey] = useState<boolean>(false);
  const [error, setError] = useState<string | null>(null);
  const [actionMsg, setActionMsg] = useState<string | null>(null);

  const loadWorkspace = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [stRes, sessRes, acctRes] = await Promise.all([
        dashboardApi.agentStatus(),
        dashboardApi.agentSessions(15),
        dashboardApi.agentPaperAccount(accountId),
      ]);
      setStatusData(stRes.data);
      setGemini(stRes.data?.gemini || null);
      const list = sessRes.data?.sessions || [];
      setSessions(list);
      setPaperAcct(acctRes.data?.account || null);
      setJournal(acctRes.data?.journal || null);

      if (list.length > 0 && !activeRun) {
        const detail = await dashboardApi.agentSessionDetail(list[0].session_id);
        if (detail.data?.session) {
          setActiveRun({
            session_id: detail.data.session.session_id,
            parent_session_id: detail.data.session.parent_session_id,
            user_objective: detail.data.session.user_objective,
            execution_mode: detail.data.session.execution_mode,
            status: detail.data.session.status,
            gemini_status: detail.data.session.gemini_status,
            paper_account_id: detail.data.session.paper_account_id,
            plan: detail.data.plan || { objective: detail.data.session.user_objective, paper_account_id: accountId, mode: detail.data.session.execution_mode, steps: [], notes: [] },
            decision: detail.data.decision || {
              final_action: detail.data.session.final_action || "UNKNOWN",
              eligible_strategies: [],
              news_context_checked: false,
              news_events_count: 0,
              news_context_summary: "",
              plain_language_explanation: detail.data.explanation_text || "",
              safety_notes: [],
            },
            tool_calls: detail.data.tool_calls || [],
            timeline: detail.data.timeline || [],
            safety_flags: stRes.data?.safety || {},
            created_at_utc: detail.data.session.created_at_utc,
            completed_at_utc: detail.data.session.completed_at_utc || "",
          });
        }
      }
    } catch (err: any) {
      setError(err?.message || "Failed to load Autonomous Agent workspace.");
    } finally {
      setLoading(false);
    }
  }, [accountId, activeRun]);

  useEffect(() => {
    void loadWorkspace();
  }, []); // initial load

  const handleRunAgent = async (e?: React.FormEvent) => {
    if (e) e.preventDefault();
    if (!objective.trim()) return;
    setRunning(true);
    setActionMsg(null);
    setError(null);
    try {
      const res = await dashboardApi.agentRun({
        objective: objective.trim(),
        paper_account_id: accountId.trim() || "paper_hackathon_demo",
        execute_paper_trade: executePaperTrade,
        allow_sandbox_research_trial: allowSandboxTrial,
        parent_session_id: activeRun?.session_id || null,
      });
      if (res.data?.result) {
        setActiveRun(res.data.result);
      }
      if (res.data?.paper_account) setPaperAcct(res.data.paper_account);
      if (res.data?.journal) setJournal(res.data.journal);
      const sessRes = await dashboardApi.agentSessions(15);
      setSessions(sessRes.data?.sessions || []);
      setActionMsg(`Session ${res.data?.result?.session_id} completed (${res.data?.result?.decision?.final_action}).`);
    } catch (err: any) {
      setError(err?.message || "Agent execution failed.");
    } finally {
      setRunning(false);
    }
  };

  const handleKillSwitch = async (action: "TRIP" | "RESET") => {
    setError(null);
    setActionMsg(null);
    try {
      const res = await dashboardApi.agentKillSwitch({
        paper_account_id: accountId.trim() || "paper_hackathon_demo",
        action,
        reason: action === "TRIP" ? "HUMAN_EMERGENCY_STOP_FROM_UI" : "HUMAN_OPERATOR_RESET_FROM_UI",
      });
      if (res.data?.paper_account) setPaperAcct(res.data.paper_account);
      setActionMsg(
        action === "TRIP"
          ? `Kill switch HALTED on ${accountId}. New paper BUYs blocked.`
          : `Kill switch recovered to ACTIVE on ${accountId}.`
      );
    } catch (err: any) {
      setError(err?.message || "Failed to update kill switch.");
    }
  };

  const handleValidateKey = async () => {
    setValidatingKey(true);
    setActionMsg(null);
    try {
      const res = await dashboardApi.agentValidateKey();
      const g = res.data?.gemini;
      setGemini(g);
      setActionMsg(`Gemini status: ${g?.status} — ${g?.message}`);
    } catch (err: any) {
      setError(err?.message || "Gemini key validation failed.");
    } finally {
      setValidatingKey(false);
    }
  };

  const selectSession = async (sessionId: string) => {
    try {
      const detail = await dashboardApi.agentSessionDetail(sessionId);
      if (detail.data?.session) {
        setActiveRun({
          session_id: detail.data.session.session_id,
          parent_session_id: detail.data.session.parent_session_id,
          user_objective: detail.data.session.user_objective,
          execution_mode: detail.data.session.execution_mode,
          status: detail.data.session.status,
          gemini_status: detail.data.session.gemini_status,
          paper_account_id: detail.data.session.paper_account_id,
          plan: detail.data.plan || { objective: detail.data.session.user_objective, paper_account_id: accountId, mode: detail.data.session.execution_mode, steps: [], notes: [] },
          decision: detail.data.decision || {
            final_action: detail.data.session.final_action || "UNKNOWN",
            eligible_strategies: [],
            news_context_checked: false,
            news_events_count: 0,
            news_context_summary: "",
            plain_language_explanation: detail.data.explanation_text || "",
            safety_notes: [],
          },
          tool_calls: detail.data.tool_calls || [],
          timeline: detail.data.timeline || [],
          safety_flags: statusData?.safety || {},
          created_at_utc: detail.data.session.created_at_utc,
          completed_at_utc: detail.data.session.completed_at_utc || "",
        });
      }
    } catch (err: any) {
      setError(err?.message || "Could not load session detail.");
    }
  };

  if (loading && !statusData) return <LoadingState label="Initializing Autonomous Agent Workspace..." />;

  const dec = activeRun?.decision;
  const bt = dec?.backtest_evidence;
  const risk = dec?.risk_evaluation;
  const exe = dec?.execution_summary;
  const ksHalted = paperAcct?.kill_switch_state === "HALTED";

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
      {error && <ErrorState message={error} onRetry={loadWorkspace} />}
      {actionMsg && (
        <div className="card" style={{ borderColor: "rgba(59, 130, 246, 0.45)", padding: "10px 14px" }}>
          <CheckCircle2 size={14} style={{ marginRight: 6, verticalAlign: "middle" }} />
          <span>{actionMsg}</span>
        </div>
      )}

      {/* Panel J: Top Gemini, Mode & Safety Strip */}
      <div className="grid-4">
        <MetricCard
          label="Gemini LLM Status"
          value={gemini?.status || "NOT_CONFIGURED"}
          sublabel={gemini?.fallback_mode_active ? "Deterministic fallback active" : `Model: ${gemini?.model}`}
          status={gemini?.status === "CONNECTED" ? "ELIGIBLE" : "WARN"}
        />
        <MetricCard
          label="Execution Mode"
          value={activeRun?.execution_mode || (gemini?.fallback_mode_active ? "DETERMINISTIC_FALLBACK" : "GEMINI_AUTONOMOUS")}
          sublabel={`Isolated Account: ${accountId}`}
          status="RESEARCH_ONLY"
        />
        <MetricCard
          label="Kill Switch Guard"
          value={paperAcct?.kill_switch_state || "ACTIVE"}
          sublabel={`Daily Loss Util: ${paperAcct?.daily_loss_utilization_pct ?? 0}%`}
          status={ksHalted ? "CRITICAL" : "PASSED"}
        />
        <MetricCard
          label="Broker Safety Boundary"
          value="PAPER_ONLY"
          sublabel="allow_real_money=false | baseline protected"
          status="HEALTHY"
        />
      </div>

      {/* Controls Strip: Kill Switch + Gemini Live Test */}
      <div className="card" style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 10 }}>
        <div style={{ display: "flex", alignItems: "center", gap: 10, flexWrap: "wrap" }}>
          <Bot size={18} />
          <strong>Autonomous Agent Safety & Connection Controls</strong>
          <StatusBadge status={gemini?.status || "NOT_CONFIGURED"} />
          <span className="text-secondary" style={{ fontSize: 12 }}>{gemini?.message}</span>
        </div>
        <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
          <button className="btn" onClick={handleValidateKey} disabled={validatingKey}>
            <KeyRound size={14} /> {validatingKey ? "Checking..." : "Test Gemini Key"}
          </button>
          <button className="btn" onClick={() => void loadWorkspace()}>
            <RefreshCw size={14} /> Refresh
          </button>
          {ksHalted ? (
            <button className="btn" onClick={() => void handleKillSwitch("RESET")} style={{ borderColor: "#22c55e" }}>
              <ShieldCheck size={14} /> Reset Kill Switch
            </button>
          ) : (
            <button
              className="btn"
              onClick={() => void handleKillSwitch("TRIP")}
              style={{ borderColor: "#ef4444", color: "#fca5a5" }}
            >
              <AlertOctagon size={14} /> EMERGENCY STOP / KILL SWITCH
            </button>
          )}
        </div>
      </div>

      {/* Panel A: Agent Objective Input */}
      <form className="card" onSubmit={handleRunAgent} style={{ display: "flex", flexDirection: "column", gap: 12 }}>
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 8 }}>
          <strong>A. Autonomous Quantitative Objective</strong>
          <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
            {PRESETS.map((p) => (
              <button
                type="button"
                key={p.label}
                className="btn"
                onClick={() => {
                  setObjective(p.objective);
                  setExecutePaperTrade(p.execute);
                  setAllowSandboxTrial(p.sandbox);
                }}
              >
                {p.label}
              </button>
            ))}
          </div>
        </div>
        <textarea
          aria-label="Agent Objective"
          rows={2}
          value={objective}
          onChange={(e) => setObjective(e.target.value)}
          style={{
            width: "100%",
            padding: 10,
            borderRadius: 6,
            background: "rgba(15, 23, 42, 0.7)",
            border: "1px solid var(--border-color)",
            color: "var(--text-primary)",
            fontFamily: "inherit",
          }}
        />
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 12 }}>
          <div style={{ display: "flex", gap: 16, alignItems: "center", flexWrap: "wrap", fontSize: 13 }}>
            <label>
              Isolated Paper Account:{" "}
              <input
                aria-label="Paper Account ID"
                value={accountId}
                onChange={(e) => setAccountId(e.target.value)}
                style={{
                  padding: "4px 8px",
                  borderRadius: 4,
                  background: "rgba(15,23,42,0.8)",
                  border: "1px solid var(--border-color)",
                  color: "var(--text-primary)",
                }}
              />
            </label>
            <label style={{ display: "flex", alignItems: "center", gap: 6 }}>
              <input
                type="checkbox"
                checked={executePaperTrade}
                onChange={(e) => setExecutePaperTrade(e.target.checked)}
              />
              Execute Isolated Paper Order (if Risk approves)
            </label>
            <label style={{ display: "flex", alignItems: "center", gap: 6 }}>
              <input
                type="checkbox"
                checked={allowSandboxTrial}
                onChange={(e) => setAllowSandboxTrial(e.target.checked)}
              />
              Allow Sandbox Trial when PS-07/PS-11 = RESEARCH_ONLY
            </label>
          </div>
          <button className="btn btn-primary" type="submit" disabled={running}>
            <Play size={14} /> {running ? "Running Agent..." : "Run Autonomous Agent"}
          </button>
        </div>
      </form>

      {activeRun && (
        <>
          {/* Panel H: Plain-Language Retail Explanation */}
          <div className="card" style={{ borderColor: "rgba(56, 189, 248, 0.35)" }}>
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 8 }}>
              <strong>H. Plain-Language Agent Decision & Explanation</strong>
              <div style={{ display: "flex", gap: 8, alignItems: "center" }}>
                <StatusBadge status={dec?.final_action} />
                <span className="mono text-secondary" style={{ fontSize: 11 }}>{activeRun.session_id}</span>
              </div>
            </div>
            <p style={{ lineHeight: 1.55, margin: "6px 0 10px 0" }}>{dec?.plain_language_explanation}</p>
            <div className="text-secondary" style={{ fontSize: 12 }}>
              <strong>News Check:</strong> {dec?.news_context_summary}
            </div>
          </div>

          {/* Panel E & F: Strategy Selection + Backtest vs Buy-and-Hold + Risk */}
          <div className="grid-2">
            <div className="card">
              <div style={{ display: "flex", justifyContent: "space-between", marginBottom: 8 }}>
                <strong>E. Strategy Selection & Cost-Matched Buy-and-Hold</strong>
                <StatusBadge status={dec?.selected_strategy || "N/A"} />
              </div>
              {bt ? (
                <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 8, fontSize: 13 }}>
                  <div>Strategy ({bt.strategy_id}): <strong>{bt.strategy_return_pct}%</strong></div>
                  <div>Same-Universe Buy-and-Hold: <strong>{bt.buy_and_hold_return_pct ?? "N/A"}%</strong></div>
                  <div>Sharpe Ratio: <strong>{bt.strategy_sharpe}</strong></div>
                  <div>Excess vs Buy-and-Hold: <strong>{bt.excess_return_vs_buy_hold_pct ?? "N/A"}%</strong></div>
                  <div>Max Drawdown: <strong>{bt.strategy_max_drawdown_pct}%</strong></div>
                  <div>Trades Simulated: <strong>{bt.total_trades}</strong></div>
                </div>
              ) : (
                <div className="text-secondary">No backtest comparison executed in this session.</div>
              )}
            </div>

            <div className="card">
              <div style={{ display: "flex", justifyContent: "space-between", marginBottom: 8 }}>
                <strong>F. Deterministic Risk, Sizing & Stop-Loss</strong>
                <StatusBadge status={risk?.approved ? "PASSED" : "REJECTED"} />
              </div>
              {risk ? (
                <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 8, fontSize: 13 }}>
                  <div>Approved Qty: <strong>{risk.position_size_shares} shares</strong></div>
                  <div>Position Value: <strong>{formatInr(risk.position_value_inr)}</strong></div>
                  <div>Protective Stop: <strong>{risk.stop_loss_price ? formatInr(risk.stop_loss_price) : "N/A"}</strong></div>
                  <div>Target Price: <strong>{risk.target_price ? formatInr(risk.target_price) : "N/A"}</strong></div>
                  <div>Daily Loss Util: <strong>{risk.daily_loss_pct}%</strong></div>
                  <div>Kill Switch: <strong>{risk.kill_switch_active ? "HALTED" : "ACTIVE"}</strong></div>
                </div>
              ) : null}
              {exe?.executed && (
                <div style={{ marginTop: 10, paddingTop: 8, borderTop: "1px solid var(--border-color)", fontSize: 12 }}>
                  <ShieldAlert size={13} style={{ marginRight: 5, verticalAlign: "middle" }} />
                  Paper Fill: <strong>{exe.quantity} {exe.symbol}</strong> @ {formatInr(exe.fill_price)} | Order{" "}
                  <span className="mono">{exe.order_id}</span> | Stop{" "}
                  <span className="mono">{exe.protective_stop_order_id}</span>
                </div>
              )}
            </div>
          </div>

          {/* Panel B, C, D: Plan Steps + Tool Activity + Cognitive Timeline */}
          <div className="grid-2">
            <div className="card">
              <strong>B. Structured Agent Plan & C. Cognitive Timeline</strong>
              <div style={{ display: "flex", flexDirection: "column", gap: 6, marginTop: 10 }}>
                {(activeRun.plan?.steps || []).map((st) => (
                  <div key={st.step_no} style={{ display: "flex", justifyContent: "space-between", fontSize: 12 }}>
                    <span>{st.step_no}. {st.title} <span className="mono text-secondary">({st.tool_name})</span></span>
                    <StatusBadge status={st.status} />
                  </div>
                ))}
              </div>
              <hr style={{ borderColor: "var(--border-color)", margin: "10px 0" }} />
              <div style={{ maxHeight: 200, overflowY: "auto", display: "flex", flexDirection: "column", gap: 6 }}>
                {(activeRun.timeline || []).map((ev) => (
                  <div key={ev.event_id} style={{ fontSize: 12 }}>
                    <span className="mono text-secondary">#{ev.seq_no} [{ev.event_type}]</span> {ev.title}
                  </div>
                ))}
              </div>
            </div>

            <div className="card">
              <strong>D. Audited Constrained Tool Activity ({activeRun.tool_calls?.length || 0})</strong>
              <div className="table-wrap" style={{ marginTop: 8, maxHeight: 300, overflowY: "auto" }}>
                <table className="data-table">
                  <thead>
                    <tr>
                      <th>#</th>
                      <th>Tool</th>
                      <th>Status</th>
                      <th>Latency</th>
                    </tr>
                  </thead>
                  <tbody>
                    {(activeRun.tool_calls || []).map((tc) => (
                      <tr key={tc.call_id}>
                        <td>{tc.step_index + 1}</td>
                        <td className="mono">{tc.tool_name}</td>
                        <td><StatusBadge status={tc.status} /></td>
                        <td>{tc.duration_ms} ms</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          </div>
        </>
      )}

      {/* Panel G & I: Paper Account Snapshot + Trade Journal + Session History */}
      <div className="grid-2">
        <div className="card">
          <strong>G. Isolated MockBroker Paper Account ({accountId})</strong>
          {paperAcct ? (
            <div style={{ marginTop: 8, fontSize: 13, display: "flex", flexDirection: "column", gap: 6 }}>
              <div>Total Equity: <strong>{formatInr(paperAcct.total_equity)}</strong> | Available Cash: <strong>{formatInr(paperAcct.available_cash)}</strong></div>
              <div>Open Positions: <strong>{paperAcct.open_positions_count}</strong> | Open Orders: <strong>{paperAcct.open_orders_count}</strong> | Protected: <strong>{String(paperAcct.is_fully_protected)}</strong></div>
              {(paperAcct.positions || []).map((p: any) => (
                <div key={p.symbol} className="mono" style={{ fontSize: 12 }}>
                  POS {p.symbol}: qty={p.quantity} avg={formatInr(p.average_entry_price)}
                </div>
              ))}
              {(journal?.entries || []).slice(0, 3).map((j: any) => (
                <div key={j.trade_id} style={{ padding: 8, borderRadius: 6, background: "rgba(15,23,42,0.5)", fontSize: 12 }}>
                  <strong>{j.symbol} ({j.strategy_id})</strong> — {j.retail_plain_explanation || j.entry_rationale}
                </div>
              ))}
            </div>
          ) : (
            <div className="text-secondary" style={{ marginTop: 6 }}>Account not initialized yet; run agent to initialize isolated demo account.</div>
          )}
        </div>

        <div className="card">
          <strong>I. Persistent Research Memory (Recent Sessions)</strong>
          <div className="table-wrap" style={{ marginTop: 8, maxHeight: 240, overflowY: "auto" }}>
            <table className="data-table">
              <thead>
                <tr>
                  <th>Session</th>
                  <th>Action</th>
                  <th>Mode</th>
                  <th>Strategy</th>
                </tr>
              </thead>
              <tbody>
                {sessions.map((s) => (
                  <tr
                    key={s.session_id}
                    onClick={() => void selectSession(s.session_id)}
                    style={{ cursor: "pointer" }}
                  >
                    <td className="mono">{s.session_id}</td>
                    <td><StatusBadge status={s.final_action || s.status} /></td>
                    <td>{s.execution_mode}</td>
                    <td className="mono">{s.selected_strategy || "-"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      </div>
    </div>
  );
};

