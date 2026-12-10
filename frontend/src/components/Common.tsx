import React from "react";
import { AlertTriangle, Loader2, RefreshCw } from "lucide-react";

export const StatusBadge: React.FC<{ status?: string | null }> = ({ status }) => {
  const s = (status || "UNKNOWN").toUpperCase();
  let cls = "badge-muted";
  if (["HEALTHY", "OK", "FRESH", "PASSED", "POSITIVE", "BULLISH", "ELIGIBLE"].includes(s)) {
    cls = "badge-ok";
  } else if (["RESEARCH_ONLY", "RESEARCH", "SIGNAL_ONLY", "PARTIALLY_VERIFIED", "NON_TRADING_PERIOD"].includes(s)) {
    cls = "badge-research";
  } else if (["DEGRADED", "STALE", "WARN", "DELAYED", "INSUFFICIENT_EVIDENCE", "HOLD", "NEUTRAL"].includes(s)) {
    cls = "badge-warn";
  } else if (["ERROR", "FAILED", "NEGATIVE", "CRITICAL", "UNAVAILABLE", "BEARISH", "REJECTED"].includes(s)) {
    cls = "badge-err";
  } else if (["INFO", "COMPLETED", "READY"].includes(s)) {
    cls = "badge-info";
  }
  return <span className={`badge ${cls}`}>{s}</span>;
};

export const MetricCard: React.FC<{
  label: string;
  value: React.ReactNode;
  sublabel?: string;
  status?: string;
  valueClassName?: string;
}> = ({ label, value, sublabel, status, valueClassName }) => (
  <div className="card">
    <div className="metric-card-label">
      <span>{label}</span>
      {status ? <StatusBadge status={status} /> : null}
    </div>
    <div className={`metric-card-value ${valueClassName || ""}`}>{value}</div>
    {sublabel ? <div className="metric-card-sub">{sublabel}</div> : null}
  </div>
);

export const ChartProvenanceBar: React.FC<{ meta?: Record<string, any> }> = ({ meta }) => {
  if (!meta) return null;
  return (
    <div className="chart-meta-bar mono">
      <span>Source: {meta.source_experiment_id || "N/A"}</span>
      <span>Span: {meta.date_range || "N/A"}</span>
      <span>Benchmark: {meta.benchmark || "N/A"}</span>
      <span>Freq: {meta.data_frequency || "N/A"}</span>
      <span>Basis: {meta.return_basis || "N/A"}</span>
      <span>Type: {meta.evaluation_type || "RESEARCH"}</span>
      <span>Costs: {meta.cost_assumptions || "N/A"}</span>
    </div>
  );
};

export const LoadingState: React.FC<{ label?: string }> = ({ label = "Loading verified platform state..." }) => (
  <div className="card" style={{ display: "flex", alignItems: "center", gap: 10, padding: 24 }}>
    <Loader2 size={18} />
    <span>{label}</span>
  </div>
);

export const ErrorState: React.FC<{ message: string; onRetry?: () => void }> = ({ message, onRetry }) => (
  <div className="card" style={{ borderColor: "rgba(239, 68, 68, 0.4)" }}>
    <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 12 }}>
      <div style={{ display: "flex", alignItems: "center", gap: 8, color: "#fca5a5" }}>
        <AlertTriangle size={18} />
        <span>Failed to load dashboard view: {message}</span>
      </div>
      {onRetry ? (
        <button className="btn" onClick={onRetry}>
          <RefreshCw size={13} /> Retry
        </button>
      ) : null}
    </div>
  </div>
);

export const EmptyState: React.FC<{ title: string; detail: string }> = ({ title, detail }) => (
  <div className="card" style={{ color: "var(--text-secondary)" }}>
    <div style={{ fontWeight: 600, color: "var(--text-primary)", marginBottom: 4 }}>{title}</div>
    <div style={{ fontSize: 12 }}>{detail}</div>
  </div>
);

export function formatNum(v: any, digits = 2, suffix = ""): string {
  if (v === null || v === undefined || Number.isNaN(Number(v))) return "N/A";
  return `${Number(v).toLocaleString("en-IN", { minimumFractionDigits: digits, maximumFractionDigits: digits })}${suffix}`;
}

export function formatInr(v: any): string {
  if (v === null || v === undefined || Number.isNaN(Number(v))) return "N/A";
  return `₹${Number(v).toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
}

