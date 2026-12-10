import type { DashboardEnvelope, OverviewData } from "../types/dashboard";

const TOKEN_STORAGE_KEY = "ps12_dashboard_token";

export function getStoredToken(): string {
  try {
    return window.sessionStorage.getItem(TOKEN_STORAGE_KEY) || "";
  } catch {
    return "";
  }
}

export function setStoredToken(token: string): void {
  try {
    if (token.trim()) {
      window.sessionStorage.setItem(TOKEN_STORAGE_KEY, token.trim());
    } else {
      window.sessionStorage.removeItem(TOKEN_STORAGE_KEY);
    }
  } catch {
    // ignore storage restriction
  }
}

export async function fetchDashboard<T = any>(path: string): Promise<DashboardEnvelope<T>> {
  const headers: Record<string, string> = {};
  const tok = getStoredToken();
  if (tok) {
    headers["X-Dashboard-Token"] = tok;
  }
  const resp = await fetch(`/api/dashboard${path}`, {
    method: "GET",
    headers,
  });
  if (!resp.ok) {
    let detail = `HTTP ${resp.status}`;
    try {
      const errBody = await resp.json();
      if (errBody?.detail) detail = `${resp.status}: ${errBody.detail}`;
    } catch {
      // ignore non-json error body
    }
    throw new Error(detail);
  }
  return resp.json();
}

export async function postDashboard<T = any>(path: string, body: Record<string, any> = {}): Promise<DashboardEnvelope<T>> {
  const headers: Record<string, string> = { "Content-Type": "application/json" };
  const tok = getStoredToken();
  if (tok) {
    headers["X-Dashboard-Token"] = tok;
  }
  const resp = await fetch(`/api/dashboard${path}`, {
    method: "POST",
    headers,
    body: JSON.stringify(body),
  });
  if (!resp.ok) {
    let detail = `HTTP ${resp.status}`;
    try {
      const errBody = await resp.json();
      if (errBody?.detail) detail = `${resp.status}: ${errBody.detail}`;
    } catch {
      // ignore non-json error body
    }
    throw new Error(detail);
  }
  return resp.json();
}

export const dashboardApi = {
  overview: (refresh = false) => fetchDashboard<OverviewData>(`/overview${refresh ? "?refresh=true" : ""}`),
  market: (bars = 180) => fetchDashboard(`/market?limit_bars=${bars}`),
  watchlist: () => fetchDashboard(`/watchlist`),
  backtests: (strategy?: string) =>
    fetchDashboard(`/backtests${strategy ? `?strategy=${encodeURIComponent(strategy)}` : ""}`),
  backtestDetail: (id: string) => fetchDashboard(`/backtests/${encodeURIComponent(id)}`),
  strategyResearch: () => fetchDashboard(`/strategy-research`),
  paperTrading: () => fetchDashboard(`/paper-trading`),
  portfolio: () => fetchDashboard(`/portfolio`),
  tradeJournal: (strategy?: string, symbol?: string) => {
    const params = new URLSearchParams();
    if (strategy) params.set("strategy", strategy);
    if (symbol) params.set("symbol", symbol);
    const qs = params.toString();
    return fetchDashboard(`/trade-journal${qs ? `?${qs}` : ""}`);
  },
  executionResearch: () => fetchDashboard(`/execution-research`),
  newsEvents: (symbol?: string) =>
    fetchDashboard(`/news-events${symbol ? `?symbol=${encodeURIComponent(symbol)}` : ""}`),
  strategyIntelligence: () => fetchDashboard(`/strategy-intelligence`),
  experiments: (subsystem?: string) =>
    fetchDashboard(`/experiments${subsystem ? `?subsystem=${encodeURIComponent(subsystem)}` : ""}`),
  compareExperiments: (expA: string, expB: string) =>
    fetchDashboard(`/experiments/compare?exp_a=${encodeURIComponent(expA)}&exp_b=${encodeURIComponent(expB)}`),
  search: (q: string) => fetchDashboard(`/search?q=${encodeURIComponent(q)}`),
  health: (severity?: string, subsystem?: string, search?: string) => {
    const params = new URLSearchParams();
    if (severity) params.set("severity", severity);
    if (subsystem) params.set("subsystem", subsystem);
    if (search) params.set("search", search);
    const qs = params.toString();
    return fetchDashboard(`/system/health${qs ? `?${qs}` : ""}`);
  },
  reports: (subsystem?: string, fmt?: string) => {
    const params = new URLSearchParams();
    if (subsystem) params.set("subsystem", subsystem);
    if (fmt) params.set("fmt", fmt);
    const qs = params.toString();
    return fetchDashboard(`/reports${qs ? `?${qs}` : ""}`);
  },
  reportDetail: (reportId: string, csvPage = 1) =>
    fetchDashboard(`/reports/${encodeURIComponent(reportId)}?csv_page=${csvPage}`),
  agentStatus: () => fetchDashboard(`/agent/status`),
  agentValidateKey: () => postDashboard(`/agent/validate-key`, {}),
  agentSessions: (limit = 20) => fetchDashboard(`/agent/sessions?limit=${limit}`),
  agentSessionDetail: (sessionId: string) => fetchDashboard(`/agent/sessions/${encodeURIComponent(sessionId)}`),
  agentPaperAccount: (accountId = "paper_hackathon_demo") =>
    fetchDashboard(`/agent/paper-account?paper_account_id=${encodeURIComponent(accountId)}`),
  agentRun: (payload: {
    objective: string;
    paper_account_id?: string;
    execute_paper_trade?: boolean;
    allow_sandbox_research_trial?: boolean;
    preferred_strategy?: string | null;
    preferred_symbol?: string | null;
    parent_session_id?: string | null;
    request_id?: string | null;
  }) => postDashboard(`/agent/run`, payload),
  agentKillSwitch: (payload: { paper_account_id?: string; action: "TRIP" | "RESET"; reason?: string }) =>
    postDashboard(`/agent/kill-switch`, payload),
};

