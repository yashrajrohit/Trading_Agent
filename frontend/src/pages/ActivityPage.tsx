import React, { useEffect, useState } from "react";
import {
  Activity,
  BookOpen,
  Calendar,
  CheckCircle2,
  ChevronRight,
  Clock,
  Filter,
  Layers,
  Search,
  ShieldCheck,
  TrendingDown,
  TrendingUp,
  XCircle,
} from "lucide-react";
import { formatInr, formatNum, LoadingState, ErrorState, StatusBadge } from "../components/Common";
import { AdvancedDetails, EducationalTerm, EmptyStateClean } from "../components/FintechComponents";
import { dashboardApi } from "../services/api";
import type { RouteKey } from "../types/dashboard";

interface ActivityPageProps {
  onNavigate: (route: RouteKey, prompt?: string) => void;
}

export const ActivityPage: React.FC<ActivityPageProps> = ({ onNavigate }) => {
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [journalEntries, setJournalEntries] = useState<any[]>([]);
  const [agentSessions, setAgentSessions] = useState<any[]>([]);
  const [filterType, setFilterType] = useState<"ALL" | "TRADES" | "RESEARCH" | "ORDERS">("ALL");
  const [selectedItem, setSelectedItem] = useState<any>(null);

  const loadActivity = async () => {
    setLoading(true);
    setError(null);
    try {
      const [jRes, sRes] = await Promise.all([
        dashboardApi.tradeJournal().catch(() => null),
        dashboardApi.agentSessions(30).catch(() => null),
      ]);

      if (jRes?.data?.entries) setJournalEntries(jRes.data.entries);
      if (sRes?.data?.sessions) setAgentSessions(sRes.data.sessions);
    } catch (e: any) {
      setError(e.message || "Failed to load activity log");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadActivity();
  }, []);

  if (loading && journalEntries.length === 0 && agentSessions.length === 0) {
    return <LoadingState label="Loading portfolio activity..." />;
  }

  // Combine and sort events chronologically
  const unifiedEvents: any[] = [];

  // Add journal entries (Trade lifecycles)
  journalEntries.forEach((j) => {
    const qtyDisp = j.total_entered_quantity ?? 0;
    const entryDisp = j.actual_average_entry != null ? formatInr(j.actual_average_entry) : "N/A";
    unifiedEvents.push({
      id: j.trade_id,
      category: "TRADES",
      type: "TRADE_JOURNAL",
      title: `${j.direction || "LONG"} on ${j.symbol}`,
      timestamp: j.created_at || "",
      status: j.trade_status,
      summary: `Entered ${qtyDisp} shares @ ${entryDisp}. Status: ${j.trade_status}.`,
      raw: j,
    });
  });

  // Add agent research sessions
  agentSessions.forEach((s) => {
    const isNoTrade = s.final_action === "NO_TRADE";
    unifiedEvents.push({
      id: s.session_id,
      category: "RESEARCH",
      type: "AGENT_RESEARCH",
      title: s.user_objective ? s.user_objective.slice(0, 70) + "..." : "Quantitative Research Session",
      timestamp: s.created_at_utc || "2026-11-12T00:00:00",
      status: s.final_action || s.status,
      summary: isNoTrade
        ? "Reviewed strategy validation and recommended NO_TRADE to preserve capital."
        : `Autonomous research session completed with action ${s.final_action}.`,
      raw: s,
    });
  });

  // Sort descending by timestamp
  unifiedEvents.sort((a, b) => new Date(b.timestamp).getTime() - new Date(a.timestamp).getTime());

  // Filter
  const filteredEvents = unifiedEvents.filter((ev) => {
    if (filterType === "ALL") return true;
    return ev.category === filterType;
  });

  return (
    <div className="page-stack">
      {/* 1. Page Header */}
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 12 }}>
        <div>
          <h1 style={{ margin: 0, fontSize: 22, fontWeight: 700, letterSpacing: "-0.02em" }}>
            Activity & Decision History
          </h1>
          <div style={{ color: "var(--text-secondary)", fontSize: 13, marginTop: 4 }}>
            Chronological audit log of AI research sessions, paper orders, and trade explanations.
          </div>
        </div>

        {/* Filter Pills */}
        <div className="tabs-nav" style={{ margin: 0 }}>
          {(["ALL", "TRADES", "RESEARCH"] as const).map((cat) => (
            <button
              key={cat}
              type="button"
              className={`tab-btn ${filterType === cat ? "active" : ""}`}
              onClick={() => setFilterType(cat)}
            >
              {cat === "ALL" ? "All Activity" : cat === "TRADES" ? "Trade Journal" : "AI Research"}
            </button>
          ))}
        </div>
      </div>

      {/* 2. Activity Feed List */}
      <div className="card">
        {filteredEvents.length === 0 ? (
          <EmptyStateClean
            title="No Activity Recorded"
            description="No recent events match the selected filter."
          />
        ) : (
          <div style={{ display: "flex", flexDirection: "column", gap: 12 }}>
            {filteredEvents.map((item) => {
              const isTrade = item.category === "TRADES";
              return (
                <div
                  key={item.id}
                  onClick={() => setSelectedItem(item)}
                  style={{
                    display: "flex",
                    justifyContent: "space-between",
                    alignItems: "center",
                    padding: "14px 16px",
                    backgroundColor: "var(--bg-hover)",
                    borderRadius: "var(--radius-md)",
                    cursor: "pointer",
                    transition: "background-color 0.15s ease",
                    gap: 16,
                  }}
                >
                  <div style={{ display: "flex", alignItems: "center", gap: 12, minWidth: 0 }}>
                    <div
                      style={{
                        width: 36,
                        height: 36,
                        borderRadius: "50%",
                        backgroundColor: isTrade ? "var(--emerald-subtle)" : "var(--accent-primary-subtle)",
                        display: "flex",
                        alignItems: "center",
                        justifyContent: "center",
                        color: isTrade ? "var(--emerald-text)" : "var(--accent-primary)",
                        flexShrink: 0,
                      }}
                    >
                      {isTrade ? <BookOpen size={16} /> : <Activity size={16} />}
                    </div>

                    <div style={{ minWidth: 0 }}>
                      <div style={{ fontWeight: 600, fontSize: 13.5, color: "var(--text-primary)" }}>
                        {item.title}
                      </div>
                      <div style={{ fontSize: 12, color: "var(--text-secondary)", marginTop: 2 }}>
                        {item.summary}
                      </div>
                      <div style={{ fontSize: 11, color: "var(--text-muted)", marginTop: 4 }}>
                        {item.timestamp?.slice(0, 16).replace("T", " ")} • ID: <span className="mono">{item.id}</span>
                      </div>
                    </div>
                  </div>

                  <div style={{ display: "flex", alignItems: "center", gap: 10, flexShrink: 0 }}>
                    <StatusBadge status={item.status} />
                    <ChevronRight size={16} color="#94a3b8" />
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </div>

      {/* 3. Event Detail Modal */}
      {selectedItem && (
        <div
          style={{
            position: "fixed",
            inset: 0,
            backgroundColor: "rgba(15, 23, 42, 0.6)",
            backdropFilter: "blur(2px)",
            display: "flex",
            alignItems: "center",
            justifyContent: "center",
            zIndex: 999,
            padding: 16,
          }}
          onClick={() => setSelectedItem(null)}
        >
          <div
            className="card"
            style={{ width: "100%", maxWidth: 600, margin: 0, backgroundColor: "var(--bg-surface)" }}
            onClick={(e) => e.stopPropagation()}
          >
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", borderBottom: "1px solid var(--border-subtle)", paddingBottom: 12, marginBottom: 14 }}>
              <div>
                <h3 style={{ margin: 0, fontSize: 16, fontWeight: 700 }}>Event Detail</h3>
                <span className="mono" style={{ fontSize: 11, color: "var(--text-muted)" }}>{selectedItem.id}</span>
              </div>
              <button type="button" className="btn btn-sm" onClick={() => setSelectedItem(null)}>Close</button>
            </div>

            <div style={{ fontSize: 13, lineHeight: 1.5, marginBottom: 16 }}>
              <div style={{ fontWeight: 600, fontSize: 14, marginBottom: 6 }}>{selectedItem.title}</div>
              <div style={{ color: "var(--text-secondary)" }}>{selectedItem.summary}</div>
            </div>

            <AdvancedDetails title="Show JSON Audit Record">
              <pre className="mono" style={{ fontSize: 11, backgroundColor: "var(--bg-canvas)", padding: 10, borderRadius: 6, overflowX: "auto", maxHeight: 220 }}>
                {JSON.stringify(selectedItem.raw, null, 2)}
              </pre>
            </AdvancedDetails>
          </div>
        </div>
      )}
    </div>
  );
};

