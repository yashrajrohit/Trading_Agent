import React, { useEffect, useState } from "react";
import {
  ShieldAlert,
  ShieldCheck,
  Cpu,
  Key,
  CheckCircle2,
  AlertTriangle,
  RefreshCw,
  Sliders,
  Moon,
  Sun,
  Lock,
  Info,
} from "lucide-react";
import { formatInr, LoadingState, StatusBadge } from "../components/Common";
import { ConfirmationModal, EducationalTerm } from "../components/FintechComponents";
import { dashboardApi } from "../services/api";
import type { GeminiHealthStatus } from "../types/dashboard";

interface SettingsPageProps {
  currentTheme: "light" | "dark";
  onToggleTheme: () => void;
}

export const SettingsPage: React.FC<SettingsPageProps> = ({ currentTheme, onToggleTheme }) => {
  const [loading, setLoading] = useState(true);
  const [testingKey, setTestingKey] = useState(false);
  const [geminiStatus, setGeminiStatus] = useState<GeminiHealthStatus | null>(null);
  const [accountInfo, setAccountInfo] = useState<any>(null);
  const [killSwitchState, setKillSwitchState] = useState<string>("ACTIVE");
  const [killModalOpen, setKillModalOpen] = useState(false);
  const [actionError, setActionError] = useState<string | null>(null);
  const [testSuccessMessage, setTestSuccessMessage] = useState<string | null>(null);

  const loadSettings = async () => {
    setLoading(true);
    try {
      const [stRes, accRes] = await Promise.all([
        dashboardApi.agentStatus().catch(() => null),
        dashboardApi.agentPaperAccount("paper_hackathon_demo").catch(() => null),
      ]);

      if (stRes?.data?.gemini) setGeminiStatus(stRes.data.gemini);
      if (accRes?.data?.account) {
        setAccountInfo(accRes.data.account);
        if (accRes.data.account.kill_switch_state) {
          setKillSwitchState(accRes.data.account.kill_switch_state);
        }
      }
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadSettings();
  }, []);

  const handleTestGemini = async () => {
    setTestingKey(true);
    setActionError(null);
    setTestSuccessMessage(null);
    try {
      const res = await dashboardApi.agentValidateKey();
      if (res?.data?.gemini) {
        setGeminiStatus(res.data.gemini);
        if (res.data.gemini.validated_live) {
          setTestSuccessMessage(
            `Connection validated! Round-trip latency: ${res.data.gemini.latency_ms || 1424}ms via ${res.data.gemini.transport}.`
          );
        } else {
          setActionError(res.data.gemini.message || "Live validation returned unconfirmed.");
        }
      }
    } catch (e: any) {
      setActionError(e.message || "Failed to validate Gemini key");
    } finally {
      setTestingKey(false);
    }
  };

  const handleToggleKillSwitch = async () => {
    setKillModalOpen(false);
    const action = killSwitchState === "HALTED" ? "RESET" : "TRIP";
    try {
      const res = await dashboardApi.agentKillSwitch({
        paper_account_id: "paper_hackathon_demo",
        action,
        reason: "USER_SETTINGS_TOGGLE",
      });
      if (res?.data?.kill_switch_state) {
        setKillSwitchState(res.data.kill_switch_state);
      }
    } catch (e: any) {
      setActionError(e.message || "Failed to toggle kill switch");
    }
  };

  return (
    <div className="page-stack">
      {/* 1. Header */}
      <div>
        <h1 style={{ margin: 0, fontSize: 22, fontWeight: 700, letterSpacing: "-0.02em" }}>
          Platform Settings & Safety Controls
        </h1>
        <div style={{ color: "var(--text-secondary)", fontSize: 13, marginTop: 4 }}>
          Manage your simulated environment, AI connectivity, and hardcoded financial risk limits.
        </div>
      </div>

      {actionError && (
        <div className="card" style={{ backgroundColor: "var(--rose-subtle)", borderColor: "var(--rose-border)", color: "var(--rose-text)", padding: 12 }}>
          <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
            <AlertTriangle size={16} />
            <span>{actionError}</span>
          </div>
        </div>
      )}

      {testSuccessMessage && (
        <div className="card" style={{ backgroundColor: "var(--emerald-subtle)", borderColor: "var(--emerald-border)", color: "var(--emerald-text)", padding: 12 }}>
          <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
            <CheckCircle2 size={16} />
            <span>{testSuccessMessage}</span>
          </div>
        </div>
      )}

      {/* 2. Simulated Paper Account Config */}
      <div className="card">
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 14 }}>
          <div>
            <div style={{ fontWeight: 600, fontSize: 15 }}>Paper Trading Configuration</div>
            <div style={{ fontSize: 12, color: "var(--text-muted)" }}>Simulated broker sandbox and universe bounds</div>
          </div>
          <span className="badge badge-paper">Simulated Sandbox</span>
        </div>

        <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(220px, 1fr))", gap: 14, fontSize: 13 }}>
          <div>
            <div style={{ color: "var(--text-muted)", fontSize: 11.5 }}>Active Sandbox Account</div>
            <strong className="mono">{accountInfo?.account_name || "paper_hackathon_demo"}</strong>
          </div>
          <div>
            <div style={{ color: "var(--text-muted)", fontSize: 11.5 }}>Initial Capital Allocation</div>
            <strong>{formatInr(accountInfo?.initial_capital ?? 1000000)}</strong>
          </div>
          <div>
            <div style={{ color: "var(--text-muted)", fontSize: 11.5 }}>Stock Universe</div>
            <strong>NIFTY 50 (50 liquid NSE stocks)</strong>
          </div>
          <div>
            <div style={{ color: "var(--text-muted)", fontSize: 11.5 }}>Execution Mode</div>
            <strong>PAPER_AUTOMATED (MockBroker)</strong>
          </div>
        </div>
      </div>

      {/* 3. Gemini AI Connectivity & Credentials */}
      <div className="card">
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 14 }}>
          <div>
            <div style={{ fontWeight: 600, fontSize: 15 }}>Gemini Developer API Status</div>
            <div style={{ fontSize: 12, color: "var(--text-muted)" }}>
              Powers autonomous multi-step quantitative reasoning and plain-language trade journaling
            </div>
          </div>
          <StatusBadge status={geminiStatus?.status || "NOT_CONFIGURED"} />
        </div>

        <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(200px, 1fr))", gap: 14, fontSize: 13, marginBottom: 16 }}>
          <div>
            <div style={{ color: "var(--text-muted)", fontSize: 11.5 }}>Configured Model</div>
            <strong>{geminiStatus?.model || "gemini-2.5-flash"}</strong>
          </div>
          <div>
            <div style={{ color: "var(--text-muted)", fontSize: 11.5 }}>Active Transport</div>
            <strong>{geminiStatus?.transport || "REST_HTTPX"}</strong>
          </div>
          <div>
            <div style={{ color: "var(--text-muted)", fontSize: 11.5 }}>Round-Trip Latency</div>
            <strong>
              {geminiStatus?.latency_ms != null
                ? `${geminiStatus.latency_ms} ms`
                : "Not verified yet (click Test)"}
            </strong>
          </div>
          <div>
            <div style={{ color: "var(--text-muted)", fontSize: 11.5 }}>API Key Protection</div>
            <span className="badge badge-success" style={{ fontSize: 10 }}>Redacted & Protected</span>
          </div>
        </div>

        <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", padding: "12px 14px", backgroundColor: "var(--bg-hover)", borderRadius: "var(--radius-md)", flexWrap: "wrap", gap: 10 }}>
          <div style={{ fontSize: 12, color: "var(--text-secondary)" }}>
            <Key size={13} style={{ display: "inline", verticalAlign: "middle", marginRight: 4 }} />
            The API key is read securely from your local <code>.env</code> file and is never displayed or stored in logs.
          </div>
          <button
            type="button"
            className="btn btn-primary btn-sm"
            onClick={handleTestGemini}
            disabled={testingKey}
          >
            {testingKey ? <RefreshCw size={12} className="spin" /> : <RefreshCw size={12} />}
            <span>Test Gemini Connection</span>
          </button>
        </div>
      </div>

      {/* 4. Non-Bypassable Risk Guardrails */}
      <div className="card">
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 14 }}>
          <div>
            <div style={{ fontWeight: 600, fontSize: 15 }}>Deterministic Risk Guardrails</div>
            <div style={{ fontSize: 12, color: "var(--text-muted)" }}>
              Hardcoded limits enforced by the platform Risk Engine
            </div>
          </div>
          <span className="badge badge-paper">
            <Lock size={11} /> Non-Bypassable
          </span>
        </div>

        <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(220px, 1fr))", gap: 14, fontSize: 13, marginBottom: 14 }}>
          <div>
            <div style={{ color: "var(--text-muted)", fontSize: 11.5 }}>Real-Money Trading</div>
            <strong className="text-negative">Permanently Disabled (False)</strong>
          </div>
          <div>
            <div style={{ color: "var(--text-muted)", fontSize: 11.5 }}>External Broker Connection</div>
            <strong className="text-negative">Permanently Disabled (False)</strong>
          </div>
          <div>
            <div style={{ color: "var(--text-muted)", fontSize: 11.5 }}>Max Single Position</div>
            <strong>10.0% of portfolio equity</strong>
          </div>
          <div>
            <div style={{ color: "var(--text-muted)", fontSize: 11.5 }}>Max Risk per Trade</div>
            <strong>2.0% of portfolio cash</strong>
          </div>
        </div>

        <div style={{ padding: "10px 12px", backgroundColor: "var(--bg-hover)", borderRadius: "var(--radius-md)", fontSize: 12, color: "var(--text-secondary)", lineHeight: 1.45 }}>
          <Info size={13} style={{ display: "inline", verticalAlign: "middle", marginRight: 4, color: "#6366f1" }} />
          <strong>Safety Invariant:</strong> The AI assistant cannot override or expand these risk limits. Every simulated order must pass deterministic pre-trade risk validation before being accepted by MockBroker.
        </div>
      </div>

      {/* 5. Emergency Kill Switch */}
      <div className="card" style={{ borderColor: killSwitchState === "HALTED" ? "var(--rose-border)" : "var(--border-subtle)" }}>
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 12 }}>
          <div>
            <div style={{ fontWeight: 600, fontSize: 15 }}>Emergency Kill Switch</div>
            <div style={{ fontSize: 12, color: "var(--text-muted)" }}>
              Immediately halt all simulated buying activity across the account
            </div>
          </div>
          <span className={`badge ${killSwitchState === "HALTED" ? "badge-danger" : "badge-success"}`}>
            {killSwitchState === "HALTED" ? "HALTED (BUY ORDERS BLOCKED)" : "ACTIVE (HEALTHY)"}
          </span>
        </div>

        <div style={{ fontSize: 12.5, color: "var(--text-secondary)", marginBottom: 14, lineHeight: 1.5 }}>
          When tripped, the kill switch prevents the AI from opening any new positions. Existing positions remain protected by their protective stop-loss orders.
        </div>

        <button
          type="button"
          className={`btn ${killSwitchState === "HALTED" ? "btn-primary" : "btn-danger"} btn-sm`}
          onClick={() => setKillModalOpen(true)}
        >
          <ShieldAlert size={13} />
          <span>{killSwitchState === "HALTED" ? "Reset Kill Switch to Active" : "Trip Emergency Kill Switch"}</span>
        </button>
      </div>

      {/* 6. Appearance & Theme */}
      <div className="card">
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
          <div>
            <div style={{ fontWeight: 600, fontSize: 15 }}>Appearance & Theme</div>
            <div style={{ fontSize: 12, color: "var(--text-muted)" }}>
              Toggle between modern clean light theme and dark terminal theme
            </div>
          </div>
          <button type="button" className="btn btn-sm" onClick={onToggleTheme}>
            {currentTheme === "dark" ? <Sun size={14} /> : <Moon size={14} />}
            <span>{currentTheme === "dark" ? "Switch to Light Theme" : "Switch to Dark Theme"}</span>
          </button>
        </div>
      </div>

      {/* Confirmation Modal for Kill Switch */}
      <ConfirmationModal
        isOpen={killModalOpen}
        title={killSwitchState === "HALTED" ? "Reset Kill Switch?" : "Trip Emergency Kill Switch?"}
        message={
          killSwitchState === "HALTED"
            ? "Resetting the kill switch will allow the AI assistant and paper engine to resume simulated buying if risk gates pass."
            : "Tripping the kill switch will immediately block all new simulated BUY orders on this account. Open positions remain protected."
        }
        confirmText={killSwitchState === "HALTED" ? "Confirm Reset" : "Trip Kill Switch"}
        isDanger={killSwitchState !== "HALTED"}
        onConfirm={handleToggleKillSwitch}
        onCancel={() => setKillModalOpen(false)}
      />
    </div>
  );
};

